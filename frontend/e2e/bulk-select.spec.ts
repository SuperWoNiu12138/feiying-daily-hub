import {expect,test} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test.beforeEach(async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
})

test('日常列表的全选框：部分勾选时半选，点一下全选、再点全不选，然后单选一项保存',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config={...native.config,game_path:'C:/Fixture/ZenlessZoneZero.exe',window_title:'Fixture',tasks:['signin','coffee','email']}
  native.profile={id:'fixture-zzz',enabled:true,instance_id:'native:zzz'}
  const saved:string[][]=[]
  await page.route('**/api/native/zzz',async route=>{
    if(route.request().method()==='PUT'){
      saved.push(route.request().postDataJSON().tasks)
      await route.fulfill({json:native.profile})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'绝区零').click()
  const all=page.locator('.task-panel').getByLabel('全选',{exact:true})
  const boxes=page.locator('.task-list .task-row input[type=checkbox]')
  const total=native.tasks.length
  await expect(all).not.toBeChecked()
  expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(true)
  await all.click()
  await expect(all).toBeChecked()
  for(let i=0;i<total;i++)await expect(boxes.nth(i)).toBeChecked()
  await expect(page.locator('.task-panel .panel-title')).toContainText(`${total} 项启用`)
  await all.click()
  await expect(all).not.toBeChecked()
  expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(false)
  for(let i=0;i<total;i++)await expect(boxes.nth(i)).not.toBeChecked()
  await page.getByLabel('启用领取邮件').check()
  expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(true)
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  expect(saved.at(-1)).toEqual(['email'])
})

test('全部执行页的全选框：部分勾选时半选，点一下全选、再点全不选',async({page})=>{
  const profile=(game:string,id:string)=>({id,game,name:'我的日常',instance_id:'',timeout_seconds:3600,enabled:true,tasks:[]})
  const overview=await(await page.request.get('/api/overview')).json()
  overview.tool={available:true,path:'C:/Fixture/MaaEnd',version:'test',current_instance_id:'maa',
    instances:[{id:'maa',name:'日常',supported:true,controller:'Win32-Front',tasks:[{id:'t',name:'t',label:'日常奖励'}]}],message:'ok'}
  overview.queue_hold=null;overview.runs=[]
  overview.games=[
    {id:'endfield',name:'终末地',short:'终末地',adapter:'MaaEnd',available:true,profiles:[]},
    {id:'starrail',name:'星铁',short:'星铁',adapter:'native',available:true,profiles:[profile('starrail','sr-p')]},
    {id:'zzz',name:'绝区零',short:'绝区零',adapter:'native',available:true,profiles:[profile('zzz','zzz-p')]},
  ]
  await page.route('**/api/overview',route=>route.fulfill({json:overview}))
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'全部执行'})).toBeVisible()
  const all=page.locator('.form-section').getByLabel('全选',{exact:true})
  await page.getByLabel('执行星铁').uncheck()
  await expect(all).not.toBeChecked()
  expect(await all.evaluate((el:HTMLInputElement)=>el.indeterminate)).toBe(true)
  await all.click()
  await expect(all).toBeChecked()
  await expect(page.getByRole('button',{name:'全部执行（3 个游戏）'})).toBeEnabled()
  await all.click()
  await expect(page.getByRole('button',{name:'全部执行（0 个游戏）'})).toBeDisabled()
  await page.getByLabel('执行绝区零').check()
  await expect(page.getByRole('button',{name:'全部执行（1 个游戏）'})).toBeEnabled()
})
