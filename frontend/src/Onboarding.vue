<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, type Preferences } from './types'
import { moodImages } from './moods'
import { appName, me, say } from './theme'

const props = defineProps<{ prefs: Preferences }>()
const emit = defineEmits<{ done: []; prefs: [value: Preferences] }>()
const step = ref(0)
const message = ref('')
// The games the user picks decide which setup pages follow.
const gameNames = [['endfield', '终末地'], ['starrail', '崩坏：星穹铁道'], ['zzz', '绝区零']] as const
const chosen = ref<string[]>([...props.prefs.games])
const steps = computed(() => [
  ['welcome', '欢迎'], ['games', '选择游戏'], ['notice', '使用前须知'],
  ...(chosen.value.includes('endfield') ? [['endfield', '终末地（MaaEnd）']] : []),
  ...(chosen.value.some(g => g !== 'endfield') ? [['native', chosen.value.filter(g => g !== 'endfield').length > 1 ? '星铁 / 绝区零' : chosen.value.includes('starrail') ? '星铁' : '绝区零']] : []),
  ['admin', '管理员权限'],
])
const page = computed(() => steps.value[step.value]![0])
const last = computed(() => steps.value.length - 1)
function toggle(id: string) {
  chosen.value = chosen.value.includes(id) ? chosen.value.filter(g => g !== id) : [...chosen.value, id]
}
async function next() {
  if (page.value === 'games') {
    try { emit('prefs', await api<Preferences>('/preferences', { method: 'PUT', body: JSON.stringify({ games: chosen.value }) })) }
    catch (e) { message.value = e instanceof Error ? e.message : String(e); return }
  }
  step.value++; message.value = ''
}

async function act(fn: () => Promise<string | void>) {
  try { message.value = (await fn()) || '' } catch (e) { message.value = e instanceof Error ? e.message : String(e) }
}
const openMaaEnd = () => act(async () => { await api('/open-url', { method: 'POST', body: JSON.stringify({ url: 'https://maaend.com/' }) }); return '已在浏览器打开 MaaEnd 官网' })
const chooseMaaEnd = () => act(async () => {
  const path = await window.pywebview?.api.select_folder()
  if (!path) return
  await api('/settings', { method: 'PUT', body: JSON.stringify({ maaend_path: path }) })
  return 'MaaEnd 文件夹已保存'
})
const chooseLauncher = () => act(async () => {
  const path = await window.pywebview?.api.select_executable()
  if (!path) return
  await api('/settings', { method: 'PUT', body: JSON.stringify({ endfield_launcher_path: path }) })
  return '鹰角官方启动器已保存'
})
const finish = () => act(async () => { await api('/onboarding', { method: 'POST' }); emit('done') })
</script>

