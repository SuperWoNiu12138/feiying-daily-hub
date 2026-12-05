<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, avatarSrc, type Preferences, type Run } from './types'
import HotkeySetting from './HotkeySetting.vue'
import UpdatePanel from './UpdatePanel.vue'
import './settings.css'
import { me } from './theme'

interface GameRow { id: string; short: string; ready: boolean; reason: string }
interface Autostart { enabled: boolean; reason: string; stale: string; delay_seconds: number; delay_range: [number, number]; autorun: { enabled: boolean; games: string[]; delay: number; once_per_day: boolean; schedule: boolean; schedule_time: string; schedule_next?: string | null } }

const props = defineProps<{ games: GameRow[]; allGames: { id: string; short: string }[]; prefs: Preferences
  history: Run[]; busy: boolean; busyRun: boolean; label: (state?: string) => string }>()
const emit = defineEmits<{
  notice: [text: string]; hotkey: [label: string]; viewRun: [run: Run]; openGame: [id: string, task: string]
  testNotify: []; diagnostics: []; feedback: []; onboarding: []; prefs: [value: Preferences]
}>()

const groups = [['startup', '启动'], ['games', '游戏'], ['look', '外观'], ['stop', '停止与通知'], ['update', '更新'], ['history', '记录'], ['help', '帮助']] as const
// The directory marks the group at the top of the window as the page scrolls.
const current = ref<string>(groups[0][0])
let jumped = 0
function spy() {
  if (Date.now() - jumped < 500) return  // the scroll a directory click causes keeps the clicked group marked
  let top: string = groups[0][0]
  for (const [id] of groups) {
    const box = document.getElementById('settings-' + id)?.getBoundingClientRect()
    if (box && box.top <= 64) top = id
  }
  // At the bottom the last short groups can never reach the top: mark the last one.
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2) top = groups[groups.length - 1][0]
  current.value = top
}
const savePrefs = (change: Partial<Preferences>) => run(async () => {
  emit('prefs', await api<Preferences>('/preferences', { method: 'PUT', body: JSON.stringify(change) }))
})
const avatarInput = ref<HTMLInputElement | null>(null)
const uploadAvatar = (event: Event) => run(async () => {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''  // choosing the same file again still uploads it
  if (!file) return
  emit('prefs', await api<Preferences>('/preferences/avatar', { method: 'PUT', body: file, headers: { 'Content-Type': file.type || 'application/octet-stream' } }))
  emit('notice', '头像已更换')
})
const resetAvatar = () => run(async () => {
  emit('prefs', await api<Preferences>('/preferences/avatar', { method: 'DELETE' }))
  emit('notice', '已恢复默认头像')
})
function toggleManaged(id: string) {
  const games = props.prefs.games
  void savePrefs({ games: games.includes(id) ? games.filter(g => g !== id) : [...games, id] })
}
function toggleCloseAfter(id: string) {
  const games = props.prefs.close_after_daily || []
  void savePrefs({ close_after_daily: games.includes(id) ? games.filter(g => g !== id) : [...games, id] })
}
// A game with an enabled saved account is closed by its multi-account run anyway, so its choice is locked on.
const accountGames = ref<string[]>([])
const accountGameNames = computed(() => props.games.filter(g => accountGames.value.includes(g.id)).map(g => g.short).join('、'))
async function loadAccountGames() {
  const enabled = await Promise.all(['starrail', 'zzz'].map(async id => {
    try { return (await api<{ accounts: { enabled: boolean }[] }>(`/native/${id}/accounts`)).accounts.some(a => a.enabled) ? id : '' } catch { return '' }
  }))
  accountGames.value = enabled.filter(Boolean)
}
const startup = ref<Autostart | null>(null)
interface Power { after_auto: boolean; schedule: boolean; time: string; next?: string | null }
const power = ref<Power | null>(null)
// The clock icon of a time box is small: a click anywhere in the box opens the picker.
const openPicker = (event: MouseEvent) => {
  const input = event.target as HTMLInputElement & { showPicker?: () => void }
  try { if (!input.disabled) input.showPicker?.() } catch { /* not allowed here: the native control still works */ }
}
const savePower = (change: Partial<Power>) => run(async () => {
  power.value = await api<Power>('/power', { method: 'PUT', body: JSON.stringify(change) })
  if (change.after_auto) emit('notice', '已开启自动执行跑完后关机')
  if (change.schedule || (change.time && power.value.schedule)) emit('notice', `已开启定时关机：每天 ${power.value.time}`)
})
const task = ref<{ enabled: boolean; can_change: boolean } | null>(null)
const autoUpdate = ref<{ enabled: boolean; self_update: boolean } | null>(null)
const retention = ref<{ enabled: boolean; cap_bytes: number; png_bytes: number } | null>(null)
const gigabytes = (bytes: number) => (bytes / 1024 ** 3).toFixed(1).replace(/\.0$/, '')
const confirmingTask = ref(false)
const working = ref(false)
const error = ref('')

