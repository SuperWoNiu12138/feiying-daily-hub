<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from './types'
import { say } from './theme'

const props = defineProps<{ busyRun: boolean }>()
const emit = defineEmits<{ notice: [text: string] }>()

interface Latest { version: string; notes: string; url: string; newer: boolean }
interface Status { phase: string; message: string; downloaded: number; total: number; current: string; self_update: boolean; latest: Latest | null; releases_url: string; sources: string[] }

const status = ref<Status | null>(null)
const working = ref(false)
const error = ref('')
// '' = automatic: GitHub first, then mirrors; slow or unreachable sources are skipped.
const source = ref('')
let timer: ReturnType<typeof setInterval> | undefined

const progress = computed(() => status.value && status.value.total ? Math.round(status.value.downloaded / status.value.total * 100) : 0)

async function run(fn: () => Promise<void>) {
  working.value = true; error.value = ''
  try { await fn() } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { working.value = false }
}
async function refresh() {
  status.value = await api<Status>('/update')
  if (status.value.phase !== 'downloading' && timer) { clearInterval(timer); timer = undefined }
}
const check = () => run(async () => {
  status.value = await api<Status>('/update/check')
  emit('notice', status.value.latest?.newer ? `发现新版本 v${status.value.latest.version}` : '已是最新版本')
})
const download = () => run(async () => {
  status.value = await api<Status>('/update/download' + (source.value ? '?source=' + encodeURIComponent(source.value) : ''), { method: 'POST' })
  timer = timer || setInterval(() => { void refresh() }, 1000)
})
const install = () => run(async () => {
  status.value = await api<Status>('/update/install', { method: 'POST' })
  emit('notice', say('正在安装新版本，绯英马上回来～', '正在安装新版本，完成后自动重新打开'))
})
const openReleases = () => run(async () => { await api('/open-url', { method: 'POST', body: JSON.stringify({ url: status.value?.releases_url }) }) })
onMounted(() => { void refresh() })
onBeforeUnmount(() => { if (timer) clearInterval(timer) })
</script>

<template>
  <section class="update-panel">
    <h2>版本与更新</h2>
    <p class="muted">当前版本 v{{ status?.current }}<template v-if="status?.latest">；最新 v{{ status.latest.version }}</template></p>
    <div class="action-row">
      <button class="secondary" :disabled="working || status?.phase === 'downloading'" @click="check">检查更新</button>
      <button v-if="status?.latest?.newer && status.self_update && status.phase !== 'ready' && status.phase !== 'restarting'" class="start"
              :disabled="working || status.phase === 'downloading'" @click="download">下载 v{{ status.latest.version }}</button>
      <button v-if="status?.phase === 'ready'" class="start" :disabled="working || props.busyRun" @click="install">安装并重启</button>
      <button class="secondary" :disabled="working" @click="openReleases">打开发布页</button>
    </div>
    <label v-if="status?.latest?.newer && status.self_update && status.phase !== 'ready'" class="source">下载线路
      <select v-model="source" :disabled="status.phase === 'downloading'">
        <option value="">自动</option>
        <option v-for="name in status.sources" :key="name" :value="name">优先 {{ name }}</option>
      </select>
    </label>
    <p v-if="status?.phase === 'downloading'" class="muted">{{ status.message }} {{ progress }}%</p>
    <p v-else-if="status?.message" class="muted">{{ status.message }}</p>
    <p v-if="status?.phase === 'ready' && props.busyRun" class="hint">有任务正在执行，等它结束后再安装。</p>
    <p v-if="status && !status.self_update" class="hint">这是开发版，不支持应用内更新。</p>
    <details v-if="status?.latest?.newer && status.latest.notes" class="update-notes"><summary>更新内容</summary><pre>{{ status.latest.notes }}</pre></details>

    <p v-if="error" class="risk">{{ error }}</p>
  </section>
</template>

<style scoped>
.source { max-width: 420px; }
.risk { color: #c0392b; font-size: 12px; line-height: 1.8; font-weight: 500; }
.update-notes pre { white-space: pre-wrap; font: inherit; font-size: 12px; background: var(--fy-fbedf2, #fbedf2); padding: 12px; border-radius: 8px; }
</style>
