<script setup lang="ts">
import {onMounted,onUnmounted,ref} from 'vue'
import {api} from './types'
import {moodImages} from './moods'
import {say} from './theme'
const props=defineProps<{game:string;disabled:boolean}>()
type Status={enabled:boolean;state:string;message:string;last_batch?:string;counts?:Record<string,number>}
const status=ref<Status>({enabled:false,state:'off',message:'已关闭'})
const error=ref(''),busy=ref(false)
let timer:ReturnType<typeof setInterval>|undefined
let alive=true,loading=false
async function refresh(){
  if(loading||busy.value)return
  loading=true
  try{const result=await api<Status>(`/native/${props.game}/equipment-assist`);if(alive)status.value=result}
  catch(e){if(alive)error.value=(e as Error).message}
  finally{loading=false}
}
async function toggle(enabled:boolean){
  if(busy.value)return
  busy.value=true;error.value=''
  try{status.value=await api<Status>(`/native/${props.game}/equipment-assist`,{method:'PUT',body:JSON.stringify({enabled})})}
  catch(e){error.value=(e as Error).message}
  finally{busy.value=false}
}
onMounted(()=>{void refresh();timer=setInterval(()=>void refresh(),2000)})
onUnmounted(()=>{alive=false;if(timer)clearInterval(timer)})
</script>
<template>
  <section class="equipment-assist" :class="{on:status.enabled,paused:status.state==='paused'}" aria-label="装备实时辅助">
    <div class="assist-head"><img class="assist-face" :src="moodImages.inspect" alt=""><strong>装备实时辅助</strong><span class="assist-pill">{{status.enabled?'已开启':'已关闭'}}</span></div>
    <p class="hint">{{say('你去刷本，绯英在旁边盯着结算，按规则帮你锁定或标记弃置～','自己刷本时，在结算页按规则锁定或标记弃置。')}}</p>
    <p class="assist-status" aria-live="polite">{{status.message}}</p>
    <p v-if="status.state==='paused'" class="callout">已暂停，请确认游戏画面。</p>
    <p v-if="disabled&&!status.enabled" class="hint">需先保存规则，执行器空闲时可开启。</p>
    <p v-if="error" class="callout" role="alert">{{error}}</p>
    <button type="button" :class="status.enabled?'secondary':'assist-on'" :disabled="busy||(!status.enabled&&disabled)" @click="toggle(!status.enabled)">{{status.enabled?'暂停装备辅助':'开启装备辅助'}}</button>
  </section>
</template>
<style scoped>
.equipment-assist{margin:16px 12px 18px;padding:14px;border:1px solid var(--fy-f5cbd9, #f5cbd9);border-left:4px solid var(--fy-e0567c, #e0567c);border-radius:8px;background:var(--fy-fff3f7, #fff3f7)}
.equipment-assist.on{border-color:#9fd8bd;border-left-color:#2f946e;background:#eefaf4}
.equipment-assist.paused{border-color:#ead39b;border-left-color:#c79a3a;background:#fdf8ec}
.assist-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
.assist-head strong{font-size:13px;flex:1}
.assist-face{width:34px;height:34px;border-radius:50%;object-fit:cover;background:var(--fy-fde8ef, #fde8ef)}
.assist-pill{font-size:11px;padding:2px 8px;border-radius:10px;background:var(--fy-f6e4ea, #f6e4ea);color:var(--fy-9a6f83, #9a6f83)}
.on .assist-pill{background:#2f946e;color:white}
.hint,.assist-status{margin:8px 0;line-height:1.6}
.assist-status{font-size:12px;color:var(--fy-6a4a58, #6a4a58)}
button{width:100%;margin-top:4px}
.assist-on{background:var(--fy-e0567c, #e0567c);color:white;border-color:var(--fy-e0567c, #e0567c)}
.assist-on:hover:not(:disabled){background:var(--fy-c73f66, #c73f66);color:white}
</style>
