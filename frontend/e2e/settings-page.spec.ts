import { expect, test } from '@playwright/test'

// scripts/e2e-server.py (no worker); /api/autostart is a fixture so the real login item is never touched.
const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

async function fixture(page:any, pending:any=null){
  await page.route('**/api/health',(route:any)=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const overview=await(await page.request.get('/api/overview')).json()
  overview.autorun_pending=pending
  overview.games=overview.games.map((g:any)=>g.id==='starrail'?{...g,profiles:[{id:'p-sr',game:'starrail',instance_id:'native:starrail'}]}:g)
  await page.route('**/api/overview',(route:any)=>route.fulfill({json:overview}))
  const calls:any[]=[]
  const state={enabled:false,reason:'',delay_seconds:60,delay_range:[10,3600],autorun:{enabled:false,games:[] as string[],delay:60,once_per_day:false}}
  await page.route('**/api/autostart',async(route:any)=>{
    if(route.request().method()==='POST'){state.enabled=route.request().postDataJSON().enabled;calls.push(['autostart',state.enabled])}
    await route.fulfill({json:route.request().method()==='POST'?{enabled:state.enabled}:state})
  })
  await page.route('**/api/autorun',async(route:any)=>{
    const body=route.request().postDataJSON();calls.push(['autorun',body])
    state.autorun={...body,delay:body.delay??state.autorun.delay,once_per_day:body.once_per_day??state.autorun.once_per_day}
    await route.fulfill({json:state.autorun})
  })
  await page.route('**/api/autorun/cancel',async(route:any)=>{calls.push(['cancel']);await route.fulfill({json:{cancelled:true}})})
  let prefs={theme:'feiying',games:['endfield','starrail','zzz']}
  await page.route('**/api/preferences',async(route:any)=>{
    if(route.request().method()==='PUT'){const body=route.request().postDataJSON();calls.push(['prefs',body]);prefs={...prefs,...body}}
    await route.fulfill({json:prefs})
  })
  return calls
}

test('设置页用开关打开开机自启和开机后自动执行，并选择要执行的游戏',async({page})=>{
  const calls=await fixture(page)
  await page.goto('/')
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  const autostart=page.getByRole('switch',{name:'开机自启'})
  await expect(autostart).not.toBeChecked()
  await autostart.click()
  await expect(autostart).toBeChecked()
  await page.getByRole('switch',{name:'开机后自动执行'}).click()
  await expect(page.getByText('未选择游戏。')).toBeVisible()
  await page.locator('#settings-startup .chip').filter({hasText:'崩铁'}).click()
  await expect.poll(()=>calls).toEqual([['autostart',true],['autorun',{enabled:true,games:[]}],['autorun',{enabled:true,games:['starrail']}]])
  await expect(page.locator('#settings-startup .chip input').nth(1)).toBeChecked()
})

test('开机项失效时显示找不到的路径，重新打开开关后提示消失',async({page})=>{
  const stale='C:\\Users\\Administrator\\Downloads\\FeiyingDailyHub-v1.0.46-win-x64\\FeiyingDailyHub\\autostart.cmd'
  await page.route('**/api/autostart',async(route:any)=>{
    if(route.request().method()==='POST')await route.fulfill({json:{enabled:true,stale:''}})
    else await route.fulfill({json:{enabled:false,reason:'',stale,delay_seconds:60,delay_range:[10,3600],autorun:{enabled:false,games:[],delay:60,once_per_day:false,schedule:false,schedule_time:'05:00'}}})
  })
  await page.goto('/')
  await nav(page,'设置').click()
  const warning=page.locator('#settings-startup .settings-warn').filter({hasText:'开机项已失效'})
  await expect(warning).toContainText(stale)
  // A long path wraps inside the row instead of pushing the switch out.
  const row=(await page.locator('#settings-startup .settings-row').first().boundingBox())!
  const box=(await warning.boundingBox())!
  expect(box.x+box.width).toBeLessThanOrEqual(row.x+row.width)
  await expect(page.getByRole('switch',{name:'开机自启'})).toBeInViewport()
  await page.getByRole('switch',{name:'开机自启'}).click()
  await expect(page.getByRole('switch',{name:'开机自启'})).toBeChecked()
  await expect(warning).toHaveCount(0)
})

test('自动清理截图默认关闭，开关保存并显示上限和当前大小',async({page})=>{
  const puts:any[]=[]
  const state={enabled:false,cap_bytes:4*1024**3,png_bytes:5.3*1024**3,last:null}
  await page.route('**/api/evidence-retention',async(route:any)=>{
    if(route.request().method()==='PUT'){state.enabled=route.request().postDataJSON().enabled;puts.push(state.enabled)}
    await route.fulfill({json:state})
  })
  await page.goto('/')
  await nav(page,'设置').click()
  const toggle=page.getByRole('switch',{name:'自动清理截图'})
  await expect(toggle).not.toBeChecked()
  await expect(page.getByText('每天删除重复截图；超过 4 GB 时删除旧截图。当前 5.3 GB。')).toBeVisible()
  await toggle.click()
  await expect(toggle).toBeChecked()
  expect(puts).toEqual([true])
})

test('开机后等待的秒数可以改，填错范围会提示且不保存',async({page})=>{
  const calls=await fixture(page)
  await page.goto('/')
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await page.getByRole('switch',{name:'开机后自动执行'}).click()
  const delay=page.getByRole('spinbutton',{name:'开机后等待'})
  await expect(delay).toHaveValue('60')
  // The unit sits beside the box, not under it (the app-wide label style stacks by default).
  const box=(await delay.boundingBox())!, unit=(await page.locator('.settings-number span').boundingBox())!
  expect(unit.x).toBeGreaterThan(box.x+box.width-1)
  expect(Math.abs((unit.y+unit.height/2)-(box.y+box.height/2))).toBeLessThan(4)
  await delay.fill('5');await delay.press('Enter')
  await expect(page.getByRole('alert')).toContainText('10–3600 秒')
  await expect(delay).toHaveValue('60')
  // The app re-renders every second; what is being typed must survive it.
  await delay.fill('300');await page.waitForTimeout(1500)
  await expect(delay).toHaveValue('300')
  await delay.press('Enter')
  await expect.poll(()=>calls).toEqual([['autorun',{enabled:true,games:[]}],['autorun',{enabled:true,games:[],delay:300}]])
  await expect(page.getByText('开机自启后倒计时 300 秒')).toBeVisible()
})

test('每天只自动执行一次是自动执行下面的开关，改游戏时保留',async({page})=>{
  const calls=await fixture(page)
  await page.goto('/')
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await expect(page.getByRole('switch',{name:'每天只自动执行一次'})).toHaveCount(0)
  await page.getByRole('switch',{name:'开机后自动执行'}).click()
  const once=page.getByRole('switch',{name:'每天只自动执行一次'})
  await expect(once).not.toBeChecked()
  await once.click()
  await expect(once).toBeChecked()
  await page.locator('#settings-startup .chip').filter({hasText:'崩铁'}).click()
  await expect(once).toBeChecked()
  await expect.poll(()=>calls).toEqual([['autorun',{enabled:true,games:[]}],['autorun',{enabled:true,games:[],once_per_day:true}],
    ['autorun',{enabled:true,games:['starrail']}]])
})

test('打开设置时两侧面板收起，目录在左边并标出当前分组',async({page})=>{
  await fixture(page)
  await page.goto('/')
  await expect(page.locator('.log-panel')).toBeVisible()
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await expect(page.locator('.log-panel')).toBeHidden()
  await expect(page.locator('.task-panel')).toBeHidden()
  const directory=page.getByRole('navigation',{name:'设置分组'})
  const body=(await page.locator('.settings-body').boundingBox())!, side=(await directory.boundingBox())!
  expect(side.x+side.width).toBeLessThan(body.x)
  await directory.getByRole('button',{name:'外观'}).click()
  await expect(directory.getByRole('button',{name:'外观'})).toHaveAttribute('aria-current','location')
  await nav(page,'全部执行').click()
  await expect(page.locator('.log-panel')).toBeVisible()
})

test('关掉绯英主题换成通用名称和图标；不管理的游戏从目录和自动执行里消失',async({page})=>{
  const calls=await fixture(page)
  await page.goto('/')
  await expect(page.locator('.brand-icon')).toBeVisible()
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await expect(page.locator('html')).not.toHaveClass(/plain/)
  await page.getByRole('switch',{name:'绯英主题'}).click()
  await expect(page.locator('html')).toHaveClass(/plain/)
  await expect(page).toHaveTitle('游戏日常小助手')
  await expect(page.locator('.brand')).toContainText('游戏日常小助手')
  await expect(page.locator('.brand-icon')).toHaveAttribute('src',/plain-brand/)
  const managed=page.getByRole('group',{name:'小助手要管理的游戏'})
  await managed.getByLabel('终末地').uncheck()
  await managed.getByLabel('绝区零').uncheck()
  await expect(managed.getByLabel('崩铁')).toBeDisabled()
  const nav=page.getByRole('navigation',{name:'主菜单'})
  await expect(nav.getByRole('button')).toHaveText(['全部执行','崩铁','设置'])
  await page.getByRole('switch',{name:'开机后自动执行'}).click()
  await expect(page.locator('#settings-startup .chip')).toHaveText(['崩铁'])
  await expect(page.locator('#settings-games .settings-row strong')).toHaveText(['小助手要管理的游戏','清完日常后关闭游戏','崩铁'])
  expect(calls.filter(c=>c[0]==='prefs')).toEqual([['prefs',{theme:'plain'}],['prefs',{games:['starrail','zzz']}],['prefs',{games:['starrail']}]])
  await nav.getByRole('button',{name:'全部执行',exact:true}).click()
  await expect(page.getByRole('checkbox',{name:/^执行/})).toHaveCount(1)
})

test('设置页可以直接跳到游戏的「游戏与窗口」',async({page})=>{
  await fixture(page)
  await page.goto('/')
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await page.locator('#settings-games .settings-row').filter({hasText:'崩铁'}).getByRole('button',{name:'游戏与窗口'}).click()
  await expect(page.getByText('设置与执行记录')).toHaveCount(0)
  await expect(nav(page,'崩铁')).toHaveClass(/chosen/)
  await expect(page.getByLabel('截图方式')).toBeVisible()
})

test('开机自动执行倒计时显示要执行的游戏，可以取消',async({page})=>{
  const calls=await fixture(page,{deadline:Date.now()/1000+42,games:['starrail','zzz']})
  await page.goto('/')
  const banner=page.getByRole('status').filter({hasText:'开机自动执行'})
  await expect(banner).toContainText('崩铁 → 绝区零')
  await expect(banner).toContainText(/\d+ 秒后开始/)
  await banner.getByRole('button',{name:'取消这次开机自动执行'}).click()
  await expect.poll(()=>calls).toEqual([['cancel']])
})

test('自动更新开关：安装版可以打开，开发版灰掉并说明原因',async({page})=>{
  await fixture(page)
  const puts:any[]=[]
  let auto={enabled:false,self_update:true,last:null}
  await page.route('**/api/update/auto',async(route:any)=>{
    if(route.request().method()==='PUT'){auto={...auto,enabled:route.request().postDataJSON().enabled};puts.push(auto.enabled)}
    await route.fulfill({json:auto})
  })
  await page.goto('/')
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  const toggle=page.getByRole('switch',{name:'自动更新'})
  await expect(toggle).toBeEnabled()
  await toggle.check()
  await expect(toggle).toBeChecked()
  expect(puts).toEqual([true])
  await page.unroute('**/api/update/auto')
  await page.reload()
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置',exact:true}).click()
  await expect(page.getByRole('switch',{name:'自动更新'})).toBeDisabled()
  await expect(page.getByText('这是开发版，不支持应用内更新。')).toBeVisible()
})

test('自动关机：设置里两个开关和关机时间，倒计时横幅可以取消',async({page})=>{
  const calls=await fixture(page)
  let power={after_auto:false,schedule:false,time:'02:00'}
  await page.route('**/api/power',async(route:any)=>{
    if(route.request().method()==='PUT'){const body=route.request().postDataJSON();calls.push(['power',body]);power={...power,...body}}
    await route.fulfill({json:power})
  })
  await page.route('**/api/power/cancel',async(route:any)=>{calls.push(['power-cancel']);await route.fulfill({json:{cancelled:true}})})
  await page.goto('/')
  await nav(page,'设置').click()
  await page.getByRole('switch',{name:'自动执行跑完后关机'}).click()
  await page.getByRole('switch',{name:'定时关机'}).click()
  const time=page.getByLabel('每天几点关机')
  await expect(time).toHaveValue('02:00')
  await time.fill('23:30')
  await expect.poll(()=>calls.filter(c=>c[0]==='power')).toEqual([['power',{after_auto:true}],['power',{schedule:true}],['power',{time:'23:30'}]])
  // The page refreshes every 2 seconds; the chosen time must stay, and the box never locks while saving.
  await page.waitForTimeout(4500)
  await expect(time).toHaveValue('23:30')
  await expect(time).toBeEnabled()
  await time.fill('23:30')
  await page.waitForTimeout(300)
  expect(calls.filter(c=>c[0]==='power')).toHaveLength(3)   // an unchanged time is not saved again

  const overview=await(await page.request.get('/api/overview')).json()
  overview.shutdown_pending={deadline:Date.now()/1000+42,reason:'after_auto'}
  await page.route('**/api/overview',(route:any)=>route.fulfill({json:overview}))
  await nav(page,'全部执行').click()
  const banner=page.getByRole('status').filter({hasText:'自动关机'})
  await expect(banner).toContainText(/\d+ 秒后关机/)
  await expect(banner).toContainText('自动执行已跑完')
  await banner.getByRole('button',{name:'取消关机'}).click()
  await expect.poll(()=>calls.filter(c=>c[0]==='power-cancel')).toEqual([['power-cancel']])
})

test('清完日常后关闭游戏：每个游戏单独勾选，默认都不勾',async({page})=>{
  const calls=await fixture(page)
  await page.goto('/')
  await nav(page,'设置').click()
  const group=page.getByRole('group',{name:'清完日常后关闭游戏'})
  await expect(group.getByRole('checkbox')).toHaveCount(3)
  for(const box of await group.getByRole('checkbox').all())await expect(box).not.toBeChecked()
  await group.getByRole('checkbox',{name:'崩铁'}).click()
  await expect(group.getByRole('checkbox',{name:'崩铁'})).toBeChecked()
  await group.getByRole('checkbox',{name:'绝区零'}).click()
  await expect(group.getByRole('checkbox',{name:'绝区零'})).toBeChecked()
  await expect(group.getByRole('checkbox',{name:'终末地'})).not.toBeChecked()
  await group.getByRole('checkbox',{name:'崩铁'}).click()
  await expect(group.getByRole('checkbox',{name:'崩铁'})).not.toBeChecked()
  expect(calls.filter(c=>c[0]==='prefs').map(c=>c[1].close_after_daily)).toEqual([['starrail'],['starrail','zzz'],['zzz']])
})

test('启用了多账号的游戏不用再设置清完日常后关闭游戏；停用账号后恢复自己的选择',async({page})=>{
  const calls=await fixture(page)
  await page.route('**/api/native/starrail/accounts',(route:any)=>route.fulfill({json:{accounts:[{id:'a1',name:'甲',uid_tail:'1234',enabled:true,status:'ok'}]}}))
  await page.route('**/api/native/zzz/accounts',(route:any)=>route.fulfill({json:{accounts:[{id:'b1',name:'乙',uid_tail:'5678',enabled:false,status:'ok'}]}}))
  await page.goto('/')
  await nav(page,'设置').click()
  const group=page.getByRole('group',{name:'清完日常后关闭游戏'})
  const starrail=group.getByRole('checkbox',{name:'崩铁'})
  await expect(starrail).toBeChecked()
  await expect(starrail).toBeDisabled()
  await expect(page.locator('#settings-games')).toContainText('崩铁已启用多账号，执行完会关闭游戏。')
  const zzz=group.getByRole('checkbox',{name:'绝区零'})
  await expect(zzz).toBeEnabled()
  await expect(zzz).not.toBeChecked()
  await zzz.click()
  await expect(zzz).toBeChecked()
  expect(calls.filter(c=>c[0]==='prefs').map(c=>c[1].close_after_daily)).toEqual([['zzz']])
  await page.unroute('**/api/native/starrail/accounts')
  await page.route('**/api/native/starrail/accounts',(route:any)=>route.fulfill({json:{accounts:[{id:'a1',name:'甲',uid_tail:'1234',enabled:false,status:'ok'}]}}))
  await nav(page,'崩铁').click()
  await nav(page,'设置').click()
  await expect(starrail).toBeEnabled()
  await expect(starrail).not.toBeChecked()
  await expect(page.locator('#settings-games')).not.toContainText('已启用多账号')
})

test('通用主题下可以换左上角头像，也可以恢复默认',async({page})=>{
  await fixture(page)
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==','base64')
  let prefs:any={theme:'plain',games:['endfield','starrail','zzz'],avatar:null}
  const uploads:any[]=[]
  await page.route('**/api/preferences',async(route:any)=>{
    if(route.request().method()==='PUT')prefs={...prefs,...route.request().postDataJSON()}
    await route.fulfill({json:prefs})
  })
  await page.route('**/api/preferences/avatar*',async(route:any)=>{
    const request=route.request()
    if(request.method()==='PUT'){uploads.push([request.headers()['content-type'],request.postDataBuffer()?.length]);prefs={...prefs,avatar:'7'}}
    if(request.method()==='DELETE')prefs={...prefs,avatar:null}
    await route.fulfill(request.method()==='GET'?{body:png,contentType:'image/png'}:{json:prefs})
  })
  await page.goto('/')
  await expect(page.locator('.brand-icon')).toHaveAttribute('src',/plain-brand/)
  await nav(page,'设置').click()
  await expect(page.getByRole('button',{name:'恢复默认头像'})).toHaveCount(0)
  await page.getByLabel('选择头像图片').setInputFiles({name:'me.png',mimeType:'image/png',buffer:png})
  await expect(page.locator('.brand-icon')).toHaveAttribute('src','/api/preferences/avatar?v=7')
  await expect(page.getByAltText('当前头像')).toHaveAttribute('src','/api/preferences/avatar?v=7')
  expect(uploads).toEqual([['image/png',png.length]])
  await expect(page.getByText('头像已更换')).toBeVisible()
  await page.getByRole('button',{name:'恢复默认头像'}).click()
  await expect(page.locator('.brand-icon')).toHaveAttribute('src',/plain-brand/)
  // The 绯英 theme keeps 绯英's own picture and offers no avatar choice.
  await page.getByRole('switch',{name:'绯英主题'}).click()
  await expect(page.locator('.brand-icon')).not.toHaveAttribute('src',/plain-brand|avatar/)
  await expect(page.getByText('头像',{exact:true})).toHaveCount(0)
})

test('开了开机自启但没开免确认启动时，提醒开机要有人点管理员确认',async({page})=>{
  await fixture(page)
  let installed=false
  await page.route('**/api/elevated-task',(route:any)=>route.fulfill({json:{enabled:installed,can_change:true}}))
  await page.goto('/')
  await nav(page,'设置').click()
  const warning=page.locator('#settings-startup').getByText('需点击管理员确认')
  await expect(page.getByRole('switch',{name:'免确认启动'})).not.toBeChecked()
  await expect(warning).toHaveCount(0)  // 开机自启关着：不提醒
  await page.getByRole('switch',{name:'开机自启'}).click()
  await expect(warning).toBeVisible()
  await expect(warning).toHaveCSS('color','rgb(162, 74, 21)')
  installed=true
  await page.reload()
  await nav(page,'设置').click()
  await expect(page.getByRole('switch',{name:'免确认启动'})).toBeChecked()
  await expect(page.getByRole('switch',{name:'开机自启'})).toBeChecked()
  await expect(warning).toHaveCount(0)
})
