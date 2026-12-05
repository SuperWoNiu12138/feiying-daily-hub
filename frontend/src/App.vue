<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, type Overview, type Run, type Log, type Profile, type Preferences, avatarSrc } from './types'
import RuleEditor from './RuleEditor.vue'
import EquipmentAssist from './EquipmentAssist.vue'
import AccountList from './AccountList.vue'
import {useDragOrder} from './dragOrder'
import LogFeed from './LogFeed.vue'
import SettingsPage from './SettingsPage.vue'
import Icon from './Icon.vue'
import Onboarding from './Onboarding.vue'
import ToastCenter, {type Toast} from './ToastCenter.vue'
import CoffeePicker, {type CoffeeCatalog} from './CoffeePicker.vue'
import StagePicker, {type Stage, type StageCatalog} from './StagePicker.vue'
import './equipment.css'
import brandIcon from './brand.png'
import { appName, applyTheme, plain, say } from './theme'
import type { EquipmentCatalog, Rule } from './equipment'

type Config = { game: string; name: string; game_path: string; window_title: string; tasks: string[]; timeout_seconds: number; stage: string; rounds: number; auto_battle_confirmed: boolean; zzz_hold_attack_confirmed: boolean; zzz_battle_mode: 'remi_hold' | 'generic'; zzz_preset_team: number; zzz_craft_batteries: boolean; zzz_craft_count: number; zzz_battery_sweep: boolean; zzz_sweep_count: number; sr_quick_farm: boolean; filter_equipment: boolean; rules: Rule[]; allow_partial_discard: boolean; discard_unconfigured_sets: boolean; skip_unreadable_equipment: boolean; equipment_reread_seconds: number; coffee: string; allow_coffee_purchase: boolean; capture_method: string }
type NativeData = { capabilities?: {batch?:boolean;settlement?:boolean}; config: Config; tasks: {id: string; label: string; description: string; status: string}[]; stats: string[]; profile: Profile | null; catalog: EquipmentCatalog; stage_catalog: StageCatalog | null; coffee_catalog: CoffeeCatalog | null }
type GameWindow = {title: string; pid: number}
// What one account may set for itself (accounts.SETTING_GROUPS); a group it has not taken follows the game's config.
const ACCOUNT_GROUPS = {
  tasks: ['tasks'],
  power: ['stage','rounds','auto_battle_confirmed','zzz_hold_attack_confirmed','zzz_battle_mode','zzz_preset_team','zzz_craft_batteries','zzz_craft_count','zzz_battery_sweep','zzz_sweep_count','sr_quick_farm'],
  equipment: ['filter_equipment','rules','allow_partial_discard','discard_unconfigured_sets','skip_unreadable_equipment','equipment_reread_seconds'],
  coffee: ['coffee','allow_coffee_purchase'],
} as const
type AccountGroup = keyof typeof ACCOUNT_GROUPS
type AccountRow = {id: string; name: string; enabled: boolean; settings: Partial<Record<AccountGroup, Partial<Config>>>}
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value))
const stagePicker = ref<InstanceType<typeof StagePicker>>()
const detectedWindows = ref<GameWindow[]>([])
const detecting = ref(false)
const windowMessage = ref('')
type EnvItem = {key:string;label:string;status:'ok'|'warn'|'fail'|'info';value:string;advice:string}
type EnvResult = {game:string;checked_at:string;status:'ok'|'warn'|'fail';summary:string;items:EnvItem[];message:string}
const envResult = ref<EnvResult|null>(null)
const envChecking = ref(false)
const envError = ref('')
const ENV_MARK: Record<string,string> = {ok:'正常',warn:'注意',fail:'问题',info:'说明'}
const game = ref('all')
const ALL='all'
const allSelected = ref<string[]>(JSON.parse(localStorage.getItem('hub.allSelected') || 'null') || ['endfield','starrail','zzz'])
const allLogGame = ref('endfield')
const pinnedRun = ref(false)
let lastActiveId = ''
const logGame = computed(() => game.value === ALL ? allLogGame.value : game.value)
// Minimal mode hides Feiying's pictures; a game the user does not manage is left out of the whole window.
const prefs = ref<Preferences>({theme: 'feiying', games: ['endfield','starrail','zzz']})
watch(() => prefs.value.theme, theme => applyTheme(theme), { immediate: true })
const shownGames = computed(() => (data.value?.games || []).filter(g => prefs.value.games.includes(g.id)))
watch(() => prefs.value.games, games => {
  if (game.value !== ALL && !games.includes(game.value)) void chooseGame(ALL)
  if (!games.includes(allLogGame.value)) { allLogGame.value = games[0] || 'endfield'; syncLog() }
})
const allGames = computed(() => [...shownGames.value].sort((a, b) => (prefs.value.run_order || []).indexOf(a.id) - (prefs.value.run_order || []).indexOf(b.id)).map(g => {
  const last = pickFollow(panelRuns(data.value?.runs || [], g.id)) || undefined
  const ready = g.id === 'endfield' ? !!data.value?.tool.current_instance_id : g.profiles.length > 0
  const reason = ready ? '' : g.id === 'endfield' ? '请先在 MaaEnd 中选中 PC 前台实例' : '尚未保存配置'
  return {...g, last, ready, reason}
}))
const allChosen = computed(() => allGames.value.filter(g => g.ready && allSelected.value.includes(g.id)))
function toggleAll(id: string) {
  setAllSelected(allSelected.value.includes(id) ? allSelected.value.filter(x => x !== id) : [...allSelected.value, id])
}
const gamesAllOn = computed(() => allGames.value.some(g => g.ready) && allGames.value.every(g => !g.ready || allSelected.value.includes(g.id)))
function setAllSelected(ids: string[]) {
  allSelected.value = ids
  localStorage.setItem('hub.allSelected', JSON.stringify(ids))
}
const data = ref<Overview | null>(null)
const native = ref<NativeData | null>(null)
const config = ref<Config | null>(null)
const selectedTask = ref('email')
const accounts = ref<AccountRow[]>([])
// '' edits the game's config; an account id edits that account's own groups in the same form.
const editAccount = ref('')
const ownGroups = ref<AccountGroup[]>([])
const formVersion = ref(0)
const own = (group: AccountGroup) => ownGroups.value.includes(group)
const locked = (group: AccountGroup) => !!editAccount.value && !own(group)
function showSavedConfig() {
  if (!native.value) return
  const row = accounts.value.find(a => a.id === editAccount.value)
  ownGroups.value = row ? Object.keys(row.settings) as AccountGroup[] : []
  config.value = Object.assign(clone(native.value.config), ...Object.values(clone(row?.settings || {})))
  formVersion.value++
  dirty.value = false
}
async function loadAccounts(id: string) {
  const rows = await api<{accounts: AccountRow[]}>(`/native/${id}/accounts`).then(r => r.accounts).catch(() => [])
  if (game.value !== id) return
  accounts.value = rows
  if (editAccount.value && !rows.some(a => a.id === editAccount.value)) { editAccount.value = ''; showSavedConfig() }
}
function chooseAccount(event: Event) {
  const select = event.target as HTMLSelectElement
  if (dirty.value && !window.confirm('参数未保存，切换将放弃修改。继续吗？')) { select.value = editAccount.value; return }
  editAccount.value = select.value
  showSavedConfig()
}
function toggleOwn(group: AccountGroup) {
  if (!config.value || !native.value) return
  if (own(group)) {
    ownGroups.value = ownGroups.value.filter(g => g !== group)
    const saved = clone(native.value.config) as Record<string, unknown>
    for (const field of ACCOUNT_GROUPS[group]) (config.value as Record<string, unknown>)[field] = saved[field]
    formVersion.value++
  } else ownGroups.value = [...ownGroups.value, group]
  dirty.value = true
}
const endfieldInstance = ref('')
const selectedRun = ref<Run | null>(null)
const logs = ref<Log[]>([])
const logsLoading = ref(false)
const logCache = new Map<string, Log[]>()
function cacheLogs(id: string, value: Log[]) {
  logCache.delete(id); logCache.set(id, value)
  while (logCache.size > 30) logCache.delete(logCache.keys().next().value!)
}
const busy = ref(false)
const error = ref('')
const notice = ref('')
const online = ref(false)
const settings = ref(false)
const showOnboarding = ref(false)
const stopHotkey = ref('Ctrl+Alt+S')
const dirty = ref(false)
const windowDesktop = ref(false)
const toasts=ref<Toast[]>([])
let toastSequence=0
let notificationCursor:number|undefined
const toastTimers=new Set<ReturnType<typeof setTimeout>>()
function dismissToast(id:number){toasts.value=toasts.value.filter(t=>t.id!==id)}
function toast(message:string,title:string,level:string,runId?:string,system=false){
  toasts.value=toasts.value.filter(t=>!(t.message===message&&t.runId===runId))
  const id=++toastSequence
  toasts.value=[...toasts.value,{id,message,title,level,runId}].slice(-20)
  if(!['warning','error'].includes(level)){
    const timer=setTimeout(()=>{dismissToast(id);toastTimers.delete(timer)},8000);toastTimers.add(timer)
  }
  if(system)void window.pywebview?.api.notify?.(message,title).catch(()=>{})
}
watch(error,v=>{if(v)toast(v,'操作未完成','error',undefined,true)})
watch(notice,v=>{if(v)toast(v,say('绯英提示','提示'),'success',undefined,true)})
async function readNotifications(){
  const result=await api<{items:{seq:number;run_id:string|null;title:string;message:string;level:string}[];cursor:number}>(notificationCursor===undefined?'/notifications':`/notifications?after=${notificationCursor}`)
  notificationCursor=result.cursor
  for(const item of result.items)toast(item.message,item.title,item.level,item.run_id||undefined)
}
async function openNotification(runId:string){
  try{selectedRun.value=await api<Run>(`/runs/${encodeURIComponent(runId)}`);pinnedRun.value=true;settings.value=false;await refresh()}
  catch(e){error.value=(e as Error).message}
}
function notificationClick(event:Event){const id=(event as CustomEvent).detail?.run_id;if(typeof id==='string')void openNotification(id)}
let timer: ReturnType<typeof setInterval> | undefined
let refreshing = false
const activeStatuses = ['queued','running','cancelling']
const statusLabels: Record<string,string> = {queued:'排队中',running:'执行中',cancelling:'停止中',succeeded:'已完成',failed:'失败',cancelled:'已停止',needs_attention:'需要处理',unknown:'待确认',pending:'待执行',skipped:'未执行',waiting_user:'等你处理'}
const label = (state?: string) => statusLabels[state || ''] || state || '未开始'
// Runs are newest first, and 全部执行 queues one run per game: the one actually executing (or stopping) comes first,
// so its pause prompt, status and stop button are not hidden behind a game still waiting in the queue.
const active = computed(() => {
  const live = data.value?.runs.filter(r => activeStatuses.includes(r.status)) || []
  return live.find(r => r.status !== 'queued') || live[0]
})
// A failed item the executor paused on: the user fixes the game, then continues, skips or stops.
const waiting = computed(() => {
  const run = active.value
  const item = run?.status === 'running' ? run.items.find(i => i.status === 'waiting_user') : undefined
  return run && item ? { run, item } : null
})
// A login start (开机自启) counts down before queueing the chosen games; the user may cancel it here.
const clock = ref(Date.now())
const clockTimer = setInterval(() => { clock.value = Date.now() }, 1000)
// Unsaved edits hold back an automatic update's install (and its restart) while they last.
const deferUpdate = () => { if (dirty.value) void api('/update/defer', { method: 'POST' }).catch(() => {}) }
const deferTimer = setInterval(deferUpdate, 20000)
watch(dirty, deferUpdate)
const autorun = computed(() => {
  const pending = data.value?.autorun_pending
  if (!pending) return null
  const names = pending.games.map(id => data.value?.games.find(g => g.id === id)?.short || id)
  return { seconds: Math.max(0, Math.ceil(pending.deadline - clock.value / 1000)), names,
           title: pending.source === 'schedule' ? '定时执行' : '开机自动执行' }
})
const shutdown = computed(() => {
  const pending = data.value?.shutdown_pending
  if (!pending) return null
  return { seconds: Math.max(0, Math.ceil(pending.deadline - clock.value / 1000)),
           reason: pending.reason === 'schedule' ? '到了定时关机时间' : '自动执行已跑完' }
})
function cancelShutdown(){action(async()=>{await api('/power/cancel',{method:'POST'});notice.value='已取消这次自动关机';await refresh()})}
function cancelAutorun(){const title=autorun.value?.title||'自动执行';action(async()=>{await api('/autorun/cancel',{method:'POST'});notice.value='已取消这次'+title;await refresh()})}
const gameInfo = computed(() => data.value?.games.find(g => g.id === game.value))
// Enabled saved accounts whose login stopped working, one row per shown game, until saved again, disabled or deleted.
const expiredLogins = computed(() => shownGames.value.map(g => ({id: g.id, short: g.short,
  names: (data.value?.expired_logins || []).filter(a => a.game === g.id).map(a => a.name)})).filter(row => row.names.length))
