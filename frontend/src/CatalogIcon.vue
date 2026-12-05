<script setup lang="ts">
import { ref, watch } from 'vue'
import type { Icon } from './equipment'
const props=defineProps<{icon?:Icon}>()
const state=ref<'loading'|'loaded'|'error'>('loading')
watch(()=>props.icon?.url,()=>{state.value='loading'})
</script>

<template>
  <span class="catalog-icon" :class="{'icon-unavailable':!icon || state==='error'}" :title="!icon?'暂无可靠图标':state==='error'?`${icon.label}：图标加载失败，名称仍有效`:icon.label">
    <img v-if="icon && state!=='error'" :key="icon.url" :src="icon.url" :alt="icon.label" width="36" height="36" loading="lazy" decoding="async" referrerpolicy="no-referrer" @load="state='loaded'" @error="state='error'">
    <span v-if="!icon || state==='error'" class="icon-message" role="img" :aria-label="icon?`${icon.label}图标加载失败`:'暂无可靠图标'">{{icon?'加载失败':'暂无图标'}}</span>
  </span>
</template>

<style scoped>
.catalog-icon{display:inline-flex;align-items:center;justify-content:center;vertical-align:middle;width:36px;height:36px;flex:0 0 36px;border-radius:5px;background:var(--fy-fbedf2, #fbedf2);overflow:hidden}
img{width:100%;height:100%;object-fit:contain}
.icon-message{font-size:9px;text-align:center;line-height:1.25;color:#7e6b53}
.icon-unavailable{border:1px dashed var(--fy-e4cdd6, #e4cdd6)}
</style>