async function run(fn: () => Promise<void>) {
  working.value = true; error.value = ''
  try { await fn() } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { working.value = false }
}
async function load() {
  try { startup.value = await api<Autostart>('/autostart') } catch (e) { error.value = (e as Error).message }
  try { task.value = await api('/elevated-task') } catch { task.value = null }
  try { power.value = await api<Power>('/power') } catch { power.value = null }
  try { autoUpdate.value = await api('/update/auto') } catch { autoUpdate.value = null }
  try { retention.value = await api('/evidence-retention') } catch { retention.value = null }
  await loadAccountGames()
}
const setAutoUpdate = (enabled: boolean) => run(async () => {
  autoUpdate.value = await api('/update/auto', { method: 'PUT', body: JSON.stringify({ enabled }) })
  emit('notice', enabled ? '已开启自动更新' : '已关闭自动更新')
})
const setRetention = (enabled: boolean) => run(async () => {
  retention.value = await api('/evidence-retention', { method: 'PUT', body: JSON.stringify({ enabled }) })
  emit('notice', enabled ? '已开启自动清理截图' : '已关闭自动清理截图')
})
const setStartup = (enabled: boolean) => run(async () => {
  const result = await api<{ enabled: boolean; stale: string }>('/autostart', { method: 'POST', body: JSON.stringify({ enabled }) })
  if (startup.value) { startup.value.enabled = result.enabled; startup.value.stale = result.stale }
  emit('notice', result.enabled ? '已开启开机自启' : '已关闭开机自启')
})
const saveAutorun = (enabled: boolean, games: string[], delay?: number, once_per_day?: boolean,
                     schedule?: boolean, schedule_time?: string) => run(async () => {
  const saved = await api<Autostart['autorun']>('/autorun', { method: 'PUT', body: JSON.stringify({ enabled, games, delay, once_per_day, schedule, schedule_time }) })
  if (startup.value) { startup.value.autorun = saved; startup.value.delay_seconds = saved.delay }
})
const saveSchedule = (schedule: boolean, schedule_time?: string) => {
  const current = startup.value?.autorun
  if (!current) return
  void saveAutorun(current.enabled, current.games, undefined, undefined, schedule, schedule_time).then(() => {
    if (schedule) emit('notice', `已开启定时执行：每天 ${startup.value?.autorun.schedule_time} `)
  })
}
// What is being typed lives here: the page re-renders on every overview refresh, and a :value binding
// would put the saved number back in the middle of typing.
const delayDraft = ref<number | string>('')
watch(() => startup.value?.autorun.delay, delay => { if (delay !== undefined) delayDraft.value = delay }, { immediate: true })
// The time boxes keep their own draft too, and stay enabled while saving: disabling the box (or writing the
// saved value back on a refresh) would close the open time picker and undo the choice being made.
const scheduleDraft = ref('')
watch(() => startup.value?.autorun.schedule_time, value => { if (value) scheduleDraft.value = value }, { immediate: true })
const shutdownDraft = ref('')
watch(() => power.value?.time, value => { if (value) shutdownDraft.value = value }, { immediate: true })
function saveScheduleTime() {
  if (/^\d{2}:\d{2}$/.test(scheduleDraft.value) && scheduleDraft.value !== startup.value?.autorun.schedule_time) saveSchedule(true, scheduleDraft.value)
}
function saveShutdownTime() {
  if (/^\d{2}:\d{2}$/.test(shutdownDraft.value) && shutdownDraft.value !== power.value?.time) void savePower({ time: shutdownDraft.value })
}
function saveDelay() {
  const [min, max] = startup.value?.delay_range || [10, 3600]
  const value = Math.round(Number(delayDraft.value))
  if (!startup.value || value === startup.value.autorun.delay) return
  if (delayDraft.value === '' || !Number.isFinite(value) || value < min || value > max) {
    error.value = `等待时间请填 ${min}–${max} 秒`
    delayDraft.value = startup.value.autorun.delay
    return
  }
  void saveAutorun(startup.value.autorun.enabled, startup.value.autorun.games, value)
}
function toggleAutorunGame(id: string) {
  const games = startup.value?.autorun.games || []
  void saveAutorun(!!startup.value?.autorun.enabled, games.includes(id) ? games.filter(g => g !== id) : [...games, id])
}
const setTask = (enabled: boolean) => run(async () => {
  task.value = { ...(await api<{ enabled: boolean }>('/elevated-task', { method: 'POST', body: JSON.stringify({ enabled, acknowledged_risk: enabled }) })), can_change: true }
  confirmingTask.value = false
  emit('notice', enabled ? '已开启免确认启动' : '已关闭免确认启动')
})
function jump(id: string) {
  jumped = Date.now(); current.value = id
  document.getElementById('settings-' + id)?.scrollIntoView({ block: 'start' })
}
onMounted(() => { void load(); window.addEventListener('scroll', spy, { passive: true }) })
onUnmounted(() => window.removeEventListener('scroll', spy))
</script>