const instances = computed(() => data.value?.tool.instances.filter(i => i.supported) || [])
const instance = computed(() => instances.value.find(i => i.id === endfieldInstance.value))
const tasks = computed(() => game.value === 'endfield' ? (instance.value?.tasks.map(t => ({...t,description:'来自 MaaEnd 已启用配置',status:'现有适配器'})) || []) : native.value?.tasks || [])
const profile = computed(() => game.value === 'endfield' ? gameInfo.value?.profiles.find(p => p.instance_id === endfieldInstance.value) : native.value?.profile)
// The right-hand log panel is cleared every (local) day: only today's runs, plus any still active, are shown.
const isToday = (r: Run) => new Date(r.created_at).toDateString() === new Date().toDateString()
const isLive = (r: Run) => activeStatuses.includes(r.status)
const panelRuns = (runs: Run[], g: string) => runs.filter(r => r.game === g && (isToday(r) || isLive(r)))
const pickFollow = (mine: Run[]) => mine.find(isLive) || mine[0] || null
const history = computed(() => panelRuns(data.value?.runs || [], logGame.value))
const enabled = (id: string) => game.value === 'endfield' || !!config.value?.tasks.includes(id)
const currentTask = computed(() => native.value?.tasks.find(t => t.id === selectedTask.value))
// 快速刷取 exists on 拟造花萼 and 凝滞虚影 challenge pages only.
const quickFarmStage = computed(() => ['拟造花萼（金）','拟造花萼（赤）','凝滞虚影'].includes(native.value?.stage_catalog?.stages.find(s => s.value === config.value?.stage)?.category || ''))
const pageTitle = computed(() => selectedTask.value==='equipment'?'装备保留规则':selectedTask.value==='setup'?'游戏与窗口':selectedTask.value==='accounts'?'多账号':currentTask.value?.label || '任务参数')
const canRunSelected = computed(() => !busy.value && online.value && !active.value && !dirty.value && !!profile.value &&
  !!config.value?.tasks.includes(selectedTask.value) && !data.value?.queue_hold)
