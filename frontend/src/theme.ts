// The 绯英 theme switch (user request 2026-10-29; replaces minimal mode). Off ('plain'): neutral palette
// (plain-theme.css under html.plain), no 绯英 pictures, official wording and the name 游戏日常小助手.
import { computed, ref } from 'vue'

export type Theme = 'feiying' | 'plain'

export const plain = ref(false)
export const appName = computed(() => plain.value ? '游戏日常小助手' : '绯英小助手')
// The helper inside a sentence: "绯英会…" / "小助手会…".
export const me = computed(() => plain.value ? '小助手' : '绯英')

/** The 绯英 line, or the official one in the plain theme. Reactive when read during render. */
export const say = (feiying: string, official: string) => plain.value ? official : feiying

export function applyTheme(theme: Theme) {
  plain.value = theme === 'plain'
  document.documentElement.classList.toggle('plain', plain.value)
  document.title = appName.value
}