<template>
  <div class="onboarding-mask" role="dialog" aria-modal="true" aria-label="首次使用引导">
    <div class="onboarding">
      <ol class="steps"><li v-for="([id, name], i) in steps" :key="id" :class="{ current: i === step, past: i < step }">{{ name }}</li></ol>
      <div class="body">
        <template v-if="page === 'welcome'">
          <img class="face" :src="moodImages.idle" alt="绯英">
          <h1>{{say('你好，我是绯英～', '欢迎使用' + appName)}}</h1>
          <p>自动完成 <strong>终末地、崩坏：星穹铁道、绝区零</strong> 的日常：签到、领奖、清体力、筛选装备。</p>
          <p>以下内容之后都可以在「设置」里修改。</p>
        </template>
        <template v-else-if="page === 'games'">
          <h1>选择游戏</h1>
          <p>未勾选的游戏不显示。</p>
          <div class="game-picks" role="group" aria-label="要管理的游戏">
            <label v-for="[id, name] in gameNames" :key="id" class="pick">
              <input type="checkbox" :checked="chosen.includes(id)" :disabled="chosen.length === 1 && chosen.includes(id)" @change="toggle(id)">
              <span>{{ name }}</span>
            </label>
          </div>
        </template>
        <template v-else-if="page === 'notice'">
          <h1>使用前须知</h1>
          <ul>
            <li class="risk">本工具是非官方自动化工具，可能违反游戏用户协议，存在账号处罚风险。</li>
            <li>游戏需为 16:9，推荐 <strong>1920×1080</strong>，最低 1366×768。</li>
            <li>执行时<strong>不要操作鼠标和键盘</strong>；卡住的项目会跳过，结束后弹出记录。</li>
            <li>一键停止：<strong>Ctrl+Alt+S</strong>，可在「设置」里修改。执行中切到其他窗口操作时会暂停。</li>
            <li>刷本只用当前体力，不使用药品、储备或付费货币。</li>
          </ul>
        </template>
        <template v-else-if="page === 'endfield'">
          <h1>终末地：需要 MaaEnd</h1>
          <p>终末地日常由 MaaEnd 执行。下载解压后，选择它的文件夹和鹰角官方启动器 Launcher.exe。</p>
          <div class="action-row">
            <button class="start" @click="openMaaEnd">打开 MaaEnd 官网下载</button>
            <button class="secondary" @click="chooseMaaEnd">选择 MaaEnd 文件夹</button>
            <button class="secondary" @click="chooseLauncher">选择官方启动器 Launcher.exe</button>
          </div>
          <p class="hint">任务在 MaaEnd 里勾选，使用它当前选中的实例。</p>
        </template>
        <template v-else-if="page === 'native'">
          <h1>{{ steps[step]![1] }}</h1>
          <p>{{ steps[step]![1].includes('/') ? '这两款' : '这款' }}无需额外工具。在对应游戏页面：</p>
          <ol>
            <li>在「游戏与窗口」选择游戏程序并识别窗口；</li>
            <li>勾选日常，选择刷本目标和装备保留规则；</li>
            <li>点「保存配置」，再点「开始」。</li>
          </ol>
        </template>
        <template v-else>
          <h1>管理员权限</h1>
          <p>游戏以管理员身份运行，{{me}}也需要管理员权限，启动时会弹出 Windows 确认。</p>
          <p>可在「设置 → 免确认启动」关闭弹窗，<span class="risk">有安全风险，只建议在自己的电脑上开启</span>。</p>
          <p class="hint">更新在「设置 → 版本与更新」，配置和记录保留。</p>
        </template>
        <p v-if="message" class="hint">{{ message }}</p>
      </div>
      <div class="actions">
        <button class="quiet" @click="finish">跳过引导</button>
        <button v-if="step > 0" class="secondary" @click="step--">上一步</button>
        <button v-if="step < last" class="start" @click="next">下一步</button>
        <button v-else class="start" @click="finish">开始使用</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.onboarding-mask { position: fixed; inset: 0; background: var(--fy-4a344066, #4a344066); display: flex; align-items: center; justify-content: center; z-index: 50; padding: 16px; }
.onboarding { background: var(--fy-fffbfc, #fffbfc); border-radius: 20px; width: min(720px, 100%); max-height: 92vh; overflow: auto; box-shadow: 0 12px 40px var(--fy-e0567c33, #e0567c33); display: flex; flex-direction: column; }
.steps { display: flex; gap: 6px; list-style: none; margin: 0; padding: 16px 20px; border-bottom: 1px solid var(--fy-f3e3e9, #f3e3e9); flex-wrap: wrap; }
.steps li { font-size: 11px; color: var(--fy-a8899a, #a8899a); padding: 4px 10px; border-radius: 999px; }
.steps li.current { background: var(--fy-fde8ef, #fde8ef); color: var(--fy-c7436a, #c7436a); font-weight: 600; }
.steps li.past { color: #2f946e; }
.body { padding: 22px 28px; line-height: 1.85; }
.body ul, .body ol { padding-left: 20px; }
.face { width: 96px; height: 96px; border-radius: 50%; object-fit: cover; float: right; margin-left: 12px; }
.risk { color: #c0392b; font-weight: 500; }
.game-picks { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 8px; }
.pick { display: inline-flex; flex-direction: row; align-items: center; gap: 8px; margin: 0; padding: 10px 16px; border: 1px solid var(--fy-f1dde4, #f1dde4); border-radius: 12px; cursor: pointer; }
.pick:has(input:checked) { border-color: var(--fy-c7436a, #c7436a); background: var(--fy-fde8ef, #fde8ef); color: var(--fy-a5304f, #a5304f); font-weight: 600; }
.actions { display: flex; gap: 10px; justify-content: flex-end; padding: 14px 20px; border-top: 1px solid var(--fy-f3e3e9, #f3e3e9); }
.actions .quiet { margin-right: auto; }
</style>
