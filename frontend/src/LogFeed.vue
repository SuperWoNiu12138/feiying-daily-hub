<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { Log, Run } from './types'
import { moodImages, statusMood, type Mood } from './moods'
import { plain as plainTheme, say } from './theme'

const props = defineProps<{ logs: Log[]; run: Run | null; loading?: boolean }>()

type Loot = { name: string; count: string }
type Entry = { seq: number; time: string; kind: 'start' | 'done' | 'loot' | 'quiet' | 'warn' | 'success' | 'info'; text: string; items?: Loot[]; face?: Mood; mark?: string }

// Tool output (e.g. MaaEnd) may contain HTML; read it as text only, never render it.
function parse(html: string) {
  return new DOMParser().parseFromString(html, 'text/html')
}
function plain(message: string) {
  return /[<>]/.test(message) ? (parse(message).body.textContent || '').replace(/\s+/g, ' ').trim() : message
}
function loot(message: string): Loot[] {
  const items: Loot[] = []
  parse(message).querySelectorAll('span').forEach(span => {
    if (span.children.length) return
    const match = (span.textContent || '').trim().match(/^(.+?)\s*[×xX]\s*([\d,]+)$/)
    if (match) items.push({ name: match[1]!, count: match[2]! })
  })
  return items
}

function classify(log: Log): Entry {
  const time = new Date(log.timestamp).toLocaleTimeString('zh-CN', { hour12: false })
  const base = { seq: log.seq, time }
  if (log.message.includes('获得以下物品')) {
    const items = loot(log.message)
    if (items.length) return { ...base, kind: 'loot', text: say('绯英帮你拿到了：', '获得：'), items, face: 'rewards' }
  }
  const text = plain(log.message)
  const start = text.match(/^(?:开始|任务开始)[：:]\s*(.+)$/)
  // Routine start/finish rows keep the small sakura marks; the Feiying faces are for the
  // moments that matter (rewards, results, warnings, errors).
  if (start) return { ...base, kind: 'start', text: say(`绯英开始帮你「${start[1]}」啦`, `开始：${start[1]}`), mark: 'sakura' }
  const done = text.match(/^(?:完成|任务完成)[：:]\s*(.+)$/)
  if (done) return { ...base, kind: 'done', text: say(`绯英帮你搞定了「${done[1]}」`, `完成：${done[1]}`), mark: 'sakura-deep' }
  if (log.level === 'warning' || log.level === 'error') return { ...base, kind: 'warn', text, face: log.level === 'error' ? 'error' : 'attention' }
  if (/^(?:等待|导航)：/.test(text)) return { ...base, kind: 'quiet', text }
  return { ...base, kind: log.level === 'success' ? 'success' : 'info', text, face: log.level === 'success' ? 'success' : undefined }
}

const entries = computed(() => props.logs.map(classify))

// Keep the newest entry in view unless the user has scrolled up to read.
const box = ref<HTMLElement | null>(null)
let following = true
function onScroll() {
  const el = box.value
  if (el) following = el.scrollHeight - el.scrollTop - el.clientHeight < 48
}
watch(() => props.run?.id, () => { following = true })
watch(() => [props.run?.id, props.logs.length], async () => {
  await nextTick()
  if (following && box.value) box.value.scrollTop = box.value.scrollHeight
})

