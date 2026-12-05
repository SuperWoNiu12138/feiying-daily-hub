import { expect, test } from '@playwright/test'

async function guideFixture(page: any) {
  await page.route('**/api/health', (route: any) => route.fulfill({ json: { status: 'ok', worker_running: true } }))
  await page.route('**/api/update/check', (route: any) => route.fulfill({ json: { latest: null, self_update: false } }))
  const state = { done: false, opened: [] as string[], saved: [] as string[][], prefs: { theme: 'feiying', games: ['endfield', 'starrail', 'zzz'] } }
  await page.route('**/api/onboarding', async (route: any) => {
    if (route.request().method() === 'POST') state.done = true
    await route.fulfill({ json: { done: state.done } })
  })
  // The real e2e server is shared by every spec: the games chosen here stay in this page.
  await page.route('**/api/preferences', async (route: any) => {
    if (route.request().method() === 'PUT') { state.prefs = { ...state.prefs, ...route.request().postDataJSON() }; state.saved.push(state.prefs.games) }
    await route.fulfill({ json: state.prefs })
  })
  await page.route('**/api/open-url', async (route: any) => {
    state.opened.push(route.request().postDataJSON().url)
    await route.fulfill({ json: { opened: state.opened.at(-1) } })
  })
  return state
}

test('首次打开显示使用引导：须知、MaaEnd 官网下载，完成后不再出现', async ({ page }) => {
  const state = await guideFixture(page)
  await page.goto('/')
  const guide = page.getByRole('dialog', { name: '首次使用引导' })
  await expect(guide).toContainText('你好，我是绯英')
  await guide.getByRole('button', { name: '下一步' }).click()
  await expect(guide).toContainText('未勾选的游戏不显示')
  await guide.getByRole('button', { name: '下一步' }).click()
  await expect(guide).toContainText('违反游戏用户协议')
  await expect(guide).toContainText('1920×1080')
  await guide.getByRole('button', { name: '下一步' }).click()
  await guide.getByRole('button', { name: '打开 MaaEnd 官网下载' }).click()
  await expect.poll(() => state.opened).toEqual(['https://maaend.com/'])
  await guide.getByRole('button', { name: '下一步' }).click()
  await guide.getByRole('button', { name: '下一步' }).click()
  await expect(guide).toContainText('免确认启动')
  await guide.getByRole('button', { name: '开始使用' }).click()
  await expect(guide).toBeHidden()
  expect(state.done).toBe(true)
  expect(state.saved).toEqual([['endfield', 'starrail', 'zzz']])
})

test('引导里只选崩铁：跳过 MaaEnd 那一步，顶部目录只剩崩铁', async ({ page }) => {
  const state = await guideFixture(page)
  await page.goto('/')
  const guide = page.getByRole('dialog', { name: '首次使用引导' })
  await guide.getByRole('button', { name: '下一步' }).click()
  const picks = guide.getByRole('group', { name: '要管理的游戏' })
  await picks.getByLabel('终末地').uncheck()
  await picks.getByLabel('绝区零').uncheck()
  await expect(picks.getByLabel('崩坏：星穹铁道')).toBeDisabled()  // at least one game stays
  await guide.getByRole('button', { name: '下一步' }).click()
  expect(state.saved).toEqual([['starrail']])
  await expect(guide.locator('.steps')).not.toContainText('MaaEnd')
  await guide.getByRole('button', { name: '下一步' }).click()
  await expect(guide.locator('h1')).toHaveText('星铁')
  await guide.getByRole('button', { name: '下一步' }).click()
  await guide.getByRole('button', { name: '开始使用' }).click()
  const nav = page.getByRole('navigation', { name: '主菜单' })
  await expect(nav.getByRole('button')).toHaveText(['全部执行', '崩铁', '设置'])
})
