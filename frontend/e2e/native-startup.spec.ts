import {expect,test} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test('游戏未打开时只选程序即可保存，不要求手填窗口标题',async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config={...native.config,game_path:'C:/Fixture/StarRail.exe',window_title:'',tasks:['email']}
  let saved=false
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      expect(route.request().postDataJSON().window_title).toBe('')
      expect(route.request().postDataJSON().game_path).toBe('C:/Fixture/StarRail.exe')
      saved=true
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  await page.route('**/api/native/starrail/windows',route=>route.fulfill({json:{windows:[],message:'游戏尚未打开，运行时自动启动'}}))
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  await expect(page.getByText('开始时按游戏程序自动识别',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  expect(saved).toBe(true)
})

test('单项执行和副本定位共用保存配置，不改变勾选或规则',async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config={...native.config,game_path:'C:/Fixture/StarRail.exe',tasks:['power','email']}
  native.profile={id:'fixture',enabled:true,instance_id:'native:starrail'}
  const submitted:Record<string,unknown>[]=[]
  await page.route('**/api/native/starrail',route=>route.fulfill({json:native}))
  await page.route('**/api/runs',async route=>{
    const body=route.request().postDataJSON()
    submitted.push(body)
    await route.fulfill({json:{run:{id:'preview',profile_name:'定位副本（不挑战）',game:'starrail',status:'queued',items:[],created_at:new Date().toISOString()}}})
  })
  await page.route('**/api/runs/preview/logs',route=>route.fulfill({json:[]}))
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'定位副本（不挑战）',exact:true}).click()
  await expect.poll(()=>submitted.length).toBe(1)
  expect(submitted[0]?.task_ids).toEqual(['power'])
  expect(submitted[0]?.navigation_only).toBe(true)
  expect(submitted[0]?.settlement_apply).toBeUndefined()
  await page.getByRole('button',{name:/^领取邮件/}).click()
  await page.getByRole('button',{name:'执行此项',exact:true}).click()
  await expect.poll(()=>submitted.length).toBe(2)
  expect(submitted[1]?.task_ids).toEqual(['email'])
  expect(submitted[1]?.navigation_only).toBeUndefined()
  expect(submitted.every(x=>x.profile_id==='fixture')).toBe(true)
})

test('绝区零清体力在咖啡后，独立许可与只导航提交不复用星铁能力',async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config={...native.config,game_path:'C:/Fixture/ZenlessZoneZero.exe',window_title:'Fixture',
    tasks:['coffee','power','email'],stage:'zzz:skill:heating-test',zzz_hold_attack_confirmed:true}
  native.profile={id:'fixture-zzz',enabled:true,instance_id:'native:zzz'}
  const submitted:Record<string,unknown>[]=[]
  let saved=false
  await page.route('**/api/native/zzz',async route=>{
    if(route.request().method()==='PUT'){
      const config=route.request().postDataJSON()
      expect(config.zzz_hold_attack_confirmed).toBe(true)
      expect(config.stage).toBe('zzz:skill:heating-test')
      expect(config.rules).toEqual(native.config.rules)
      saved=true
      await route.fulfill({json:native.profile})
    }else await route.fulfill({json:native})
  })
  await page.route('**/api/runs',async route=>{
    submitted.push(route.request().postDataJSON())
    await route.fulfill({json:{run:{id:'preview-zzz',profile_name:'绝区零定位',game:'zzz',
      status:'needs_attention',items:[],created_at:new Date().toISOString()}}})
  })
  await page.route('**/api/runs/preview-zzz/logs',route=>route.fulfill({json:[]}))
  await page.goto('/')
  await nav(page,'绝区零').click()
  const labels=await page.locator('.task-list .task-row button strong').allTextContents()
  expect(labels[labels.indexOf('咖啡')+1]).toBe('清体力')
  await page.getByRole('button',{name:/^清体力/}).click()
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue('zzz:skill:heating-test')
  await expect(page.getByRole('button',{name:'读取当前关卡',exact:true})).toBeDisabled()
  await expect(page.getByText('不使用药品、储备或货币补充',{exact:false})).toBeVisible()
  const permission=page.getByLabel('蕾米埃尔在 1 号位，允许自动长按攻击')
  await expect(permission).toBeChecked()
  await permission.uncheck()
  await expect(page.getByRole('button',{name:'定位副本（不挑战）',exact:true})).toBeDisabled()
  await permission.check()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  expect(saved).toBe(true)
  await page.getByRole('button',{name:'定位副本（不挑战）',exact:true}).click()
  expect(submitted).toHaveLength(1)
  expect(submitted[0]).toMatchObject({profile_id:'fixture-zzz',task_ids:['power'],navigation_only:true})
  expect(submitted[0]?.settlement_apply).toBeUndefined()
})

test('游戏与窗口可选截图方式，默认自动，随配置保存',async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config={...native.config,game_path:'C:/Fixture/StarRail.exe',tasks:['email']}
  const saved:string[]=[]
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      saved.push(route.request().postDataJSON().capture_method)
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  const select=page.getByLabel('截图方式')
  await expect(select).toHaveValue('auto')
  await expect(select.locator('option')).toHaveText([/^自动/,'Windows 图形捕获','PrintWindow','BitBlt'])
  await select.selectOption('PrintWindow')
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect.poll(()=>saved).toEqual(['PrintWindow'])
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  await expect(page.locator('.alert.info')).toHaveCount(0)  // notices are toasts that leave by themselves, not a pinned banner
})
