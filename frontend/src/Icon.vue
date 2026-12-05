<script setup lang="ts">
defineProps<{ name: string; size?: number }>()
const paths: Record<string, string> = {
  grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  play: 'm8 5 11 7-11 7z', clock: 'M12 8v5l3 2 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  check: 'm5 12 4 4L19 6', settings: 'M4 7h16 M4 17h16 M8 4v6 M16 14v6',
  bolt: 'm13 2-9 12h7l-1 8 10-13h-7z', arrow: 'M5 12h14 m-5-5 5 5-5 5',
  plus: 'M12 5v14 M5 12h14', close: 'm6 6 12 12 M18 6 6 18',
  terminal: 'm4 6 5 6-5 6 M12 18h8', monitor: 'M3 4h18v13H3z M8 21h8 M12 17v4',
  stop: 'M6 6h12v12H6z', refresh: 'M20 7v5h-5 M4 17v-5h5 M5 7a8 8 0 0 1 13-2l2 3 M19 17a8 8 0 0 1-13 2l-2-3',
  info: 'M12 11v6 M12 7v.1 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  link: 'm10 13 4-4 M8 15l-2 2a4 4 0 0 1-5-5l4-4a4 4 0 0 1 6 0 M16 9l2-2a4 4 0 0 1 5 5l-4 4a4 4 0 0 1-6 0',
  file: 'M14 2H5v20h14V7z M14 2v5h5 M8 12h8 M8 16h6',
}
</script>
<template><svg :width="size || 18" :height="size || 18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="paths[name] || paths.grid" /></svg></template>