const moods: Record<string, string> = {
  queued: '排好队啦，马上就轮到绯英～',
  running: '绯英正在努力帮你打游戏，先别抢鼠标哦！',
  cancelling: '收到，绯英这就停手……',
  succeeded: '搞定啦！这些绯英都帮你清完了，夸夸我～',
  needs_attention: '这里绯英拿不准，先停下来等你看一眼～',
  failed: '呜……出错了，帮绯英看看下面的记录吧',
  cancelled: '好的，绯英先停下啦',
  unknown: '绯英不确定上次有没有做完，先确认一下吧',
}
const officialMoods: Record<string, string> = {
  queued: '已排队，即将开始', running: '正在执行，请不要操作鼠标和键盘', cancelling: '正在停止……',
  succeeded: '所选任务已完成', needs_attention: '有项目需要你处理', failed: '执行出错，请查看下方记录',
  cancelled: '已停止', unknown: '上次执行的结果待确认',
}
const waitingUser = computed(() => props.run?.status === 'running' && props.run.items.some(i => i.status === 'waiting_user'))
const mood = computed(() => waitingUser.value ? say('绯英卡住了，在等你处理好再说继续还是跳过～', '已暂停，等你处理后选择继续或跳过')
  : props.run ? (plainTheme.value ? officialMoods : moods)[props.run.status] || '' : '')
const done = computed(() => props.run?.items.filter(i => i.status === 'succeeded').length || 0)
const runImage = computed(() => moodImages[waitingUser.value ? 'attention' : statusMood(props.run?.status)])
</script>

<template>
  <div v-if="run" class="run-info">
    <div class="feiying-say"><img :key="runImage" :src="runImage" alt=""><p>{{ mood }}</p></div>
    <strong>{{ run.profile_name }}</strong>
    <p>{{ run.message }}</p>
    <div class="run-progress"><progress :value="done" :max="run.items.length || 1"></progress><span>{{ done }}/{{ run.items.length }}</span></div>
  </div>
  <div ref="box" class="logs" @scroll="onScroll">
    <div v-if="loading && !logs.length" class="skeleton" aria-busy="true" aria-label="记录加载中">
      <div v-for="n in 7" :key="n" class="skeleton-row"><i></i><b :style="{ width: (62 + (n * 13) % 34) + '%' }"></b></div>
    </div>
    <div v-else-if="!logs.length" class="feiying-idle">
      <img :src="moodImages.idle" alt="绯英">
      <p v-if="!plainTheme">好无聊呀……<br>点「开始」，绯英帮你把日常清掉！</p><p v-else>尚未开始。</p>
    </div>
    <div v-for="entry in entries" :key="entry.seq" :class="['log-entry', 'k-' + entry.kind]">
      <time>{{ entry.time }}</time>
      <div class="log-body">
        <span class="log-text"><img v-if="entry.face" class="log-face" :src="moodImages[entry.face]" alt=""><svg v-else-if="entry.mark" :class="['sakura', entry.mark]" viewBox="0 0 24 24" aria-hidden="true"><g v-for="n in 5" :key="n" :transform="`rotate(${(n - 1) * 72} 12 12)`"><path class="petal" d="M12 12C8.6 9.6 8 5.2 10.6 3.2Q12 4.5 13.4 3.2C16 5.2 15.4 9.6 12 12Z" /></g><circle class="heart" cx="12" cy="12" r="1.7" /></svg>{{ entry.text }}</span>
        <ul v-if="entry.items" class="loot"><li v-for="(item, index) in entry.items" :key="index"><span class="loot-dot">🎁</span>{{ item.name }} <b>×{{ item.count }}</b></li></ul>
      </div>
    </div>
  </div>
</template>