<template>
  <div class="settings">
    <nav class="settings-jump" aria-label="设置分组">
      <button v-for="[id, name] in groups" :key="id" type="button" :aria-current="current === id ? 'location' : undefined"
              @click="jump(id)">{{ name }}</button>
    </nav>
    <div class="settings-body">
    <p v-if="error" class="settings-error" role="alert">{{ error }}</p>

    <section id="settings-startup" class="settings-group" aria-labelledby="settings-startup-title">
      <h2 id="settings-startup-title">启动与自动执行</h2>
      <div class="settings-row">
        <div class="settings-text"><strong id="autostart-label">开机自启</strong>
          <p>{{ startup?.reason || '登录 Windows 后在托盘运行。' }}</p>
          <p v-if="startup?.stale && !startup.reason" class="settings-warn">开机项已失效，找不到 {{ startup.stale }}。重新打开开关后恢复。</p>
          <p v-if="startup?.enabled && task && !task.enabled" class="settings-warn">未开启免确认启动，开机后需点击管理员确认才会启动。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="autostart-label"
               :checked="!!startup?.enabled" :disabled="working || !startup || !!startup.reason"
               @change="setStartup(($event.target as HTMLInputElement).checked)">
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="autorun-label">开机后自动执行</strong>
          <p>开机自启后倒计时 {{ startup?.delay_seconds ?? 60 }} 秒，按顺序执行。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="autorun-label"
               :checked="!!startup?.autorun.enabled" :disabled="working || !startup"
               @change="saveAutorun(($event.target as HTMLInputElement).checked, startup?.autorun.games || [])">
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="schedule-label">定时执行</strong>
          <p>运行时每天到点倒计时 60 秒后执行。错过 5 分钟以上不执行，当天已成功的游戏跳过。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="schedule-label"
               :checked="!!startup?.autorun.schedule" :disabled="working || !startup"
               @change="saveSchedule(($event.target as HTMLInputElement).checked)">
      </div>
      <div v-if="startup?.autorun.schedule" class="settings-row settings-sub">
        <div class="settings-text"><strong id="schedule-time-label">每天几点</strong>
          <p v-if="!startup.enabled" class="settings-warn">开机自启未开启，需保持运行才会执行。</p>
          <p v-else>下次执行：<strong class="next-time">{{startup.autorun.schedule_next || '—'}}</strong></p></div>
        <label class="settings-number">
          <input type="time" aria-labelledby="schedule-time-label" @click="openPicker" v-model="scheduleDraft" @change="saveScheduleTime">
        </label>
      </div>
      <div v-if="startup?.autorun.enabled || startup?.autorun.schedule" class="settings-row settings-sub">
        <div class="settings-text"><strong>要执行的游戏</strong>
          <p v-if="!props.games.some(g => startup?.autorun.games.includes(g.id))" class="settings-warn">未选择游戏。</p>
          <p v-else-if="startup.autorun.enabled && !startup.enabled" class="settings-warn">开机自启未开启，开机后自动执行不会触发。</p>
          <p v-else>开机后自动执行和定时执行共用，顺序同全部执行。</p></div>
        <div class="settings-chips">
          <label v-for="g in props.games" :key="g.id" class="chip" :title="g.ready ? '' : g.reason">
            <input type="checkbox" :checked="startup.autorun.games.includes(g.id)" :disabled="working" @change="toggleAutorunGame(g.id)">
            <span>{{ g.short }}<small v-if="!g.ready">未就绪</small></span>
          </label>
        </div>
      </div>
      <div v-if="startup?.autorun.enabled" class="settings-row settings-sub">
        <div class="settings-text"><strong id="autorun-delay-label">开机后等待</strong>
          <p>{{ startup.delay_range?.[0] ?? 10 }}–{{ startup.delay_range?.[1] ?? 3600 }} 秒。</p></div>
        <label class="settings-number">
          <input type="number" inputmode="numeric" aria-labelledby="autorun-delay-label"
                 :min="startup.delay_range?.[0] ?? 10" :max="startup.delay_range?.[1] ?? 3600" step="10"
                 v-model="delayDraft" :disabled="working" @change="saveDelay">
          <span>秒</span>
        </label>
      </div>
      <div v-if="startup?.autorun.enabled" class="settings-row settings-sub">
        <div class="settings-text"><strong id="autorun-once-label">每天只自动执行一次</strong>
          <p>凌晨 4 点后算新的一天，取消的不计。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="autorun-once-label"
               :checked="startup.autorun.once_per_day" :disabled="working"
               @change="saveAutorun(true, startup?.autorun.games || [], undefined, ($event.target as HTMLInputElement).checked)">
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="shutdown-after-label">自动执行跑完后关机</strong>
          <p>开机后自动执行或定时执行全部结束后，倒计时 60 秒关机。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="shutdown-after-label"
               :checked="!!power?.after_auto" :disabled="working || !power"
               @change="savePower({ after_auto: ($event.target as HTMLInputElement).checked })">
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="shutdown-schedule-label">定时关机</strong>
          <p>每天到点倒计时 60 秒关机；有任务时等结束，最多 2 小时。不强制关机。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="shutdown-schedule-label"
               :checked="!!power?.schedule" :disabled="working || !power"
               @change="savePower({ schedule: ($event.target as HTMLInputElement).checked })">
      </div>
      <div v-if="power?.schedule" class="settings-row settings-sub">
        <div class="settings-text"><strong id="shutdown-time-label">每天几点关机</strong>
          <p>下次关机：<strong class="next-time">{{power.next || '—'}}</strong></p></div>
        <label class="settings-number">
          <input type="time" aria-labelledby="shutdown-time-label" @click="openPicker" v-model="shutdownDraft" @change="saveShutdownTime">
        </label>
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="elevated-label">免确认启动</strong>
          <p>启动时不弹出管理员确认。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="elevated-label"
               :checked="!!task?.enabled || confirmingTask" :disabled="working || !task || !task.can_change"
               @change="($event.target as HTMLInputElement).checked ? (confirmingTask = true) : setTask(false)">
      </div>
      <div v-if="confirmingTask && !task?.enabled" class="settings-row settings-sub settings-confirm" role="alertdialog" aria-labelledby="elevated-risk">
        <p id="elevated-risk" class="settings-warn">其他程序也可能借启动脚本免确认获得管理员权限，只建议在自己的电脑上开启。</p>
        <div class="settings-actions">
          <button type="button" class="start" :disabled="working" @click="setTask(true)">我已了解，开启</button>
          <button type="button" class="secondary" :disabled="working" @click="confirmingTask = false">取消</button>
        </div>
      </div>
      <p v-if="task && !task.can_change" class="settings-note">需以管理员身份运行才能修改。</p>
    </section>

    <section id="settings-games" class="settings-group" aria-labelledby="settings-games-title">
      <h2 id="settings-games-title">游戏设置</h2>
      <div class="settings-row">
        <div class="settings-text"><strong>{{me}}要管理的游戏</strong>
          <p>未勾选的游戏不显示，配置和记录保留。</p></div>
        <div class="settings-chips" role="group" :aria-label="`${me}要管理的游戏`">
          <label v-for="g in props.allGames" :key="g.id" class="chip">
            <input type="checkbox" :checked="props.prefs.games.includes(g.id)"
                   :disabled="working || (props.prefs.games.length === 1 && props.prefs.games.includes(g.id))"
                   @change="toggleManaged(g.id)">
            <span>{{ g.short }}</span>
          </label>
        </div>
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong>清完日常后关闭游戏</strong>
          <p>日常全部成功后关闭游戏。</p>
          <p v-if="accountGameNames">{{ accountGameNames }}已启用多账号，执行完会关闭游戏。</p></div>
        <div class="settings-chips" role="group" aria-label="清完日常后关闭游戏">
          <label v-for="g in props.games" :key="g.id" class="chip" :title="accountGames.includes(g.id) ? '已启用多账号' : ''">
            <input type="checkbox" :checked="accountGames.includes(g.id) || props.prefs.close_after_daily?.includes(g.id)"
                   :disabled="working || accountGames.includes(g.id)" @change="toggleCloseAfter(g.id)">
            <span>{{ g.short }}</span>
          </label>
        </div>
      </div>
      <div v-for="g in props.games" :key="g.id" class="settings-row">
        <div class="settings-text"><strong>{{ g.short }}</strong>
          <p>{{ g.ready ? (g.id === 'endfield' ? 'MaaEnd 目录、官方启动器' : '游戏路径、窗口、截图方式与装备规则') : g.reason }}</p></div>
        <div class="settings-actions">
          <template v-if="g.id === 'endfield'">
            <button type="button" class="secondary" @click="emit('openGame', g.id, '')">打开终末地设置</button>
          </template>
          <template v-else>
            <button type="button" class="secondary" @click="emit('openGame', g.id, 'setup')">游戏与窗口</button>
            <button type="button" class="secondary" @click="emit('openGame', g.id, 'equipment')">装备保留规则</button>
          </template>
        </div>
      </div>
    </section>

    <section id="settings-look" class="settings-group" aria-labelledby="settings-look-title">
      <h2 id="settings-look-title">外观</h2>
      <div class="settings-row">
        <div class="settings-text"><strong id="theme-label">绯英主题</strong>
          <p>关闭后使用通用配色、图标和名称。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="theme-label"
               :checked="props.prefs.theme === 'feiying'" :disabled="working"
               @change="savePrefs({ theme: ($event.target as HTMLInputElement).checked ? 'feiying' : 'plain' })">
      </div>
      <div v-if="props.prefs.theme === 'plain'" class="settings-row">
        <div class="settings-text settings-avatar"><img class="settings-avatar-face" :src="avatarSrc(props.prefs)" alt="当前头像">
          <div><strong>头像</strong>
            <p>PNG、JPG、WEBP，最大 5 MB，裁剪为正方形。</p></div></div>
        <div class="settings-actions">
          <input ref="avatarInput" type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/bmp" hidden
                 aria-label="选择头像图片" @change="uploadAvatar">
          <button type="button" class="secondary" :disabled="working" @click="avatarInput?.click()">更换头像</button>
          <button v-if="props.prefs.avatar" type="button" class="secondary" :disabled="working" @click="resetAvatar">恢复默认头像</button>
        </div>
      </div>
    </section>

    <section id="settings-stop" class="settings-group" aria-labelledby="settings-stop-title">
      <h2 id="settings-stop-title">停止与通知</h2>
      <HotkeySetting class="settings-embed" @changed="emit('hotkey', $event)" @notice="emit('notice', $event)" />
      <div class="settings-row">
        <div class="settings-text"><strong>消息通知</strong>
          <p>错误和待处理提醒保留到手动关闭。</p></div>
        <button type="button" class="secondary" :disabled="props.busy" @click="emit('testNotify')">发送测试通知</button>
      </div>
    </section>

    <section id="settings-update" class="settings-group">
      <UpdatePanel class="settings-embed" :busy-run="props.busyRun" @notice="emit('notice', $event)" />
      <div class="settings-row">
        <div class="settings-text"><strong id="auto-update-label">自动更新</strong>
          <p v-if="autoUpdate && !autoUpdate.self_update">这是开发版，不支持应用内更新。</p>
          <p v-else>自动下载新版本，空闲时安装并重启。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="auto-update-label"
               :checked="!!autoUpdate?.enabled" :disabled="working || !autoUpdate || !autoUpdate.self_update"
               @change="setAutoUpdate(($event.target as HTMLInputElement).checked)">
      </div>
    </section>

    <section id="settings-history" class="settings-group" aria-labelledby="settings-history-title">
      <h2 id="settings-history-title">最近执行</h2>
      <p v-if="!props.history.length" class="settings-note">今天还没有执行记录。</p>
      <button v-for="r in props.history" :key="r.id" type="button" class="history-row" @click="emit('viewRun', r)">
        <span>{{ r.profile_name }}</span><span>{{ props.label(r.status) }}</span>
      </button>
    </section>

    <section id="settings-help" class="settings-group" aria-labelledby="settings-help-title">
      <h2 id="settings-help-title">帮助与反馈</h2>
      <div class="settings-row">
        <div class="settings-text"><strong>问题反馈</strong>
          <p>导出最近 3 次执行的记录、截图和日志，UID 和账号已涂掉。</p></div>
        <div class="settings-actions">
          <button type="button" class="secondary" :disabled="props.busy" @click="emit('diagnostics')">导出诊断包</button>
          <button type="button" class="secondary" :disabled="props.busy" @click="emit('feedback')">打开问题反馈页</button>
        </div>
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong id="evidence-retention-label">自动清理截图</strong>
          <p v-if="retention">每天删除重复截图；超过 {{ gigabytes(retention.cap_bytes) }} GB 时删除旧截图。当前 {{ gigabytes(retention.png_bytes) }} GB。</p></div>
        <input class="switch" type="checkbox" role="switch" aria-labelledby="evidence-retention-label"
               :checked="!!retention?.enabled" :disabled="working || !retention"
               @change="setRetention(($event.target as HTMLInputElement).checked)">
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong>使用引导</strong></div>
        <button type="button" class="secondary" @click="emit('onboarding')">重新查看使用引导</button>
      </div>
      <div class="settings-row">
        <div class="settings-text"><strong>本机连接</strong><p>MCP 与客户端共用一个执行队列。</p></div>
        <code>http://127.0.0.1:17321/mcp/</code>
      </div>
    </section>
    </div>
  </div>
</template>
