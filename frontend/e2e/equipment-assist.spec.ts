import {test,expect} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})
for(const game of ['starrail','zzz'])test(`${game}装备辅助独立开关、状态、暂停及未保存保护`,async({page})=>{
  let status={enabled:false,state:'off',message:'已关闭'}
  let requests:boolean[]=[]
  await page.route(`**/api/native/${game}/equipment-assist`,async route=>{
    if(route.request().method()==='PUT'){
      const enabled=route.request().postDataJSON().enabled
      requests.push(enabled)
      status={enabled,state:enabled?'observing':'off',message:enabled?'观察中，等待稳定结算':'已关闭'}
    }
    await route.fulfill({json:status})
  })
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  await page.goto('/')
  await nav(page,game==='zzz'?'绝区零':'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  const section=page.getByRole('region',{name:'装备实时辅助',exact:true})
  await expect(section.getByRole('button',{name:'开启装备辅助',exact:true})).toBeEnabled()
  await section.getByRole('button',{name:'开启装备辅助',exact:true}).click()
  await expect(section.locator('.assist-status')).toContainText('等待稳定结算')
  await section.getByRole('button',{name:'暂停装备辅助',exact:true}).click()
  await expect(section.locator('.assist-status')).toHaveText('已关闭')
  expect(requests).toEqual([true,false])
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  await expect(section.getByRole('button',{name:'开启装备辅助',exact:true})).toBeDisabled()
  await expect(section.getByText('需先保存规则，执行器空闲时可开启。',{exact:true})).toBeVisible()
  await page.screenshot({path:`../.tmp/equipment-assist-${game}.png`,fullPage:true})
})
