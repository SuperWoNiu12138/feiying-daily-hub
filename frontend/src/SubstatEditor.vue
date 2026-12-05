<script setup lang="ts">
import OptionSelect from './OptionSelect.vue'
import type { Option, SubstatConditions } from './equipment'

const props = defineProps<{ modelValue: SubstatConditions; options: Option[]; prefix?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: SubstatConditions] }>()
function update(key: 'required' | 'any_of', values: string[]) {
  const result = {...props.modelValue, [key]: values}
  if(key === 'any_of')result.minimum_matches = values.length ? Math.min(result.minimum_matches || 1, values.length, 4) : 0
  emit('update:modelValue', result)
}
function updateMinimum(stat: string, value?: number) {
  const minimum_values={...props.modelValue.minimum_values}
  if(value===undefined)delete minimum_values[stat];else minimum_values[stat]=value
  emit('update:modelValue',{...props.modelValue,minimum_values})
}
</script>

<template>
  <OptionSelect :model-value="modelValue.required" :options="options" :label="`${prefix||''}必须同时具有的副词条`" :limit="20" @update:model-value="update('required',$event)" />
  <OptionSelect :model-value="modelValue.any_of" :options="options" :label="`${prefix||''}候选副词条`" :limit="20" @update:model-value="update('any_of',$event)" />
  <label>{{prefix||''}}候选词条至少命中几种<input :value="modelValue.minimum_matches" type="number" min="0" :max="Math.min(modelValue.any_of.length,4)" :disabled="!modelValue.any_of.length" @input="emit('update:modelValue',{...modelValue,minimum_matches:($event.target as HTMLInputElement).valueAsNumber})"></label>
  <div v-if="Object.keys(modelValue.minimum_values).length">
    <p class="hint">此{{prefix||'规则'}}还保留了数值门槛：{{Object.entries(modelValue.minimum_values).map(([k,v])=>`${k} ≥ ${v}`).join('，')}}。</p>
    <div v-for="(value,stat) in modelValue.minimum_values" :key="stat" class="section-line">
      <label>{{prefix||''}}{{stat}}副词条至少<input :value="value" type="number" min="0" step="any" @input="updateMinimum(stat,($event.target as HTMLInputElement).valueAsNumber)"></label>
      <button type="button" class="quiet" :aria-label="`移除${prefix||''}${stat}数值门槛`" @click="updateMinimum(stat)">移除门槛</button>
    </div>
  </div>
</template>
