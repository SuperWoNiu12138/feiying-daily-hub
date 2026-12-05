<script setup lang="ts">
import { computed, ref } from 'vue'
import CatalogIcon from './CatalogIcon.vue'
import type { Icon } from './equipment'
export type Stage = {value:string;name:string;category:string;region:string;drops:string;power?:number;icons?:Icon[];navigation_supported?:boolean;navigation_verified?:boolean}
export type StageCatalog = {stages:Stage[];imported_at:string;notice?:string;icon_notice?:string}
const props=defineProps<{modelValue:string;catalog:StageCatalog;canRead:boolean;reading:boolean;game?:string}>()
const emit=defineEmits<{'update:modelValue':[value:string];read:[]}>()
const query=ref(''),category=ref('')
const screenStage=ref<Stage|null>(null)
const categories=computed(()=>[...new Set(props.catalog.stages.map(s=>s.category))])
const chosen=computed(()=>props.catalog.stages.find(s=>s.value===props.modelValue) || (screenStage.value?.value===props.modelValue?screenStage.value:null))
const terms=computed(()=>query.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean))
const filtered=computed(()=>props.catalog.stages.filter(s=>{
  const text=`${s.name} ${s.drops} ${s.region} ${s.category} ${(s.icons||[]).map(i=>i.label).join(' ')}`.toLocaleLowerCase()
  return terms.value.length ? terms.value.every(t=>text.includes(t)) : !category.value||s.category===category.value
}))
const label=(s:Stage)=>`${s.name} · ${s.drops}${s.region?' · '+s.region:''}`
function accept(stage:Stage){screenStage.value=stage;category.value='';query.value='';emit('update:modelValue',stage.value)}
function choose(stage:Stage){emit('update:modelValue',stage.value)}
defineExpose({accept})
</script>

<template>
  <div class="stage-picker">
    <div class="section-line"><h2>刷本目标</h2><button type="button" class="secondary" :disabled="!canRead||reading" @click="emit('read')">{{reading?'读取中…':'读取当前关卡'}}</button></div>
    <label class="stage-search">搜索副本<input v-model="query" type="search" :placeholder="game==='zzz'?'输入副本、材料或驱动盘名，如：升温、啄木鸟、区域巡防':'输入副本名、套装或区域，如：密伶、伶人、生研院'" @input.stop @keydown.enter.prevent="filtered.length===1&&choose(filtered[0]!)" @keydown.esc="query=''"></label>
    <div v-if="terms.length" class="stage-search-results" aria-label="副本搜索结果">
      <div class="section-line"><span class="hint" role="status">找到 {{filtered.length}} 个副本 · 搜索全部类型</span><button class="quiet" type="button" @click="query=''">清空搜索</button></div>
      <p v-if="!filtered.length" class="hint">{{canRead?'没有找到，可在挑战详情页读取当前关卡。':'没有找到。'}}</p>
    </div>
    <label>副本类型<select v-model="category" @input.stop><option value="">全部类型</option><option v-for="c in categories" :key="c" :value="c">{{c}}</option></select></label>
    <label>选择副本<select :value="modelValue" @change="emit('update:modelValue',($event.target as HTMLSelectElement).value)"><option value="" disabled>请选择要刷的副本</option><option v-if="modelValue&&!filtered.some(s=>s.value===modelValue)" :value="modelValue">{{chosen?label(chosen):'已有目标：'+modelValue}}（已保留）</option><optgroup v-for="c in categories" :key="c" :label="c"><option v-for="s in filtered.filter(s=>s.category===c)" :key="s.value" :value="s.value">{{label(s)}}</option></optgroup></select></label>
    <div v-if="filtered.length" class="stage-result-list stage-browse-list" aria-label="副本图文列表"><button v-for="s in filtered" :key="s.value" type="button" :class="{chosen:modelValue===s.value}" :aria-label="`选择${s.name}（${s.region||s.category}）`" @click="choose(s)"><span class="stage-icons"><CatalogIcon v-for="image in s.icons" :key="image.url" :icon="image" /><CatalogIcon v-if="!s.icons?.length" /></span><span class="stage-description"><strong>{{s.name}} <small>{{s.category}}{{s.region?' · '+s.region:''}}</small></strong><span>{{s.drops}}</span><small v-if="s.navigation_supported===false">此类流程未接入</small></span></button></div>
    <p v-if="chosen" class="stage-chosen"><span class="stage-icons"><CatalogIcon v-for="image in chosen.icons" :key="image.url" :icon="image" /><CatalogIcon v-if="!chosen.icons?.length" /></span><span>已选：{{chosen.category}} · {{chosen.name}}<br>{{chosen.drops}}{{chosen.region?' · '+chosen.region:''}}</span></p>
    <p v-if="!filtered.length && !terms.length" class="hint">{{canRead?'目录中没有匹配项，可在挑战详情页读取当前关卡。':'目录中没有匹配项。'}}</p>
  </div>
</template>

<style scoped>
.stage-result-list button{display:flex;align-items:center;gap:10px;width:100%;text-align:left}
.stage-icons{display:inline-flex;gap:4px;flex-shrink:0}
.stage-description{display:flex;flex-direction:column;gap:4px;min-width:0;overflow-wrap:anywhere}
.stage-description>span{font-size:11px;color:#738197}
.stage-description>small{color:#9b783b}
.stage-browse-list{max-height:250px;overflow-y:auto;border:1px solid var(--fy-f1dde4, #f1dde4);border-radius:6px}
.stage-chosen{display:flex;align-items:center;gap:10px}
@media(max-width:660px){.stage-icons{flex-direction:column}.stage-icons .catalog-icon{width:28px;height:28px;flex-basis:28px}}
</style>