async function refresh() {
  if (refreshing) return
  refreshing = true
  try {
    const [overview,health] = await Promise.all([api<Overview>('/overview'),api<{worker_running:boolean}>('/health')])
    data.value = overview; online.value = health.worker_running
    await readNotifications()
    endfieldInstance.value = overview.tool.current_instance_id || ''
    const running = overview.runs.find(r => activeStatuses.includes(r.status))
    if ((running?.id || '') !== lastActiveId) {
      lastActiveId = running?.id || ''
      if (running) { pinnedRun.value = false; if (game.value === ALL) allLogGame.value = running.game }
    }
    let target = selectedRun.value
    if (!pinnedRun.value) {
      target = pickFollow(panelRuns(overview.runs, logGame.value))
    } else if (target) target = overview.runs.find(r => r.id === target!.id) || target
    selectedRun.value = target
    if (!target) { logs.value = []; logsLoading.value = false }
    else {
      const fetched = await api<Log[]>(`/runs/${target.id}/logs`)
      cacheLogs(target.id, fetched)
      // The user may have switched pages while the request was in flight.
      if (selectedRun.value?.id === target.id) { logs.value = fetched; logsLoading.value = false }
    }
  } catch (e) { error.value=(e as Error).message; online.value=false }
  finally { refreshing=false }
}
// Show the page's run (and any cached log) immediately; only a first visit shows the skeleton.
function syncLog() {
  const target = pickFollow(panelRuns(data.value?.runs || [], logGame.value))
  selectedRun.value = target
  const cached = target ? logCache.get(target.id) : undefined
  logs.value = cached || []
  logsLoading.value = !!target && !cached
}
async function chooseGame(id: string) {
  // A game button always leaves the settings page; the game already shown needs no reload.
  if (settings.value && id === game.value) { settings.value=false; return }
  if (dirty.value && !window.confirm('参数未保存，切换将放弃修改。继续吗？')) return
  settings.value=false; game.value=id; config.value=null; native.value=null; dirty.value=false; error.value=''; notice.value=''; selectedTask.value=''; pinnedRun.value=false; editAccount.value=''; ownGroups.value=[]; accounts.value=[]
  syncLog()
  detectedWindows.value=[];windowMessage.value='';envResult.value=null;envError.value=''
  if (id !== 'endfield' && id !== ALL) {
    try {
      const result = await api<NativeData>(`/native/${id}`)
      if(game.value!==id)return
      native.value=result; config.value=structuredClone(result.config); selectedTask.value=selectedTask.value || (result.tasks.some(t=>t.id==='power')?'power':result.tasks[0]?.id || '')
      await loadAccounts(id)
      const last = await api<EnvResult|null>(`/native/${id}/env-check`).catch(()=>null)
      if(game.value===id && !envChecking.value)envResult.value=last
    } catch(e) {error.value=(e as Error).message}
  }
  await refresh()
}
function toggleTask(id: string) {
  if (!config.value) return
  config.value.tasks=config.value.tasks.includes(id)?config.value.tasks.filter(t=>t!==id):[...config.value.tasks,id]
  dirty.value=true
}
// 全选 works like MaaEnd's: ticked when every task is on, half-ticked when some are; a click turns all on or all off.
// Like ticking every box by hand, the choice still needs 保存配置.
const tasksAllOn = computed(() => !!config.value && tasks.value.length > 0 && tasks.value.every(t => config.value!.tasks.includes(t.id)))
const tasksSomeOn = computed(() => !!config.value && !tasksAllOn.value && tasks.value.some(t => config.value!.tasks.includes(t.id)))
function setTasks(on: boolean) {
  if (!config.value) return
  config.value.tasks=on?tasks.value.map(t=>t.id):[]
  dirty.value=true
}
async function action(fn:()=>Promise<void>) {
  if(busy.value)return
  busy.value=true;error.value='';notice.value=''
  try{await fn();await refresh()}catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
function save() {
  action(async()=>{
    if(game.value==='endfield') {
      await api('/profiles',{method:'POST',body:JSON.stringify({instance_id:endfieldInstance.value})})
    } else if(config.value && editAccount.value) {
      const current=config.value as Record<string,unknown>
      const groups=Object.fromEntries(ownGroups.value.map(group=>[group,Object.fromEntries(ACCOUNT_GROUPS[group].map(field=>[field,current[field]]))]))
      accounts.value=(await api<{accounts:AccountRow[]}>(`/native/${game.value}/accounts/${editAccount.value}/settings`,{method:'PUT',body:JSON.stringify(groups)})).accounts
    } else if(config.value) {
      if(!config.value.window_title.trim()) {
        await detectWindows()
        if(detectedWindows.value.length>1 && !config.value.window_title.trim()) throw new Error('找到多个游戏窗口，请选择一个后保存。')
      }
      const saved=await api<Profile>(`/native/${game.value}`,{method:'PUT',body:JSON.stringify(config.value)})
      if(native.value){native.value.profile=saved;native.value.config=clone(config.value)}
    }
    dirty.value=false;notice.value=say('配置已保存，绯英记住啦～','配置已保存')
  })
}
function start() {
  if((game.value==='endfield'?!instance.value || !instance.value.tasks.length:!profile.value || dirty.value))return
  action(async()=>{
    const result=await api<{run:Run|null;message?:string}>('/runs',{method:'POST',body:JSON.stringify({profile_id:game.value==='endfield'?'endfield:current':profile.value!.id,request_key:crypto.randomUUID()})})
    if(result.run){selectedRun.value=result.run;logs.value=[];pinnedRun.value=false}
    notice.value=result.message || say('任务已加入统一队列，绯英这就去帮你清日常～','任务已加入队列')
  })
}
function startAll() {
  const chosen=allChosen.value
  if(!chosen.length)return
  action(async()=>{
    // One request per game, in order: the shared FIFO queue finishes a game before the next one starts.
    for(const g of chosen){
      await api('/runs',{method:'POST',body:JSON.stringify({profile_id:g.id==='endfield'?'endfield:current':g.profiles[0]!.id,request_key:crypto.randomUUID()})})
    }
    pinnedRun.value=false
    notice.value=`已加入队列：${chosen.map(g=>g.short).join(' → ')}`
  })
}
// Saved right away; 全部执行, the login start and the daily schedule all queue in this order.
function moveGame(from:number,to:number) {
  const ids=allGames.value.map(g=>g.id)
  if(from===to || to<0 || to>=ids.length || busy.value || active.value)return
  const [id]=ids.splice(from,1);ids.splice(to,0,id!)
  const before=prefs.value
  prefs.value={...before,run_order:ids}
  action(async()=>{
    try{prefs.value=await api<Preferences>('/preferences',{method:'PUT',body:JSON.stringify({run_order:ids})})}
    catch(e){prefs.value=before;throw e}
  })
}
const {dragging:gameDragging,over:gameOver,grabbed:gameGrabbed,end:gameDragEnd,drop:gameDrop}=useDragOrder(moveGame)
function pickRun(event:Event){
  const id=(event.target as HTMLSelectElement).value
  const run=history.value.find(r=>r.id===id)
  pinnedRun.value=!!run
  if(run){selectedRun.value=run;const cached=logCache.get(run.id);logs.value=cached||[];logsLoading.value=!cached}else syncLog()
}
const runTime=(run:Run)=>new Date(run.created_at).toLocaleString('zh-CN',{hour12:false,month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
function startTask(mode:'current'|'navigate'|'settlement') {
  if(!config.value || !profile.value || dirty.value || !config.value.tasks.includes(selectedTask.value))return
  action(async()=>{
    const extra=mode==='navigate'?{navigation_only:true}:mode==='settlement'?{settlement_apply:true}:{}
    const result=await api<{run:Run}>('/runs',{method:'POST',body:JSON.stringify({
      profile_id:profile.value!.id,request_key:crypto.randomUUID(),task_ids:[selectedTask.value],...extra})})
    selectedRun.value=result.run;logs.value=[];pinnedRun.value=false
    notice.value=mode==='navigate'?'已提交副本定位':mode==='settlement'?'已提交结算筛选':'已提交当前选中的任务'
  })
}
function stop() {
  if(!active.value)return
  action(async()=>{selectedRun.value=await api<Run>(`/runs/${active.value!.id}/cancel`,{method:'POST'});pinnedRun.value=false;notice.value='正在停止'})
}
function resolveWaiting(choice: 'continue'|'skip'|'stop') {
  const target = waiting.value
  if(!target)return
  action(async()=>{
    selectedRun.value=await api<Run>(`/runs/${target.run.id}/resolve`,{method:'POST',body:JSON.stringify({item_id:target.item.id,action:choice})})
    pinnedRun.value=false
    notice.value=choice==='continue'?say('好的，绯英重新核对画面后再试一次','将重新核对画面后重试这一项'):choice==='skip'?say('好的，跳过这一项继续','已跳过这一项，继续执行'):say('好的，这次任务到此为止','已停止本次任务')
  })
}
function inspect() {
  if(!config.value)return
  action(async()=>{
    const result=await api<{words:{text:string}[];message:string}>(`/native/${game.value}/inspect`,{method:'POST',body:JSON.stringify(config.value)})
    notice.value=result.message+'。识别到：'+result.words.slice(0,18).map(w=>w.text).join(' / ')
  })
}
function readStage() {
  if(!config.value)return
  const current=config.value,currentGame=game.value,path=current.game_path,title=current.window_title
  action(async()=>{
    const result=await api<{stage:Stage;message:string}>(`/native/${currentGame}/stage/inspect`,{method:'POST',body:JSON.stringify({game_path:path,window_title:title})})
    if(config.value!==current || current.game_path!==path || current.window_title!==title)return
    stagePicker.value?.accept(result.stage);current.stage=result.stage.value;dirty.value=true;notice.value=result.message
  })
}
async function runEnvCheck() {
  if(!config.value || envChecking.value)return
  const currentGame=game.value
  envChecking.value=true;envError.value=''
  try {
    const result=await api<EnvResult>(`/native/${currentGame}/env-check`,{method:'POST',body:JSON.stringify(config.value)})
    if(game.value===currentGame)envResult.value=result
  } catch(e){if(game.value===currentGame)envError.value=(e as Error).message}
  finally{envChecking.value=false}
}
async function detectWindows() {
  if(!config.value || detecting.value)return
  const current=config.value, path=current.game_path, currentGame=game.value
  detecting.value=true;windowMessage.value=''
  try {
    const result=await api<{windows:GameWindow[];message:string}>(`/native/${currentGame}/windows`,{method:'POST',body:JSON.stringify({game_path:path})})
    if(config.value!==current || current.game_path!==path)return
    detectedWindows.value=result.windows;windowMessage.value=result.message
    if(result.windows.length===1){current.window_title=result.windows[0]!.title;dirty.value=true;windowMessage.value='已识别并填入游戏窗口标题。'}
  } catch(e){if(config.value===current)windowMessage.value=(e as Error).message}
  finally{detecting.value=false}
}
async function selectExe(){try{const result=await window.pywebview?.api.select_executable();if(result && config.value){config.value.game_path=result;config.value.window_title='';detectedWindows.value=[];dirty.value=true;await detectWindows()}}catch(e){error.value=(e as Error).message}}
async function selectEndfieldLauncher(){
  const path=await window.pywebview?.api.select_executable()
  if(!path)return
  await action(async()=>{await api('/settings',{method:'PUT',body:JSON.stringify({endfield_launcher_path:path})});notice.value='启动器路径已保存'})
}
function launchEndfield(){action(async()=>{
  const result=await api<{run:Run|null;message?:string}>('/runs',{method:'POST',body:JSON.stringify({profile_id:'endfield:current',request_key:crypto.randomUUID(),endfield_launch_only:true})})
  if(result.run){selectedRun.value=result.run;pinnedRun.value=false}
  notice.value=result.message||'已加入仅启动游戏任务；不执行 MaaEnd 日常'
})}
async function selectMaaEnd(){
  const path=await window.pywebview?.api.select_folder()
  if(!path)return
  await action(async()=>{await api('/settings',{method:'PUT',body:JSON.stringify({maaend_path:path})});notice.value='MaaEnd 文件夹已保存';await refresh()})
}
function exportDiagnostics(){action(async()=>{const r=await api<{path:string}>('/diagnostics',{method:'POST'});notice.value='诊断包已导出：'+r.path})}
function openMaaEndSite(){action(async()=>{await api('/open-url',{method:'POST',body:JSON.stringify({url:'https://maaend.com/'})});notice.value='已在浏览器打开 MaaEnd 官网'})}
async function startupChecks(){
  try{stopHotkey.value=(await api<{label:string}>('/stop-hotkey')).label}catch{/* keep the default label */}
  try{showOnboarding.value=!(await api<{done:boolean}>('/onboarding')).done}catch{/* offline: retried on next start */}
  let autoUpdate=false
  try{
    const auto=await api<{enabled:boolean;last:{from:string;to:string}|null}>('/update/auto')
    const current=(await api<{current:string}>('/update')).current
    autoUpdate=auto.enabled
    const seen=(()=>{try{return localStorage.getItem('auto-updated-seen')}catch{return null}})()
    if(auto.last && auto.last.to===current && seen!==auto.last.to){
      toast(`已从 v${auto.last.from} 自动更新到 v${auto.last.to}`,say('绯英更新好啦','更新完成'),'info')
      try{localStorage.setItem('auto-updated-seen',auto.last.to)}catch{/* shown again next start */}
    }
  }catch{/* older service: no automatic update */}
  try{
    const update=await api<{latest:{version:string;newer:boolean}|null;self_update:boolean}>('/update/check?auto=1')
    // With automatic update on, the platform downloads and installs it by itself.
    if(update.latest?.newer && !autoUpdate)toast(`发现新版本 v${update.latest.version}`,say('绯英有新版本啦','发现新版本'),'info')
  }catch{/* no network or no release yet: stay quiet */}
}
function openMaa() {action(async()=>{const r=await api<{message:string}>('/tools/endfield/open',{method:'POST'});notice.value=r.message})}
async function openGamePage(id:string,task:string){
  // From settings straight to a game's own page (游戏与窗口, 装备保留规则).
  await chooseGame(id)
  if(task && game.value===id)selectedTask.value=task
}
async function viewRun(run:Run){selectedRun.value=run;pinnedRun.value=true;await refresh()}
onMounted(async()=>{windowDesktop.value=!!window.pywebview;window.addEventListener('hub-notification-click',notificationClick);window.addEventListener('pywebviewready',()=>{windowDesktop.value=true})
  try{prefs.value=await api<Preferences>('/preferences')}catch{/* older service: show everything */}
  await chooseGame(ALL);timer=setInterval(refresh,2000);void startupChecks()})
onUnmounted(()=>{if(timer)clearInterval(timer);clearInterval(clockTimer);clearInterval(deferTimer);for(const timer of toastTimers)clearTimeout(timer);window.removeEventListener('hub-notification-click',notificationClick)})
</script>

<template>
  <div :class="['hub',{plain}]">
    <Onboarding v-if="showOnboarding" :prefs="prefs" @prefs="prefs=$event" @done="showOnboarding=false;void refresh()" />
    <ToastCenter :items="toasts" @dismiss="dismissToast" @open="openNotification" />
    <header class="app-header"><div class="brand"><img class="brand-icon" :src="plain?avatarSrc(prefs):brandIcon" :alt="appName"><div><strong>{{appName}}</strong><small>{{say('绯英无聊中，顺手帮你清日常 ♪','自动完成游戏日常任务')}}</small></div></div><nav aria-label="主菜单"><button :class="{chosen:!settings && game==='all'}" @click="chooseGame('all')">全部执行</button><button v-for="g in shownGames" :key="g.id" :class="{chosen:!settings && game===g.id}" @click="chooseGame(g.id)">{{g.short}}</button><button class="nav-settings" :class="{chosen:settings}" :aria-current="settings ? 'page' : undefined" @click="settings=true"><Icon name="settings" :size="15" />设置</button></nav><span class="connection" :class="{offline:!online}">{{online?'执行器在线':'连接中'}}</span></header>
    <div v-if="autorun" class="alert wait" role="status"><div class="wait-text"><strong>{{autorun.title}}：{{autorun.seconds}} 秒后开始</strong><span>按顺序执行 {{autorun.names.join(' → ')}}；按 {{stopHotkey}} 可取消。</span></div><div class="wait-actions"><button class="secondary" :disabled="busy" @click="cancelAutorun">取消这次{{autorun.title}}</button></div></div>
    <div v-if="shutdown" class="alert wait" role="status"><div class="wait-text"><strong>自动关机：{{shutdown.seconds}} 秒后关机</strong><span>{{shutdown.reason}}；按 {{stopHotkey}} 可取消。</span></div><div class="wait-actions"><button class="secondary" :disabled="busy" @click="cancelShutdown">取消关机</button></div></div>
    <div v-if="error" class="alert error">{{error}}<button @click="error=''">关闭</button></div>
    <div v-if="waiting" class="alert wait" role="alert"><div class="wait-text"><strong>{{say('绯英卡住啦','需要处理')}}：「{{waiting.item.label}}」</strong><span>{{waiting.item.reason}}</span><small>在游戏里处理后选择下一步；等待期间不操作游戏。</small></div><div class="wait-actions"><button class="start" :disabled="busy" @click="resolveWaiting('continue')">处理好了，继续</button><button class="secondary" :disabled="busy" @click="resolveWaiting('skip')">跳过此项</button><button class="secondary" :disabled="busy" @click="resolveWaiting('stop')">停止任务</button><button class="quiet" :disabled="busy" @click="exportDiagnostics">导出诊断包</button></div></div>
    <div v-for="row in expiredLogins" :key="'expired-'+row.id" class="alert wait expired-login" role="status" :data-game="row.id"><div class="wait-text"><strong>{{row.short}}「{{row.names.join('、')}}」登录失效</strong><span>在游戏里重新登录，再点「保存当前账号」。</span></div><div class="wait-actions"><button class="secondary" @click="openGamePage(row.id,'accounts')">去多账号</button></div></div>
    <div v-if="data?.queue_hold" class="alert error">队列已暂停：{{data.queue_hold}}<button :disabled="busy" @click="action(async()=>{await api('/queue/resume',{method:'POST',body:JSON.stringify({checked_tools_stopped:true})})})">确认工具已停止后恢复</button></div>
    <main :class="['workbench',{'settings-open':settings}]">
      <aside v-show="!settings" class="task-panel">
        <template v-if="game==='all'">
          <div class="panel-title"><strong>各游戏最近一次</strong></div>
          <div class="task-list">
            <div v-for="g in allGames" :key="g.id" :class="['task-row',{selected:allLogGame===g.id}]"><button @click="allLogGame=g.id;pinnedRun=false;syncLog()"><strong>{{g.short}}</strong></button><span class="task-state">{{g.last?label(g.last.status):'未开始'}}</span></div>
          </div>
        </template>
        <template v-else>
        <div class="panel-title"><strong>{{gameInfo?.short || '游戏'}}日常</strong><span>{{game==='endfield'?tasks.length:config?.tasks.length || 0}} 项启用</span></div>
        <label v-if="game!=='endfield' && config && accounts.length" class="account-switch">正在设置<select :value="editAccount" :disabled="!!active" @change="chooseAccount"><option value="">默认</option><option v-for="a in accounts" :key="a.id" :value="a.id">{{a.name}}{{a.enabled?'':'（停用）'}}</option></select></label>
        <label v-if="editAccount" class="check account-own"><input type="checkbox" :checked="own('tasks')" :disabled="!!active" @change="toggleOwn('tasks')">这个账号单独设置任务勾选</label>
        <label v-if="game!=='endfield' && config" class="check select-all"><input type="checkbox" :checked="tasksAllOn" :indeterminate="tasksSomeOn" :disabled="!!active || locked('tasks')" @change="setTasks(!tasksAllOn)">全选</label>
        <div v-if="game==='endfield'" class="instance-choice"><div class="window-value"><span class="field-label">MaaEnd 当前实例</span><p>{{instance?.name || '请先在 MaaEnd 中选中 PC 前台实例'}}</p></div></div>
        <div class="task-list">
          <template v-for="(task,index) in tasks" :key="task.id">
            <p v-if="game!=='endfield' && (index===0 || task.id==='email')" class="task-phase-label">{{index===0?'日常操作':'收尾领奖'}}</p>
            <div :class="['task-row',{selected:selectedTask===task.id}]"><input type="checkbox" :aria-label="`启用${task.label}`" :checked="enabled(task.id)" :disabled="game==='endfield' || !!active || locked('tasks')" @change="toggleTask(task.id)"><button @click="selectedTask=task.id;settings=false"><strong>{{task.label}}</strong></button><span v-if="selectedRun?.items.find(i=>i.id===task.id && i.label===task.label)" class="task-state">{{label(selectedRun.items.find(i=>i.id===task.id)?.status)}}</span></div>
          </template>
        </div>
        <template v-if="game!=='endfield'">
          <p class="task-phase-label">{{gameInfo?.short || ''}}设置</p>
          <div class="side-links">
            <button class="side-link" :class="{chosen:selectedTask==='equipment'}" @click="selectedTask='equipment';settings=false">装备保留规则</button>
            <button class="side-link" :class="{chosen:selectedTask==='accounts'}" @click="selectedTask='accounts';settings=false">多账号</button>
            <button class="side-link" :class="{chosen:selectedTask==='setup'}" @click="selectedTask='setup';settings=false">游戏与窗口</button>
          </div>
          <EquipmentAssist :key="game" :game="game" :disabled="dirty || busy || !online || !!active || !!data?.queue_hold" />
        </template>
        </template>
      </aside>
      <section class="config-panel">
        <template v-if="settings"><div class="panel-title"><strong>设置与执行记录</strong></div><SettingsPage :games="allGames" :all-games="data?.games || []" :prefs="prefs" :history="history" @prefs="prefs=$event" :busy="busy" :busy-run="!!active" :label="label" @notice="notice=$event" @hotkey="stopHotkey=$event" @view-run="viewRun" @open-game="openGamePage" @test-notify="action(async()=>{await api('/notifications/test',{method:'POST'})})" @diagnostics="exportDiagnostics" @feedback="action(async()=>{await api('/open-url',{method:'POST',body:JSON.stringify({url:'https://github.com/SuperWoNiu12138/feiying-daily-hub/issues'})})})" @onboarding="showOnboarding=true" /></template>
        <template v-else-if="game==='all'"><div class="panel-title"><strong>全部执行</strong></div><div class="form-section"><h1>全部执行</h1><p class="muted">勾选的游戏从上到下依次执行，使用各自保存的任务。拖动调整顺序。</p><label class="check select-all"><input type="checkbox" :checked="gamesAllOn" :indeterminate="!!allChosen.length && !gamesAllOn" :disabled="!!active || !allGames.some(g=>g.ready)" @change="setAllSelected(gamesAllOn?[]:allGames.map(g=>g.id))">全选</label><div class="all-games"><div v-for="(g,index) in allGames" :key="g.id" :class="['all-game-row',{dragging:gameDragging===index,'over-up':gameDragging!==null&&gameOver===index&&index<gameDragging,'over-down':gameDragging!==null&&gameOver===index&&index>gameDragging}]" :draggable="!active&&!busy&&gameGrabbed===index" @dragstart="gameDragging=index" @dragend="gameDragEnd" @dragover.prevent="gameOver=index" @drop.prevent="gameDrop(index)"><span class="all-game-handle" :class="{disabled:!!active}" role="button" tabindex="0" :aria-label="`拖动排序${g.short}（也可用上下方向键）`" @mousedown="gameGrabbed=index" @mouseup="gameGrabbed=null" @keydown.up.prevent="moveGame(index,index-1)" @keydown.down.prevent="moveGame(index,index+1)">⋮⋮</span><label :class="['check','all-game',{disabled:!g.ready}]"><input type="checkbox" :aria-label="`执行${g.short}`" :checked="g.ready && allSelected.includes(g.id)" :disabled="!g.ready || !!active" @change="toggleAll(g.id)"><span><strong>{{g.short}}</strong><small>{{g.ready?(g.last?`最近一次：${label(g.last.status)}`:'还没有执行记录'):g.reason}}</small></span></label></div></div><div class="action-row"><button class="start" :disabled="busy || !online || !!active || !allChosen.length || !!data?.queue_hold" @click="startAll">全部执行（{{allChosen.length}} 个游戏）</button></div></div></template>
        <template v-else-if="game==='endfield'"><div class="panel-title"><strong>MaaEnd 启动与执行</strong></div><div class="form-section"><h1>终末地</h1><p class="muted">{{data?.tool.message}}</p><label>MaaEnd 文件夹<input :value="data?.tool.path || '未选择'" readonly></label><div class="action-row"><button class="secondary" :disabled="busy || !!active || !windowDesktop" @click="selectMaaEnd">选择 MaaEnd 文件夹</button><button class="secondary" :disabled="busy" @click="openMaaEndSite">打开 MaaEnd 官网下载</button></div><label>鹰角官方启动器<input :value="data?.tool.launcher_path || '未指定，从游戏目录查找'" readonly></label><div class="action-row"><button class="secondary" :disabled="busy || !!active || !windowDesktop" @click="selectEndfieldLauncher">选择启动器 Launcher.exe</button><button class="secondary" :disabled="busy || !!active || !instance || !online" @click="launchEndfield">仅启动终末地（不执行日常）</button><button class="secondary" :disabled="busy || !!active" @click="openMaa">打开 MaaEnd（不执行日常）</button></div><p class="hint">任务在 MaaEnd 中设置，使用它当前选中的实例。</p><h2>已启用任务</h2><div class="chips"><span v-for="task in instance?.tasks" :key="task.id">{{task.label}}</span></div></div></template>
        <template v-else-if="config">
          <div class="panel-title"><strong>{{pageTitle}}</strong></div>
          <div class="form-section" @input="dirty=true">
            <h1>{{pageTitle}}</h1>
            <p v-if="currentTask?.description" class="muted page-desc">{{currentTask.description}}</p>
            <div v-if="currentTask && !editAccount" class="action-row">
              <template v-if="selectedTask==='power'"><button class="secondary" :disabled="!canRunSelected" @click="startTask('navigate')">定位副本（不挑战）</button><button v-if="game==='starrail'" class="secondary" :disabled="!canRunSelected || !config.filter_equipment" @click="startTask('settlement')">筛选当前结算</button></template>
              <button v-else class="secondary" :disabled="!canRunSelected" @click="startTask('current')">执行此项</button>
            </div>

            <AccountList v-if="selectedTask==='accounts'" :key="game" :game="game" :locked="!!active || !online" @notice="notice=$event" @changed="loadAccounts(game)" />
            <template v-else-if="selectedTask==='setup'">
              <p v-if="editAccount" class="hint">所有账号共用，在「默认」下修改。</p>
              <fieldset class="scope" :disabled="!!editAccount">
              <label>配置名称<input v-model="config.name" maxlength="80"></label>
              <label>游戏程序路径<input v-model="config.game_path" placeholder="游戏本体 EXE，不是启动器"><button v-if="!!windowDesktop" class="secondary" @click="selectExe">选择程序</button></label>
              <div class="window-choice"><div class="section-line"><span class="field-label">游戏窗口</span><button class="secondary" :disabled="detecting || !config.game_path" @click="detectWindows">{{detecting?'识别中…':'识别窗口'}}</button></div><p class="window-value">{{config.window_title || '开始时按游戏程序自动识别'}}</p><label v-if="detectedWindows.length>1">选择游戏窗口<select v-model="config.window_title" @change="dirty=true"><option value="" disabled>请选择</option><option v-for="(w,index) in detectedWindows" :key="index" :value="w.title">{{w.title}}（进程 {{w.pid}}）</option></select></label><p v-if="windowMessage" class="hint" role="status">{{windowMessage}}</p><details><summary>高级：手动填写标题</summary><label>游戏窗口完整标题<input v-model="config.window_title" placeholder="未填写" maxlength="120"></label></details></div>
              <label>截图方式<select v-model="config.capture_method" @change="dirty=true"><option value="auto">自动（推荐）</option><option value="FramePool">Windows 图形捕获</option><option value="PrintWindow">PrintWindow</option><option value="GDI">BitBlt</option></select></label><p class="hint">自动模式依次尝试 Windows 图形捕获、PrintWindow、BitBlt。</p>
              <section class="env-check" aria-labelledby="env-check-title">
                <div class="section-line"><span id="env-check-title" class="field-label">运行环境检测</span><button class="secondary" :disabled="envChecking || !!active || !config.game_path" @click="runEnvCheck">{{envChecking?'检测中…':'检测运行环境'}}</button></div>
                <p class="hint">游戏停在大世界时，检测窗口、截图方式、分辨率、识别余量、亮度和 HDR。不操作游戏。</p>
                <p v-if="envError" class="hint env-error" role="alert">{{envError}}</p>
                <div v-if="envResult" class="env-result" role="status">
                  <p :class="['env-summary', envResult.status]">{{envResult.summary}}<span class="muted">（{{envResult.checked_at.replace('T',' ')}}）</span></p>
                  <ul class="env-items">
                    <li v-for="it in envResult.items" :key="it.key" :class="it.status">
                      <span class="env-mark">{{ENV_MARK[it.status]}}</span><span class="env-label">{{it.label}}</span><span class="env-value">{{it.value}}</span>
                      <p v-if="it.advice" class="env-advice">{{it.advice}}</p>
                    </li>
                  </ul>
                </div>
              </section>
              <div class="form-grid"><label>任务超时（分钟）<input :value="config.timeout_seconds/60" type="number" min="1" max="720" @input="config.timeout_seconds=Number(($event.target as HTMLInputElement).value)*60"></label><button class="secondary detect" :disabled="busy || !!active || !config.game_path" @click="inspect">只读检测画面</button></div>
              </fieldset>
            </template>

            <template v-else-if="selectedTask==='power'">
              <label v-if="editAccount" class="check account-own"><input type="checkbox" :checked="own('power')" :disabled="!!active" @change="toggleOwn('power')">这个账号单独设置清体力</label>
              <fieldset class="scope" :disabled="locked('power')">
              <StagePicker :key="game+formVersion" :game="game" v-if="native?.stage_catalog" ref="stagePicker" v-model="config.stage" :catalog="native.stage_catalog" :can-read="game==='starrail' && !!config.game_path && !active" :reading="busy" @read="readStage" @update:model-value="dirty=true" />
              <label>刷本次数<select v-if="game==='starrail'" :value="config.rounds===0?'current_power':'fixed'" @change="config.rounds=($event.target as HTMLSelectElement).value==='current_power'?0:1;dirty=true"><option value="current_power">按当前开拓力刷满</option><option value="fixed">手动指定轮数</option></select><select v-else disabled><option>按当前电量刷满</option></select></label>
              <label v-if="game==='starrail' && config.rounds!==0">挑战轮数<input v-model.number="config.rounds" type="number" min="1" max="100"></label>
              <p class="hint">不使用药品、储备或货币补充体力。</p>
              <h2>战斗</h2>
              <template v-if="game==='starrail'">
                <label class="check"><input v-model="config.auto_battle_confirmed" type="checkbox">已选好队伍，允许开启游戏内自动战斗</label>
                <template v-if="quickFarmStage">
                  <label class="check"><input v-model="config.sr_quick_farm" type="checkbox">用快速刷取</label>
                  <p class="hint">每次消耗开拓力和 1 张券，不战斗。券不够时剩余次数战斗。</p>
                </template>
              </template>
              <template v-else>
                <label>战斗方式<select v-model="config.zzz_battle_mode" @change="config.zzz_battle_mode==='remi_hold' && (config.zzz_preset_team=0)"><option value="remi_hold">蕾米埃尔长按（已实测）</option><option value="generic">通用循环（任意队伍，待实测）</option></select></label>
                <label v-if="config.zzz_battle_mode==='generic'">出战队伍<select v-model.number="config.zzz_preset_team"><option :value="0">使用游戏里当前的队伍</option><option v-for="n in 6" :key="n" :value="n">预备编队第 {{n}} 支</option></select></label>
                <p class="hint">{{config.zzz_battle_mode==='generic' ? '连点普攻，每 2 秒按 E、每 3 秒按 Q，不闪避、不切人。' : '需要 1 号位是蕾米埃尔，否则从预备编队中查找。'}}</p>
                <label class="check"><input v-model="config.zzz_hold_attack_confirmed" type="checkbox">{{config.zzz_battle_mode==='generic' ? '允许自动战斗按键（普攻 / E / Q）' : '蕾米埃尔在 1 号位，允许自动长按攻击'}}</label>
                <template v-if="native?.stage_catalog && config.stage.startsWith('zzz:')">
                  <h2>以太电池</h2>
                  <label class="check"><input v-model="config.zzz_craft_batteries" type="checkbox">先合成以太电池</label>
                  <label v-if="config.zzz_craft_batteries">合成数量<input v-model.number="config.zzz_craft_count" type="number" min="1" max="99"></label>
                  <label class="check"><input v-model="config.zzz_battery_sweep" type="checkbox">用以太电池自动战斗</label>
                  <label v-if="config.zzz_battery_sweep">自动战斗次数<input v-model.number="config.zzz_sweep_count" type="number" min="1" max="99"></label>
                  <p class="hint">合成每个消耗 60 电量、1 张储值电卡、100 丁尼，电量不够时按能合成的数量合成。以太电池不够自动战斗次数时改为普通挑战；之后剩余电量继续挑战。</p>
                </template>
              </template>
              </fieldset>
              <h2>装备筛选</h2>
              <label v-if="editAccount" class="check account-own"><input type="checkbox" :checked="own('equipment')" :disabled="!!active" @change="toggleOwn('equipment')">这个账号单独设置装备规则</label>
              <fieldset class="scope" :disabled="locked('equipment')">
              <label class="check"><input v-model="config.filter_equipment" type="checkbox">{{game==='starrail'?'遗器':'驱动盘'}}本每次结算按装备保留规则筛选</label>
              <template v-if="config.filter_equipment && native"><RuleEditor :key="formVersion" v-model:discard-unconfigured-sets="config.discard_unconfigured_sets" :rules="config.rules" :catalog="native.catalog" :game="game" @change="dirty=true" /><label v-if="game!=='starrail'" class="check"><input v-model="config.allow_partial_discard" type="checkbox">允许只按当前显示的词条弃置未揭示全部副词条的驱动盘</label><p v-if="game!=='starrail' && !config.allow_partial_discard" class="hint">不勾选时，只有三条副词条的盘：已有必带词条（没设必带时，副带词条加上第4条仍可能够数）的不锁不弃，其余弃置。</p><label class="check"><input v-model="config.skip_unreadable_equipment" type="checkbox">识别不出或待核对的装备保持原样并继续</label><label>重新识别时长（秒）<input v-model.number="config.equipment_reread_seconds" type="number" min="0" max="300"></label></template>
              </fieldset>
            </template>

            <template v-else-if="selectedTask==='equipment' && native">
              <p class="hint">与清体力共用，在结算时筛选。</p>
              <label v-if="editAccount" class="check account-own"><input type="checkbox" :checked="own('equipment')" :disabled="!!active" @change="toggleOwn('equipment')">这个账号单独设置装备规则</label>
              <fieldset class="scope" :disabled="locked('equipment')">
              <RuleEditor :key="formVersion" v-model:discard-unconfigured-sets="config.discard_unconfigured_sets" :rules="config.rules" :catalog="native.catalog" :game="game" @change="dirty=true" />
              <label v-if="game!=='starrail'" class="check"><input v-model="config.allow_partial_discard" type="checkbox">允许只按当前显示的词条弃置未揭示全部副词条的驱动盘</label><p v-if="game!=='starrail' && !config.allow_partial_discard" class="hint">不勾选时，只有三条副词条的盘：已有必带词条（没设必带时，副带词条加上第4条仍可能够数）的不锁不弃，其余弃置。</p><label class="check"><input v-model="config.skip_unreadable_equipment" type="checkbox">识别不出或待核对的装备保持原样并继续</label><label>重新识别时长（秒）<input v-model.number="config.equipment_reread_seconds" type="number" min="0" max="300"></label>
              </fieldset>
            </template>

            <template v-else-if="selectedTask==='coffee'"><label v-if="editAccount" class="check account-own"><input type="checkbox" :checked="own('coffee')" :disabled="!!active" @change="toggleOwn('coffee')">这个账号单独设置饮品</label><fieldset class="scope" :disabled="locked('coffee')"><CoffeePicker v-if="native?.coffee_catalog" :key="formVersion" v-model="config.coffee" :catalog="native.coffee_catalog" @update:model-value="dirty=true" /><label class="check"><input v-model="config.allow_coffee_purchase" type="checkbox">允许购买此饮品并承担对应花费</label></fieldset></template>
            <datalist id="stat-options"><option v-for="stat in native?.stats" :key="stat" :value="stat" /></datalist>
          </div>
        </template><p v-else class="empty">{{say('绯英正在翻配置……','正在读取配置……')}}</p>
      </section>
      <aside v-show="!settings" class="log-panel"><div class="panel-title"><strong>{{say('绯英的日常记录','执行记录')}}</strong><span>{{selectedRun?label(selectedRun.status):'未开始'}}</span></div><div v-if="game==='all'" class="log-tabs"><button v-for="g in allGames" :key="g.id" :class="{chosen:allLogGame===g.id}" @click="allLogGame=g.id;pinnedRun=false;syncLog()">{{g.short}}</button></div><LogFeed :logs="logs" :run="selectedRun" :loading="logsLoading" /><div v-if="history.length>1" class="recent"><select aria-label="历史执行记录" :value="pinnedRun?selectedRun?.id:''" @change="pickRun"><option value="">最新一次（自动跟随）</option><option v-for="r in history.slice(0,12)" :key="r.id" :value="r.id">{{runTime(r)}} · {{label(r.status)}}</option></select></div></aside>
    </main>
    <footer class="run-bar"><div><strong>{{active?label(active.status):game==='all'?(allChosen.length?`已选 ${allChosen.length} 个游戏`:'请勾选要执行的游戏'):game==='endfield'?(instance?'使用 MaaEnd 当前实例':'请在 MaaEnd 选择实例'):dirty?'参数未保存':profile?'配置已保存':'尚未保存配置'}}</strong><small>{{waiting?say('绯英在等你处理，现在可以放心操作游戏','等待你处理，现在可以操作游戏'):active?say(`绯英正在帮你打游戏，先别抢鼠标哦；按 ${stopHotkey} 可随时一键停止`,`正在执行，不要操作鼠标和键盘；按 ${stopHotkey} 停止`):say('绯英摸鱼中，随时可以开工～','空闲')}}</small></div><button v-if="game!=='endfield' && game!=='all'" class="secondary" :disabled="busy || !!active || !config" @click="save">保存配置</button><button v-if="game==='all'" class="start" :disabled="busy || !online || !!active || !allChosen.length || !!data?.queue_hold" @click="startAll">全部执行</button><button v-else class="start" :disabled="busy || !online || (game==='endfield'?!instance || !instance.tasks.length:!profile || dirty) || !!active || !!data?.queue_hold" @click="start">开始</button><button class="secondary" :title="`快捷键 ${stopHotkey}`" :disabled="busy || !active || active.status==='cancelling'" @click="stop">停止</button></footer>
  </div>
</template>
