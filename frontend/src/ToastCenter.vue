<script setup lang="ts">
import {levelMood,moodImages} from './moods'
export type Toast = {id:number;message:string;title:string;level:string;runId?:string}
defineProps<{items:Toast[]}>()
const emit=defineEmits<{dismiss:[id:number];open:[runId:string]}>()
</script>

<template>
  <div class="toast-center" aria-label="消息通知">
    <div v-for="item in items" :key="item.id" :class="['toast',item.level]" :role="['error','warning'].includes(item.level)?'alert':'status'">
      <div class="toast-heading"><img class="toast-face" :src="moodImages[levelMood(item.level)]" alt=""><strong>{{item.title}}</strong><button type="button" :aria-label="`关闭通知：${item.title}`" @click="emit('dismiss',item.id)">×</button></div>
      <p>{{item.message}}</p><button v-if="item.runId" type="button" class="toast-details" @click="emit('open',item.runId)">查看任务记录</button>
    </div>
  </div>
</template>

<style>
.toast-center{position:fixed;right:22px;top:90px;width:min(390px,calc(100vw - 28px));max-height:75vh;overflow-y:auto;z-index:1000;pointer-events:none;display:flex;flex-direction:column;gap:12px;padding:4px}.toast{pointer-events:auto;background:#fff;border:1px solid var(--fy-f3cfdc, #f3cfdc);border-left:5px solid var(--fy-e7799a, #e7799a);border-radius:8px;box-shadow:0 5px 22px var(--fy-a0405c22, #a0405c22);padding:12px 15px;animation:toast-in .2s ease-out}.toast.success{border-left-color:#439c7d;background:#f3fcf7}.toast.error{border-left-color:#c5675c;background:#fff7f5}.toast.warning{border-left-color:#c49742;background:#fffbf1}.toast-heading{display:flex;align-items:center;gap:12px;justify-content:space-between}.toast-heading strong{font-size:13px;flex:1}.toast-face{width:34px;height:34px;border-radius:50%;object-fit:cover;background:var(--fy-fde8ef, #fde8ef);flex-shrink:0}.toast-heading button{border:0;background:transparent;padding:0 3px;font-size:20px;line-height:1;color:var(--fy-a8899a, #a8899a)}.toast p{font-size:12px;line-height:1.75;margin:7px 0 0;overflow-wrap:anywhere;white-space:pre-wrap}.toast-details{font-size:11px;padding:5px 8px;margin-top:10px}.toast-center:empty{display:none}@keyframes toast-in{from{transform:translateX(12px);opacity:0}to{transform:translateX(0);opacity:1}}@media(max-width:660px){.toast-center{top:12px;right:10px;max-height:55vh}}
</style>