<style scoped>
.run-info{padding:14px 18px;border-bottom:1px solid var(--fy-f3e3e9, #f3e3e9);font-size:12px}
.run-info>p{font-size:11px;color:var(--fy-a8899a, #a8899a);margin:4px 0 8px;line-height:1.6}
.run-progress{display:flex;align-items:center;gap:8px}
.run-progress progress{flex:1;height:6px;accent-color:var(--fy-e0567c, #e0567c)}
.run-progress span{font-size:11px;color:var(--fy-c7436a, #c7436a);font-weight:600}
.feiying-say{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.feiying-say img{width:46px;height:46px;animation:mood-pop .35s ease-out;border-radius:50%;object-fit:cover;background:var(--fy-fde8ef, #fde8ef);flex-shrink:0}
.feiying-say p{margin:0;padding:7px 11px;border-radius:12px 12px 12px 3px;background:var(--fy-fde8ef, #fde8ef);color:var(--fy-a8395f, #a8395f);font-size:12px;line-height:1.5}
.logs{padding:12px 16px;flex:1;min-height:0;font-size:12px;overflow-wrap:anywhere;overflow-y:auto}
.skeleton{display:flex;flex-direction:column;gap:6px}
.skeleton-row{display:grid;grid-template-columns:64px 1fr;gap:10px;padding:10px 0;border-bottom:1px dashed var(--fy-f3e3e9, #f3e3e9);align-items:center}
.skeleton-row i,.skeleton-row b{display:block;height:11px;border-radius:6px;background:linear-gradient(90deg,var(--fy-f7e6ec, #f7e6ec) 25%,var(--fy-fdf2f6, #fdf2f6) 50%,var(--fy-f7e6ec, #f7e6ec) 75%);background-size:200% 100%;animation:skeleton-shimmer 1.2s linear infinite}
.skeleton-row i{width:52px}
@keyframes skeleton-shimmer{from{background-position:200% 0}to{background-position:-200% 0}}
.feiying-idle{display:flex;flex-direction:column;align-items:center;text-align:center;gap:10px;margin-top:30px;color:var(--fy-a8899a, #a8899a)}
.feiying-idle img{width:132px;height:132px;border-radius:50%;object-fit:cover;background:var(--fy-fde8ef, #fde8ef);box-shadow:0 4px 14px var(--fy-e0567c26, #e0567c26)}
.feiying-idle p{margin:0;padding:10px 14px;border-radius:14px;background:var(--fy-fff0f5, #fff0f5);color:var(--fy-a8395f, #a8395f);line-height:1.7}
.log-entry{display:grid;grid-template-columns:64px 1fr;gap:10px;padding:8px 0;border-bottom:1px dashed var(--fy-f3e3e9, #f3e3e9);line-height:1.6}
.log-entry time{color:var(--fy-b59aa7, #b59aa7);font-family:Consolas,monospace;font-size:11px;padding-top:1px}
.log-text{color:var(--fy-5a4250, #5a4250)}
.log-text i{font-style:normal;margin-right:4px}
.sakura{width:18px;height:18px;vertical-align:-3px;margin-right:6px;flex-shrink:0}
.sakura .petal{fill:var(--fy-f8b4cb, #f8b4cb);stroke:var(--fy-ee86a8, #ee86a8);stroke-width:.6;stroke-linejoin:round}
.sakura .heart{fill:#ffe38a}
.sakura.sakura-deep .petal{fill:var(--fy-f48fb1, #f48fb1);stroke:var(--fy-e0567c, #e0567c)}
.log-entry.k-start .log-text{color:var(--fy-c7436a, #c7436a);font-weight:600}
.log-entry.k-done .log-text{color:#2f946e;font-weight:600}
.log-entry.k-success .log-text{color:#2f946e}
.log-entry.k-warn .log-text{color:#b26a2e}
.log-entry.k-quiet{padding:4px 0}
.log-entry.k-quiet .log-text{color:var(--fy-bfa6b2, #bfa6b2);font-size:11px}
.log-entry.k-loot .log-text{color:var(--fy-e0567c, #e0567c);font-weight:600}
.loot{list-style:none;margin:6px 0 0;padding:0;display:flex;flex-direction:column;gap:4px}
.loot li{color:var(--fy-5a4250, #5a4250)}
.loot b{color:#2f946e;font-weight:600}
.loot-dot{margin-right:6px}
.log-face{width:24px;height:24px;vertical-align:middle;margin-right:6px;border-radius:50%;object-fit:cover;background:var(--fy-fde8ef, #fde8ef)}
@keyframes mood-pop{from{transform:scale(.8);opacity:.4}to{transform:scale(1);opacity:1}}
</style>
