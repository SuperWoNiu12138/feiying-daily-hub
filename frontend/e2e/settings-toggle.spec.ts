import { expect, test } from '@playwright/test'

// Uses scripts/e2e-server.py (no worker); the health fixture keeps the production executor out of it.
test.beforeEach(async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
})

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test('设置是顶部的一个标签；选择任一游戏都会离开设置，当前游戏也一样',async({page})=>{
  await page.goto('/')
  await expect(page.getByRole('button',{name:'设置与记录'})).toHaveCount(0)
  await nav(page,'设置').click()
  await expect(page.getByText('设置与执行记录')).toBeVisible()
  await expect(nav(page,'设置')).toHaveClass(/chosen/)
  await expect(nav(page,'设置')).toHaveAttribute('aria-current','page')
  await expect(nav(page,'全部执行')).not.toHaveClass(/chosen/)  // no game looks selected while settings are open

  await nav(page,'全部执行').click()                           // the game already shown
  await expect(page.getByText('设置与执行记录')).toHaveCount(0)
  await expect(nav(page,'全部执行')).toHaveClass(/chosen/)
  await expect(nav(page,'设置')).not.toHaveClass(/chosen/)

  await nav(page,'设置').click()
  await nav(page,'崩铁').click()                               // another game
  await expect(page.getByText('设置与执行记录')).toHaveCount(0)
  await expect(nav(page,'崩铁')).toHaveClass(/chosen/)
})
