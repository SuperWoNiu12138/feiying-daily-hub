<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from './types'

interface Spec { ctrl: boolean; alt: boolean; shift: boolean; win: boolean; key: string }
interface Hotkey { spec: Spec; label: string; active: boolean; error: string; default: Spec }

const emit = defineEmits<{ changed: [label: string]; notice: [text: string] }>()
const hotkey = ref<Hotkey | null>(null)
const draft = ref<Spec | null>(null)
const capturing = ref(false)
const error = ref('')
const working = ref(false)

const labelOf = (s: Spec) => [s.ctrl && 'Ctrl', s.alt && 'Alt', s.shift && 'Shift', s.win && 'Win', s.key].filter(Boolean).join('+')

async function load() { hotkey.value = await api<Hotkey>('/stop-hotkey'); emit('changed', hotkey.value.label) }

// KeyboardEvent.code: KeyS → S, Digit5 → 5, F5 → F5, Pause, End. Modifier-only presses are ignored.
function keyName(code: string) {
  if (/^Key[A-Z]$/.test(code)) return code.slice(3)
  if (/^Digit\d$/.test(code)) return code.slice(5)
  if (/^F([1-9]|1[0-2])$/.test(code) || code === 'Pause' || code === 'End') return code
  return ''
}
function capture(event: KeyboardEvent) {
  event.preventDefault()
  const key = keyName(event.code)
  if (!key) return
  draft.value = { ctrl: event.ctrlKey, alt: event.altKey, shift: event.shiftKey, win: event.metaKey, key }
  capturing.value = false
  error.value = draft.value.ctrl || draft.value.alt ? '' : '需要同时按住 Ctrl 或 Alt'
}
async function save(spec: Spec) {
  working.value = true; error.value = ''
  try {
    hotkey.value = await api<Hotkey>('/stop-hotkey', { method: 'PUT', body: JSON.stringify(spec) })
    draft.value = null
    emit('changed', hotkey.value.label)
    emit('notice', `快捷键已改为 ${hotkey.value.label}`)
  } catch (e) { error.value = e instanceof Error ? e.message : String(e) } finally { working.value = false }
}
onMounted(() => { void load() })
</script>

<template>
  <section v-if="hotkey">
    <h2>一键停止快捷键</h2>
    <p class="muted">在任何窗口按下都会停止所有任务。需包含 Ctrl 或 Alt。</p>
    <p class="muted">当前：<strong>{{ hotkey.label }}</strong>
      <span v-if="hotkey.active" class="ok">（已生效）</span><span v-else-if="hotkey.error" class="risk">（{{ hotkey.error }}）</span></p>
    <div class="action-row">
      <button :class="['secondary', 'capture', { on: capturing }]" :disabled="working" @click="capturing = true" @keydown="capturing && capture($event)" @blur="capturing = false">
        {{ capturing ? '请按下组合键…' : draft ? labelOf(draft) : '点击后按下组合键' }}
      </button>
      <button v-if="draft && !error" class="start" :disabled="working" @click="save(draft)">保存</button>
      <button class="secondary" :disabled="working || hotkey.label === labelOf(hotkey.default)" @click="save(hotkey.default)">恢复默认 {{ labelOf(hotkey.default) }}</button>
    </div>
    <p v-if="error" class="risk">{{ error }}</p>
  </section>
</template>

<style scoped>
.capture { min-width: 240px; }
.capture.on { border-color: var(--fy-e0567c, #e0567c); box-shadow: 0 0 0 2px var(--fy-fcdde7, #fcdde7); }
.ok { color: #2f946e; }
.risk { color: #c0392b; font-size: 12px; }
</style>
