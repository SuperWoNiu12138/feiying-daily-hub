<script setup lang="ts">
import OptionSelect from './OptionSelect.vue'
import SubstatEditor from './SubstatEditor.vue'
import CatalogIcon from './CatalogIcon.vue'
import { ref } from 'vue'
import type { EquipmentCatalog, Rule, SubstatConditions } from './equipment'
const props = defineProps<{ rules: Rule[]; catalog: EquipmentCatalog; game: string; discardUnconfiguredSets: boolean }>()
const emit = defineEmits<{ change: []; 'update:discardUnconfiguredSets': [value: boolean] }>()
const expanded=ref(new Set<Rule>())
const keys=new WeakMap<Rule,number>()
let sequence=0
function ruleKey(rule:Rule){if(!keys.has(rule))keys.set(rule,++sequence);return keys.get(rule)}
function toggle(rule:Rule,event:Event){
  const open=(event.target as HTMLDetailsElement).open
  if(expanded.value.has(rule)===open)return
  if(open)expanded.value.add(rule);else expanded.value.delete(rule)
}
const short=(values:string[])=>values.slice(0,2).join('、')+(values.length>2?` 等 ${values.length} 项`:'')
function summary(rule:Rule){
  const parts=[]
  if(rule.sets.length)parts.push('套装：'+short(rule.sets))
  if(rule.slots.length)parts.push('部位：'+short(rule.slots))
  if(rule.mains.length)parts.push('主词条：'+short(rule.mains))
  for(const [slot,values] of Object.entries(rule.mains_by_slot||{}))if(values.length)parts.push(slot+'：'+short(values))
  const independent=Object.keys(rule.substats_by_slot||{})
  if(independent.length)parts.push('独立副词条：'+independent.join('、'))
  if(rule.required.length)parts.push('必有：'+short(rule.required))
  if(rule.any_of.length)parts.push(`候选 ${rule.any_of.length} 种至少 ${rule.minimum_matches} 种`)
  if(Object.keys(rule.minimum_values).length)parts.push('含数值门槛')
  return parts.join('；')||'尚未设置条件'
}
function addRule() {
  props.rules.push({name:'保留规则 '+(props.rules.length+1),sets:[],slots:[],mains:[],required:[],any_of:[],minimum_matches:0,minimum_values:{}})
  expanded.value.add(props.rules[props.rules.length-1]!)
  emit('change')
}
function update(rule: Rule, key: 'sets'|'slots'|'mains'|'required'|'any_of', values: string[]) {
  rule[key] = values
  if (key === 'any_of') rule.minimum_matches = values.length ? Math.min(rule.minimum_matches || 1, values.length, 4) : 0
  emit('change')
}
function slots(rule: Rule) {
  const groups = new Set(props.catalog.sets.filter(s => rule.sets.includes(s.value)).map(s => s.group))
  return props.catalog.slots.filter(s => !groups.size || groups.has(s.group))
}
function mains(rule: Rule) {
  const candidates = slots(rule).filter(s => !rule.slots.length || rule.slots.includes(s.value))
  const allowed = new Set(candidates.flatMap(s => s.mains))
  return props.catalog.mains.filter(s => allowed.has(s.value))
}
function variableSlots(rule: Rule) {
  return slots(rule).filter(s => s.mains.length>1)
}
function wholeSetMains(rule: Rule) {
  if(!rule.mains.length)return {}
  if(rule.slots.length!==1)return null
  const slot=variableSlots(rule).find(s=>s.value===rule.slots[0])
  if(!slot || rule.mains.some(v=>!slot.mains.includes(v)))return null
  const previous=rule.mains_by_slot?.[slot.value]||[]
  const values=previous.length?previous.filter(v=>rule.mains.includes(v)):[...rule.mains]
  return values.length?{[slot.value]:values}:null
}
function useWholeSet(rule: Rule) {
  const migrated=wholeSetMains(rule)
  if(!migrated)return
  if(rule.mains.length)rule.mains_by_slot={...rule.mains_by_slot,...migrated}
  rule.mains=[];rule.slots=[]
  emit('change')
}
function slotOptions(slot: { mains: string[] }) {
  return props.catalog.mains.filter(s => slot.mains.includes(s.value))
}
function updateSlot(rule: Rule, slot: string, values: string[]) {
  const selected={...rule.mains_by_slot}
  if(values.length)selected[slot]=values;else delete selected[slot]
  if(Object.keys(selected).length)rule.mains_by_slot=selected;else delete rule.mains_by_slot
  emit('change')
}
function sharedSubstats(rule: Rule): SubstatConditions {
  return {required:[...rule.required],any_of:[...rule.any_of],minimum_matches:rule.minimum_matches,minimum_values:{...rule.minimum_values}}
}
function updateShared(rule: Rule, value: SubstatConditions) {
  Object.assign(rule,sharedSubstats({...rule,...value}))
  emit('change')
}
function useIndependent(rule: Rule, slot: string, checked: boolean) {
  const selected={...rule.substats_by_slot}
  if(checked)selected[slot]=sharedSubstats(rule);else delete selected[slot]
  if(Object.keys(selected).length)rule.substats_by_slot=selected;else delete rule.substats_by_slot
  emit('change')
}
function updateSubstats(rule: Rule, slot: string, value: SubstatConditions) {
  rule.substats_by_slot={...rule.substats_by_slot,[slot]:value}
  emit('change')
}
function substatSummary(value: SubstatConditions) {
  const parts=[]
  if(value.required.length)parts.push('必有 '+value.required.join('、'))
  if(value.any_of.length)parts.push(value.any_of.join('、')+' 中至少 '+value.minimum_matches+' 种')
  if(Object.keys(value.minimum_values).length)parts.push('含数值门槛')
  return parts.join('；')||'副词条不限'
}
function conflicts(rule: Rule, slot: {value: string; mains: string[]}) {
  if(rule.slots.length&&!rule.slots.includes(slot.value))return []
  const conditions=rule.substats_by_slot?.[slot.value]||rule
  const selected=rule.mains_by_slot?.[slot.value]||[]
  const possible=slot.mains.filter(main=>(!selected.length||selected.includes(main))&&(!rule.mains.length||rule.mains.includes(main)))
  const mandatory=new Set([...conditions.required,...Object.keys(conditions.minimum_values)])
  return possible.flatMap(main=>{
    const candidates=new Set(conditions.any_of.filter(stat=>stat!==main))
    const needed=mandatory.size+Math.max(0,conditions.minimum_matches-[...mandatory].filter(stat=>candidates.has(stat)).length)
    if(mandatory.has(main))return [`${main}主词条与必有副词条或数值门槛同名`]
    if(candidates.size<conditions.minimum_matches)return [`${main}主词条下，其余候选副词条不足 ${conditions.minimum_matches} 种`]
    if(needed>4)return [`${main}主词条下，必须满足的副词条超过四种`]
    return []
  })
}
function incompatible(rule: Rule) {
  return rule.slots.some(v => !slots(rule).some(o=>o.value===v)) || rule.mains.some(v => !mains(rule).some(o=>o.value===v)) ||
    Object.entries(rule.mains_by_slot||{}).some(([slot,values])=>values.some(v=>!props.catalog.slots.find(s=>s.value===slot)?.mains.includes(v)))
}
</script>

