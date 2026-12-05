import {expect,test} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test.beforeEach(async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
})

test('游戏与窗口页：检测运行环境显示每项结论和建议，并带上当前表单',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config={...native.config,game_path:'C:/Fixture/ZenlessZoneZero.exe',window_title:'绝区零'}
  await page.route('**/api/native/zzz',route=>route.fulfill({json:native}))
  const sent:any[]=[]
  await page.route('**/api/native/zzz/env-check',async route=>{
    if(route.request().method()==='GET')return route.fulfill({json:null})
    sent.push(route.request().postDataJSON())
    await route.fulfill({json:{game:'zzz',checked_at:'2026-10-29T15:00:00',status:'warn',
      summary:'可以运行，但有几项可能让识别偶尔停下，建议按提示调整',message:'仅截屏与识别',
      items:[{key:'window',label:'游戏窗口',status:'ok',value:'绝区零（进程 42）',advice:''},
             {key:'brightness',label:'画面亮度',status:'warn',value:'最亮的白色只有 216/255（正常接近 255）',advice:'截到的画面整体偏暗'},
             {key:'hdr',label:'Windows HDR',status:'ok',value:'未开启',advice:''}]}})
  })
  await page.goto('/')
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  const section=page.locator('section.env-check')
  await expect(section.getByText('运行环境检测')).toBeVisible()
  await section.getByRole('button',{name:'检测运行环境'}).click()
  await expect(section.locator('.env-summary.warn')).toContainText('可以运行')
  await expect(section.locator('li.warn')).toContainText('216/255')
  await expect(section.locator('li.warn .env-advice')).toHaveText('截到的画面整体偏暗')
  await expect(section.locator('li.ok')).toHaveCount(2)
  expect(sent[0].game_path).toBe('C:/Fixture/ZenlessZoneZero.exe')
})

test('检测失败时显示原因，不留下旧结论',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config={...native.config,game_path:'C:/Fixture/ZenlessZoneZero.exe'}
  await page.route('**/api/native/zzz',route=>route.fulfill({json:native}))
  await page.route('**/api/native/zzz/env-check',route=>route.request().method()==='GET'?route.fulfill({json:null}):
    route.fulfill({status:409,json:{detail:'有任务在排队或执行时不能检测运行环境'}}))
  await page.goto('/')
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  await page.getByRole('button',{name:'检测运行环境'}).click()
  await expect(page.locator('.env-error')).toContainText('有任务在排队或执行')
  await expect(page.locator('.env-result')).toHaveCount(0)
})
