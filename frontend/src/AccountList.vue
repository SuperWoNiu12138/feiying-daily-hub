<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import {api} from './types'
import {useDragOrder} from './dragOrder'
const props=defineProps<{game:string;locked:boolean}>()
const emit=defineEmits<{(e:'notice',message:string):void;(e:'changed'):void}>()
type Account={id:string;name:string;uid_tail:string;enabled:boolean;status:string;created_at?:string;last_success?:string}
const rows=ref<Account[]>([])
const busy=ref(false)
const error=ref('')
const newName=ref('')
async function load(){
  try{rows.value=(await api<{accounts:Account[]}>(`/native/${props.game}/accounts`)).accounts;error.value=''}
  catch(e){error.value=(e as Error).message}
}
async function run(action:()=>Promise<void>){
  if(busy.value)return
  busy.value=true;error.value=''
  try{await action();emit('changed')}catch(e){error.value=(e as Error).message;await load()}finally{busy.value=false}
}
// Every change (order, name, on/off) is saved right away; there is no separate save button.
const persist=()=>run(async()=>{
  const body=rows.value.map(r=>({id:r.id,name:r.name.trim()||r.name,enabled:r.enabled}))
  rows.value=(await api<{accounts:Account[]}>(`/native/${props.game}/accounts`,{method:'PUT',body:JSON.stringify(body)})).accounts
})
function rename(row:Account,value:string){
  const name=value.trim()
  if(!name||name===row.name)return
  row.name=name;void persist()
}
const saveCurrent=()=>run(async()=>{
  const result=await api<{account:Account;accounts:Account[]}>(`/native/${props.game}/accounts/current`,{method:'POST',body:JSON.stringify({name:newName.value})})
  rows.value=result.accounts;newName.value=''
  emit('notice',`已保存「${result.account.name}」（UID 尾号 ${result.account.uid_tail}）`)
})
const remove=(row:Account)=>{
  if(!window.confirm(`删除「${row.name}」？`))return
  void run(async()=>{rows.value=(await api<{accounts:Account[]}>(`/native/${props.game}/accounts/${row.id}`,{method:'DELETE'})).accounts})
}
const loginPage=()=>{
  if(!window.confirm('将关闭游戏并清空当前登录，未保存的账号请先保存。继续吗？'))return
  void run(async()=>{emit('notice',(await api<{message:string}>(`/native/${props.game}/accounts/login-page`,{method:'POST'})).message)})
}
function move(from:number,to:number){
  if(from===to||to<0||to>=rows.value.length)return
  const list=[...rows.value];const [item]=list.splice(from,1);list.splice(to,0,item);rows.value=list
  void persist()
}
const {dragging,over,grabbed,end,drop}=useDragOrder(move)
const enabledCount=computed(()=>rows.value.filter(r=>r.enabled).length)
const date=(value?:string)=>value?value.slice(5,16).replace('T',' '):'—'
watch(()=>props.game,()=>void load())
onMounted(()=>void load())
</script>
<template>
  <section class="accounts" @input.stop @change.stop>
    <ol class="steps">
      <li>在游戏里登录账号，停在显示 UID 的画面。</li>
      <li>点「保存当前账号」，登录信息用 Windows 加密存在本机。</li>
      <li>执行日常时自动切换到每个启用的账号。</li>
    </ol>
    <div class="add-row">
      <input v-model="newName" maxlength="30" placeholder="备注名（可不填）" aria-label="备注名" :disabled="locked">
      <button :disabled="locked||busy" @click="saveCurrent">保存当前账号</button>
      <button class="secondary" :disabled="locked||busy" title="关闭游戏并打开登录页" @click="loginPage">切换到登录页</button>
    </div>
    <p class="hint">换号请用「切换到登录页」，在游戏内退出登录可能使已保存的登录失效。</p>
    <p class="hint">切换账号时会关闭并重新打开游戏，执行完后关闭游戏。</p>
    <p class="hint">在左侧「正在设置」选择账号，可单独设置任务勾选、清体力、装备规则和饮品。</p>

    <h2>已保存 <span class="muted">{{rows.length?`（启用 ${enabledCount} 个，拖动排序）`:''}}</span></h2>
    <ol v-if="rows.length" class="account-list">
      <li v-for="(row,index) in rows" :key="row.id"
          :class="{off:!row.enabled,dragging:dragging===index,over:over===index&&dragging!==index}"
          :draggable="!locked&&grabbed===index" @dragstart="dragging=index" @dragend="end"
          @dragover.prevent="over=index" @drop.prevent="drop(index)">
        <span class="handle" :class="{disabled:locked}" role="button" @mousedown="grabbed=index" @mouseup="grabbed=null" tabindex="0" aria-label="拖动排序（也可用上下方向键）"
              @keydown.up.prevent="!locked&&move(index,index-1)" @keydown.down.prevent="!locked&&move(index,index+1)">⋮⋮</span>
        <input type="checkbox" :checked="row.enabled" :disabled="locked" :aria-label="`启用${row.name}`"
               @change="row.enabled=($event.target as HTMLInputElement).checked;persist()">
        <input class="account-name" :value="row.name" maxlength="30" :disabled="locked" aria-label="备注名"
               @change="rename(row,($event.target as HTMLInputElement).value)">
        <span class="muted">UID …{{row.uid_tail}}</span>
        <span v-if="row.status==='needs_login'" class="badge warn" title="在游戏里重新登录这个号，再点「保存当前账号」">登录失效，请重新保存</span>
        <span class="muted last">上次成功 {{date(row.last_success)}}</span>
        <button class="secondary danger" :disabled="locked||busy" @click="remove(row)">删除</button>
      </li>
    </ol>
    <p v-else class="muted">未保存账号时，使用游戏当前登录的号。</p>
    <p v-if="locked" class="hint">执行器未连接或有任务时不能修改。</p>
    <p v-if="error" class="callout" role="alert">{{error}}</p>
  </section>
</template>
<style scoped>
.steps{margin:0 0 12px;padding-left:20px;line-height:1.8}
.add-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.add-row input{flex:1;min-width:10em}
.account-list{list-style:none;margin:8px 0 12px;padding:0;display:grid;gap:6px}
.account-list li{display:flex;flex-wrap:wrap;align-items:center;gap:10px;border:1px solid var(--fy-ecd5de, #ecd5de);border-radius:8px;
  padding:8px 10px;background:var(--fy-fffafc, #fffafc)}
.account-list li.off{opacity:.6}
.account-list li.dragging{opacity:.4}
.account-list li.over{border-color:var(--fy-e0567c, #e0567c);box-shadow:0 -2px 0 var(--fy-e0567c, #e0567c)}
.handle{cursor:grab;color:var(--fy-b48a9b, #b48a9b);letter-spacing:-2px;user-select:none;padding:0 2px}
.handle.disabled{cursor:default;opacity:.4}
.account-name{width:9em}
.last{margin-left:auto}
.badge.warn{font-size:11px;padding:2px 8px;border-radius:10px;background:#fdf0d5;color:#9a6a12}
.danger{color:#c0392b}
</style>
