<script setup lang="ts">
import { computed } from 'vue'

export type CoffeeCatalog = { imported_at:string; drinks:{value:string;label:string;group:string}[] }
const props=defineProps<{modelValue:string;catalog:CoffeeCatalog}>()
const emit=defineEmits<{'update:modelValue':[value:string]}>()
const groups=computed(()=>[...new Set(props.catalog.drinks.map(d=>d.group))])
const legacy=computed(()=>props.modelValue&&!props.catalog.drinks.some(d=>d.value===props.modelValue))
</script>

<template>
  <label>选择饮品
    <select :value="modelValue" @change="emit('update:modelValue',($event.target as HTMLSelectElement).value)">
      <option value="" disabled>点击选择饮品</option>
      <option v-if="legacy" :value="modelValue">{{modelValue}}（已保存，目录外）</option>
      <optgroup v-for="group in groups" :key="group" :label="group">
        <option v-for="drink in catalog.drinks.filter(d=>d.group===group)" :key="drink.value" :value="drink.value">{{drink.label}}</option>
      </optgroup>
    </select>
  </label>
  <p v-if="legacy" class="callout">原饮品不在当前目录中，已保留。</p>
  <p class="hint">目录 {{catalog.drinks.length}} 种（{{catalog.imported_at}} 快照）。游戏中没有所选饮品时不自动换购。</p>
</template>
