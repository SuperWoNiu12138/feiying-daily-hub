import {expect,test} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test('绝区零副本搜索使用本游戏示例并明示目录范围',async({page})=>{
  await page.goto('/')
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:/^清体力/}).click()
  const search=page.getByRole('searchbox',{name:'搜索副本',exact:true})
  await expect(search).toHaveAttribute('placeholder','输入副本、材料或驱动盘名，如：升温、啄木鸟、区域巡防')
  await search.fill('密伶')
  await expect(page.getByText('找到 0 个副本 · 搜索全部类型',{exact:true})).toBeVisible()
  await expect(page.getByText('没有找到。',{exact:true})).toBeVisible()
})