<template>
  <div class="rules" @input="emit('change')">
    <div class="section-line"><h2>装备保留规则</h2><button class="secondary" type="button" :disabled="rules.length>=100" @click="addRule">添加规则</button></div>
    <p class="muted">满足任意规则则锁定；已配置套装都不满足则标记弃置。</p>
    <label class="check"><input type="checkbox" :checked="discardUnconfiguredSets" @change="emit('update:discardUnconfiguredSets',($event.target as HTMLInputElement).checked);emit('change')">未配置保留规则的套装，自动标记弃置</label>
    <div v-if="rules.length" class="rule-fold-tools"><span class="hint">{{rules.length}} 条规则 · 收起仍然生效</span><button type="button" class="quiet" @click="expanded=new Set(rules)">全部展开</button><button type="button" class="quiet" @click="expanded=new Set()">全部收起</button></div>
    <details v-for="(rule,index) in rules" :key="ruleKey(rule)" class="rule-card foldable-rule" :open="expanded.has(rule)" @toggle="toggle(rule,$event)">
      <summary role="button" :aria-label="`展开或收起规则：${rule.name||'未命名规则'}`" :aria-expanded="expanded.has(rule)"><CatalogIcon v-for="set in catalog.sets.filter(s=>rule.sets.includes(s.value)).slice(0,2)" :key="set.value" :icon="set.icon" /><strong>{{rule.name||`未命名规则 ${index+1}`}}</strong><span :title="summary(rule)">{{summary(rule)}}</span><small v-if="incompatible(rule)">有条件需要核对</small></summary>
      <div class="rule-body">
      <div class="section-line"><input v-model="rule.name" :aria-label="`规则 ${index+1} 名称`" maxlength="80" placeholder="规则名称"><button class="danger-text" @click="rules.splice(index,1);emit('change')">删除</button></div>
      <OptionSelect :model-value="rule.sets" :options="catalog.sets" label="套装（留空不限）" @update:model-value="update(rule,'sets',$event)" />
      <template v-if="game==='zzz'">
        <h3>统一副词条（默认条件）</h3>
        <p class="hint">未启用独立副词条的盘位使用此条件；独立设置会完全替代它。</p>
        <SubstatEditor :model-value="rule" :options="catalog.substats" @update:model-value="updateShared(rule,$event)" />
        <h3>各盘位条件</h3>
        <p class="hint">主词条多选时符合任意一个即可，留空不限。</p>
        <div v-if="rule.slots.length" class="callout">
          <p>这条规则只匹配：{{rule.slots.map(v=>catalog.slots.find(s=>s.value===v)?.label||v).join('、')}}。</p>
          <button type="button" class="secondary" :disabled="wholeSetMains(rule)===null" @click="useWholeSet(rule)">改为整套适用，保留已有条件</button>
          <p v-if="wholeSetMains(rule)===null" class="hint">旧通用主词条无法归属到单个盘位，请先核对。</p>
        </div>
        <section v-for="slot in slots(rule)" :key="slot.value" class="rule-card" :aria-label="`${slot.label}条件`">
          <h3>{{slot.label}} <small v-if="rule.slots.length&&!rule.slots.includes(slot.value)">（不在适用范围内，暂不参与匹配）</small></h3>
          <p v-if="slot.mains.length===1" class="hint">固定主词条：{{slot.mains[0]}}</p>
          <OptionSelect v-else :model-value="rule.mains_by_slot?.[slot.value]||[]" :options="slotOptions(slot)" :label="`${slot.label}主词条（留空不限）`" @update:model-value="updateSlot(rule,slot.value,$event)" />
          <label class="check"><input type="checkbox" :checked="!!rule.substats_by_slot?.[slot.value]" @change="useIndependent(rule,slot.value,($event.target as HTMLInputElement).checked)">{{slot.label}}使用独立副词条</label>
          <template v-if="rule.substats_by_slot?.[slot.value]">
            <p class="hint">留空表示副词条不限；取消独立设置会删除此条件并恢复统一条件。</p>
            <SubstatEditor :model-value="rule.substats_by_slot[slot.value]!" :options="catalog.substats" :prefix="slot.label" @update:model-value="updateSubstats(rule,slot.value,$event)" />
          </template>
          <p v-else class="hint">使用统一副词条：{{substatSummary(rule)}}</p>
        </section>
        <div v-if="rule.mains.length" class="callout">
          <p>此旧规则的通用主词条条件继续生效，与各盘位条件同时检查。</p>
          <OptionSelect :model-value="rule.mains" :options="mains(rule)" label="主词条" @update:model-value="update(rule,'mains',$event)" />
        </div>
        <h3>规则适用范围</h3>
        <p class="hint">留空则整套生效。</p>
        <OptionSelect :model-value="rule.slots" :options="slots(rule)" label="规则适用盘位（留空整套）" :limit="12" @update:model-value="update(rule,'slots',$event)" />
      </template>
      <template v-if="game==='starrail'">
        <h3>统一副词条（默认条件）</h3>
        <p class="hint">未启用独立副词条的部位使用此条件；独立设置会完全替代它。</p>
        <SubstatEditor :model-value="rule" :options="catalog.substats" @update:model-value="updateShared(rule,$event)" />
        <h3>各部位条件</h3>
        <p class="hint">主词条多选时符合任意一个即可，留空不限；不计入副词条命中。固定数值与百分比是不同词条。</p>
        <div v-if="rule.slots.length" class="callout">
          <p>这条旧规则只匹配：{{rule.slots.join('、')}}。</p>
          <button type="button" class="secondary" :disabled="wholeSetMains(rule)===null" @click="useWholeSet(rule)">改为整套适用，保留已有条件</button>
          <p v-if="wholeSetMains(rule)===null" class="hint">旧通用主词条无法归属到单个部位，请先核对。</p>
        </div>
        <section v-for="slot in slots(rule)" :key="slot.value" class="rule-card" :aria-label="`${slot.label}条件`">
          <h3>{{slot.label}} <small v-if="rule.slots.length&&!rule.slots.includes(slot.value)">（不在适用范围内，暂不参与匹配）</small></h3>
          <p v-if="slot.mains.length===1" class="hint">固定主词条：{{slot.mains[0]}}</p>
          <OptionSelect v-else :model-value="rule.mains_by_slot?.[slot.value]||[]" :options="slotOptions(slot)" :label="`${slot.label}主词条（留空不限）`" @update:model-value="updateSlot(rule,slot.value,$event)" />
          <label class="check"><input type="checkbox" :checked="!!rule.substats_by_slot?.[slot.value]" @change="useIndependent(rule,slot.value,($event.target as HTMLInputElement).checked)">{{slot.label}}使用独立副词条</label>
          <template v-if="rule.substats_by_slot?.[slot.value]">
            <p class="hint">留空表示副词条不限；取消独立设置会删除此条件并恢复统一条件。</p>
            <SubstatEditor :model-value="rule.substats_by_slot[slot.value]!" :options="catalog.substats" :prefix="slot.label" @update:model-value="updateSubstats(rule,slot.value,$event)" />
          </template>
          <p v-else class="hint">使用统一副词条：{{substatSummary(rule)}}</p>
          <p v-for="warning in conflicts(rule,slot)" :key="warning" class="callout" role="note">条件冲突：{{warning}}。冲突的部分不会弃置，保留待核对。</p>
        </section>
        <div v-if="rule.mains.length" class="callout">
          <p>此旧规则的通用主词条条件继续生效。</p>
          <OptionSelect :model-value="rule.mains" :options="mains(rule)" label="主词条" @update:model-value="update(rule,'mains',$event)" />
        </div>
        <h3>规则适用范围</h3>
        <p class="hint">留空则整套生效。</p>
        <OptionSelect :model-value="rule.slots" :options="slots(rule)" label="规则适用部位（留空整套）" :limit="12" @update:model-value="update(rule,'slots',$event)" />
      </template>
      <p v-if="incompatible(rule)" class="callout">部分部位或主词条不在当前范围内，已保留原值，请核对。</p>
      </div>
    </details>
    <p v-if="!rules.length" :class="discardUnconfiguredSets?'callout':'empty'">{{discardUnconfiguredSets?'没有保留规则：已识别且未锁定、未装备的套装都会标记弃置。':'没有保留规则，不会弃置。'}}</p>
    <details class="catalog-sources"><summary>目录来源与版本</summary><p class="catalog-info">已导入 {{catalog.sets.length}} 套{{game==='starrail'?'遗器／位面饰品':'驱动盘'}} · {{catalog.imported_at}} 数据快照 · 可离线使用</p><p v-if="catalog.icon_notice" class="hint">{{catalog.icon_notice}}</p><p v-for="source in catalog.sources" :key="source.repository" class="hint">{{source.repository}} · {{source.revision.slice(0,12)}}</p></details>
  </div>
</template>
