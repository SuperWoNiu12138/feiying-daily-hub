<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId } from 'vue'
import type { Option } from './equipment'
import CatalogIcon from './CatalogIcon.vue'

const props = defineProps<{ modelValue: string[]; options: Option[]; label: string; limit?: number }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()
const expanded = ref(false)
const query = ref('')
const id = useId()
const root = ref<HTMLElement>()
const filtered = computed(() => props.options.filter(o => (o.label + o.value + (o.group || '')).toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())))
const name = (value: string) => props.options.find(o => o.value === value)?.label || value
const known = (value: string) => props.options.some(o => o.value === value)
const icon = (value: string) => props.options.find(o => o.value === value)?.icon
function toggle(value: string) {
  if (props.modelValue.includes(value)) emit('update:modelValue', props.modelValue.filter(v => v !== value))
  else if (props.modelValue.length < (props.limit || 30)) emit('update:modelValue', [...props.modelValue, value])
}
function closeOutside(event: MouseEvent) {
  if (!root.value?.contains(event.target as Node)) expanded.value = false
}
onMounted(() => document.addEventListener('click',closeOutside))
onUnmounted(() => document.removeEventListener('click',closeOutside))
</script>

<template>
  <div ref="root" class="option-field" @keydown.esc.stop="expanded=false">
    <span :id="id+'-label'" class="field-label">{{label}}</span>
    <div v-if="modelValue.length" class="selection-chips">
      <button v-for="value in modelValue" :key="value" type="button" :class="{legacy:!known(value)}" :aria-label="`移除${name(value)}`" @click="toggle(value)"><CatalogIcon v-if="icon(value)" :icon="icon(value)" />{{name(value)}} <small v-if="!known(value)">旧值／不在当前范围</small> ×</button>
    </div>
    <button type="button" class="option-toggle" :aria-labelledby="id+'-label'" :aria-expanded="expanded" :aria-controls="id+'-options'" @click="expanded=!expanded;query=''">{{modelValue.length?`已选 ${modelValue.length} 项 · 点击继续选择`:'不限 · 点击选择'}}<span>{{expanded?'收起':'⌄'}}</span></button>
    <div v-if="expanded" :id="id+'-options'" class="option-picker">
      <input v-model="query" type="search" :aria-label="`搜索${label}`" placeholder="搜索名称" @input.stop @keydown.enter.prevent>
      <div class="option-tools"><span>可多选 · 留空不限</span><button type="button" class="quiet" :disabled="!modelValue.length" @click="emit('update:modelValue',[])">清空选择</button></div>
      <div class="option-list" role="group" :aria-labelledby="id+'-label'">
        <label v-for="option in filtered" :key="option.value" class="option-row"><input type="checkbox" :aria-label="option.label" :checked="modelValue.includes(option.value)" :disabled="!modelValue.includes(option.value)&&modelValue.length>=(limit||30)" @change="toggle(option.value)"><CatalogIcon v-if="option.icon" :icon="option.icon" /><span>{{option.label}}</span><small>{{option.group}}</small></label>
        <p v-if="!filtered.length" class="hint">没有匹配项。</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.selection-chips button{display:inline-flex;align-items:center;gap:5px}
.selection-chips .catalog-icon{width:24px;height:24px;flex-basis:24px}
</style>
