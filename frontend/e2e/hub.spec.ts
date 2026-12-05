import { expect, test } from '@playwright/test'

// Browser verification uses a server with no desktop worker. A fixture health
// response exercises UI states without connecting to the production executor.
test.beforeEach(async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
})

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

test('终末地直接使用 MaaEnd 当前实例，无平台保存或第二份选择，正在执行不重复开始',async({page})=>{
  const overview=await(await page.request.get('/api/overview')).json()
  const task={id:'fixture-reward',name:'DailyRewards',label:'日常奖励领取'}
  overview.tool={available:true,path:'C:/Fixture/MaaEnd',version:'test',current_instance_id:'maa-selected',
    instances:[{id:'maa-selected',name:'Maa 中选中的日常',supported:true,controller:'Win32-Front',tasks:[task]}],message:'配置可读取'}
  overview.runs=[];overview.queue_hold=null
  overview.games[0].profiles=[]
  let submits=0
  await page.route('**/api/overview',route=>route.fulfill({json:overview}))
  await page.route('**/api/runs',async route=>{
    expect(route.request().method()).toBe('POST')
    expect(route.request().postDataJSON().profile_id).toBe('endfield:current')
    submits++
    await route.fulfill({json:{run:null,already_running:true,message:'MaaEnd 正在执行，未重复开始；已有手动任务不接管、不停止'}})
  })
  await page.route('**/api/profiles',()=>{throw new Error('Endfield must not need platform save')})
  await page.goto('/')
  await nav(page,'终末地').click()
  await expect(page.getByText('Maa 中选中的日常',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'保存配置',exact:true})).toHaveCount(0)
  await expect(page.getByRole('combobox')).toHaveCount(0)
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeEnabled()
  await page.getByRole('button',{name:'开始',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('MaaEnd 正在执行')
  expect(submits).toBe(1)
  await page.screenshot({path:'../.tmp/endfield-current.png',fullPage:true})
})

for(const previous of ['', '旧版饮品'])test(`咖啡直接选择无需手输且保留已有值 ${previous||'空配置'}`,async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.coffee=previous;native.config.allow_coffee_purchase=false
  let saved=false
  await page.route('**/api/native/zzz',async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON()
      expect(values.coffee).toBe('汀曼特调')
      expect(values.allow_coffee_purchase).toBe(false)
      expect(values.tasks).toEqual(['email'])
      native.config=values;saved=true
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:zzz'}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:'咖啡',exact:false}).click()
  const picker=page.getByRole('combobox',{name:'选择饮品',exact:true})
  await expect(picker).toHaveValue(previous)
  await expect(page.getByPlaceholder('填写要购买的饮品')).toHaveCount(0)
  if(previous)await expect(page.getByText('原饮品不在当前目录中，已保留。',{exact:false})).toBeVisible()
  await picker.selectOption('汀曼特调')
  await expect(page.getByText('参数未保存',{exact:true})).toBeVisible()
  await expect(page.getByRole('checkbox',{name:'允许购买此饮品并承担对应花费',exact:true})).not.toBeChecked()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload()
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:'咖啡',exact:false}).click()
  await expect(picker).toHaveValue('汀曼特调')
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:'../.tmp/coffee-picker.png',fullPage:true})
  expect(saved).toBe(true)
})

for(const game of ['starrail','zzz'])test(`${game} 未配置套装弃置开关保存且两处规则页面同步`,async({page})=>{
  const native=await(await page.request.get('/api/native/'+game)).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[];native.config.discard_unconfigured_sets=false
  let saves=0
  await page.route('**/api/native/'+game,async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON()
      expect(values.discard_unconfigured_sets).toBe(true)
      expect(values.rules).toEqual([])
      native.config=values;saves++
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:'+game}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,game==='zzz'?'绝区零':'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  const option=page.getByRole('checkbox',{name:'未配置保留规则的套装，自动标记弃置',exact:true})
  await expect(option).not.toBeChecked()
  await option.check()
  await expect(page.getByText('参数未保存',{exact:true})).toBeVisible()
  await expect(page.getByText('没有保留规则：',{exact:false})).toBeVisible()
  {
    await page.getByRole('button',{name:'清体力',exact:false}).click()
    await expect(option).toBeChecked()
    await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
    await expect(option).toBeChecked()
  }
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload()
  await nav(page,game==='zzz'?'绝区零':'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await expect(option).toBeChecked()
  expect(saves).toBe(1)
})

test('自研任务页及手机布局，保持只读', async ({page}) => {
  // This case intentionally exercises an uncalibrated screen. Its expectation
  // must not depend on the live-screen calibration record shipped with assets.
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.capabilities={...native.capabilities,settlement:false,batch:false}
  await page.route('**/api/native/starrail',route=>route.fulfill({json:native}))
  const posts: string[]=[]
  page.on('request',r=>{if(r.method()==='POST'||r.method()==='PUT')posts.push(r.url())})
  await page.setViewportSize({width:1440,height:1000})
  await page.goto('/')
  await nav(page,'崩铁').click()
  await expect(page.getByText('绯英小助手',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
  await expect(page.getByText('执行器在线',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'领取邮件'}).click()
  await expect(page.getByRole('heading',{name:'领取邮件'})).toBeVisible()
  await page.screenshot({path:'../.tmp/native-workbench-desktop.png',fullPage:true})
  await nav(page,'绝区零').click()
  await expect(page.getByRole('region',{name:'装备实时辅助',exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'游戏与窗口',exact:true})).toBeVisible()
  await nav(page,'终末地').click()
  await expect(page.getByRole('button',{name:'打开 MaaEnd（不执行日常）'})).toBeVisible()
  await page.setViewportSize({width:390,height:844})
  await nav(page,'崩铁').click()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:'../.tmp/native-workbench-mobile.png',fullPage:true})
  expect(posts).toEqual([])
})

test('自定词条规则可以编辑，未保存不能执行', async ({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.capabilities={...native.capabilities,settlement:false,batch:false}
  await page.route('**/api/native/starrail',route=>route.fulfill({json:native}))
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'清体力'}).click()
  await expect(page.getByText('不使用药品、储备或货币补充体力。',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  await page.getByRole('button',{name:'必须同时具有的副词条',exact:true}).click()
  await page.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await page.getByRole('checkbox',{name:'暴击伤害',exact:true}).check()
  await page.getByRole('button',{name:'候选副词条',exact:true}).click()
  await page.getByRole('checkbox',{name:'攻击力（百分比）',exact:true}).check()
  await page.getByRole('checkbox',{name:'速度',exact:true}).check()
  await page.getByLabel('候选词条至少命中几种').fill('1')
  await expect(page.getByText('参数未保存',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
  await page.screenshot({path:'../.tmp/native-rules.png',fullPage:true})
})

test('隔离模拟保存、排队与停止，共用任务接口',async({page})=>{
  const actual=await(await page.request.get('/api/overview')).json()
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  const profile={id:'starrail-native:starrail',game:'starrail',name:'我的日常',instance_id:'native:starrail',enabled:true,timeout_seconds:7200,tasks:[{id:'email',name:'email',label:'领取邮件'}]}
  const overview=structuredClone(actual);overview.runs=[]
  let key=''
  await page.route('**/api/**',async route=>{
    const request=route.request();const path=new URL(request.url()).pathname
    let response: unknown
    if(path==='/api/overview')response=overview
    else if(path==='/api/health')response={worker_running:true}
    else if(path==='/api/notifications')response={items:[],cursor:0}
    else if(path==='/api/onboarding')response={done:true}
    else if(path==='/api/preferences')response={theme:'feiying',games:['endfield','starrail','zzz']}
    else if(path==='/api/stop-hotkey')response={label:'Ctrl+Alt+S'}
    else if(path==='/api/update/check')response={latest:null,self_update:false}
    else if(path==='/api/update/auto')response={enabled:false,self_update:false,last:null}
    else if(path==='/api/update')response={current:'1.0.0',latest:null,self_update:false}
    else if(path==='/api/update/defer')response={ok:true}
    else if(path==='/api/native/starrail/equipment-assist'&&request.method()==='GET')response={enabled:false,state:'off',message:'已关闭'}
    else if(path==='/api/native/starrail/env-check'&&request.method()==='GET')response=null
    else if(path==='/api/native/starrail/accounts'&&request.method()==='GET')response={accounts:[]}
    else if(path==='/api/native/starrail'&&request.method()==='GET')response=native
    else if(path==='/api/native/starrail'&&request.method()==='PUT'){
      expect(request.postDataJSON().tasks).toEqual(['email']);response=profile
    }else if(path==='/api/runs'&&request.method()==='POST'){
      key=request.postDataJSON().request_key
      const run={id:'fixture-run',profile_id:profile.id,profile_name:profile.name,game:'starrail',status:'queued',created_at:new Date().toISOString(),message:'已加入队列',items:profile.tasks.map(t=>({...t,status:'pending'}))}
      overview.runs=[run];response={run}
    }else if(path.endsWith('/cancel')){overview.runs[0].status='cancelled';overview.runs[0].message='排队任务已取消';response=overview.runs[0]}
    else if(path.endsWith('/logs'))response=[]
    else throw new Error(`Unexpected request ${request.method()} ${path}`)
    await route.fulfill({json:response})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await page.getByRole('button',{name:'开始',exact:true}).click()
  await expect(page.getByRole('status').filter({hasText:'任务已加入统一队列'})).toBeVisible()
  expect(key.length).toBeGreaterThan(10)
  await page.getByRole('button',{name:'停止',exact:true}).click()
  await expect(page.getByText('排队任务已取消',{exact:true})).toBeVisible()
})


test('套装搜索、多选、按部位限制词条，并保留已有选择',async({page})=>{
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  const sets=page.getByRole('button',{name:'套装（留空不限）',exact:true})
  await sets.click()
  await page.getByRole('searchbox',{name:'搜索套装（留空不限）'}).fill('快枪手')
  await page.getByRole('checkbox',{name:'野穗伴行的快枪手',exact:false}).check()
  await page.getByRole('searchbox',{name:'搜索套装（留空不限）'}).fill('繁星')
  await page.getByRole('checkbox',{name:'繁星竞技场',exact:false}).check()
  await sets.click()
  await expect(page.getByRole('button',{name:'移除野穗伴行的快枪手'})).toBeVisible()
  await expect(page.getByRole('button',{name:'移除繁星竞技场'})).toBeVisible()
  await expect(page.getByText('高级：仅匹配部分部位',{exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'规则适用部位（留空整套）',exact:true}).click()
  await page.getByRole('group',{name:'规则适用部位（留空整套）',exact:true}).getByRole('checkbox',{name:'躯干',exact:false}).check()
  await page.getByRole('button',{name:'躯干主词条（留空不限）',exact:true}).click()
  await expect(page.getByRole('checkbox',{name:'暴击率',exact:true})).toBeVisible()
  await expect(page.getByRole('checkbox',{name:'速度',exact:true})).toHaveCount(0)
  await page.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await page.getByRole('button',{name:'躯干主词条（留空不限）',exact:true}).click()
  await page.getByRole('button',{name:'规则适用部位（留空整套）',exact:true}).click()
  await page.getByRole('group',{name:'规则适用部位（留空整套）',exact:true}).getByRole('checkbox',{name:'躯干',exact:false}).uncheck()
  await page.getByRole('group',{name:'规则适用部位（留空整套）',exact:true}).getByRole('checkbox',{name:'脚部',exact:false}).check()
  await expect(page.getByRole('button',{name:'脚部主词条（留空不限）',exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'躯干主词条（留空不限）',exact:true})).toBeVisible()
  await page.getByRole('group',{name:'规则适用部位（留空整套）',exact:true}).getByRole('checkbox',{name:'躯干',exact:false}).check()
  await expect(page.getByRole('button',{name:'移除暴击率'})).toBeVisible()
  await page.screenshot({path:'../.tmp/equipment-catalog-desktop.png',fullPage:true})
  page.on('dialog',dialog=>dialog.accept())
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await expect(page.getByText('与清体力共用，在结算时筛选。',{exact:true})).toBeVisible()
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  await page.getByRole('button',{name:'规则适用盘位（留空整套）',exact:true}).click()
  await page.getByRole('group',{name:'规则适用盘位（留空整套）',exact:true}).getByRole('checkbox',{name:'6 号盘',exact:false}).check()
  await page.getByRole('button',{name:'6 号盘主词条（留空不限）',exact:true}).click()
  await expect(page.getByRole('checkbox',{name:'冲击力',exact:true})).toBeVisible()
  await expect(page.getByRole('checkbox',{name:'暴击率',exact:true})).toHaveCount(0)
  await expect(page.getByRole('button',{name:'4 号盘主词条（留空不限）',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'必须同时具有的副词条',exact:true}).click()
  await expect(page.getByRole('checkbox',{name:'异常精通',exact:true})).toBeVisible()
  await expect(page.getByRole('checkbox',{name:'速度',exact:true})).toHaveCount(0)
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:'../.tmp/equipment-catalog-mobile.png',fullPage:true})
})

test('绝区零整套规则独立盘位主词条保存重载，旧通用条件保留',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'整套盘子',sets:[],slots:[],mains:[],required:['暴击伤害'],any_of:[],minimum_matches:0,minimum_values:{}},
    {name:'旧盘子',sets:[],slots:['6'],mains:['冲击力'],required:[],any_of:[],minimum_matches:0,minimum_values:{}}]
  let saves=0
  await page.route('**/api/native/zzz',async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON();saves++
      expect(values.rules[0].slots).toEqual([])
      expect(values.rules[0].required).toEqual(['暴击伤害'])
      expect(values.rules[0].mains_by_slot).toEqual(saves===1?{'4':['暴击率'],'5':['穿透率'],'6':['冲击力']}:{'4':['暴击率'],'5':['穿透率']})
      expect(values.rules[1].slots).toEqual(['6']);expect(values.rules[1].mains).toEqual(['冲击力'])
      native.config=values
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:zzz'}})
    }else await route.fulfill({json:native})
  })
  async function expand(){
    await nav(page,'绝区零').click()
    await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
    await page.getByRole('button',{name:'展开或收起规则：整套盘子',exact:true}).click()
  }
  await page.goto('/');await expand()
  for(const [slot,stat] of [['4','暴击率'],['5','穿透率'],['6','冲击力']]){
    await page.getByRole('button',{name:`${slot} 号盘主词条（留空不限）`,exact:true}).click()
    await page.getByRole('checkbox',{name:stat,exact:true}).check()
    await page.getByRole('button',{name:`${slot} 号盘主词条（留空不限）`,exact:true}).click()
  }
  await expect(page.getByRole('button',{name:/[123] 号盘主词条/})).toHaveCount(0)
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload();await expand()
  const sixth=page.getByRole('region',{name:'6 号盘条件',exact:true})
  await expect(sixth.getByRole('button',{name:'移除冲击力',exact:true})).toBeVisible()
  await sixth.getByRole('button',{name:'6 号盘主词条（留空不限）',exact:true}).click()
  await page.getByRole('button',{name:'清空选择',exact:true}).click()
  await page.getByRole('button',{name:'展开或收起规则：旧盘子',exact:true}).click()
  await expect(page.getByRole('button',{name:'主词条',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saves).toBe(2)
  await page.screenshot({path:'../.tmp/zzz-slot-main-rules.png',fullPage:true})
})

test('绝区零各盘位独立副词条复制、覆盖、留空及取消恢复，保存重载保留',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'独立盘子',sets:[],slots:[],mains:[],required:['异常精通'],
    any_of:[],minimum_matches:0,minimum_values:{},mains_by_slot:{'4':['暴击率'],'5':['穿透率'],'6':['冲击力']}}]
  let saves=0
  await page.route('**/api/native/zzz',async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON();saves++
      const rule=values.rules[0]
      expect(rule.required).toEqual(['异常精通'])
      expect(rule.mains_by_slot).toEqual({'4':['暴击率'],'5':['穿透率'],'6':['冲击力']})
      if(saves===1){
        expect(rule.substats_by_slot['4'].required).toEqual(['暴击率'])
        expect(rule.substats_by_slot['5'].required).toEqual(['暴击伤害'])
        expect(rule.substats_by_slot['6']).toEqual({required:[],any_of:[],minimum_matches:0,minimum_values:{}})
      }else expect(rule.substats_by_slot).toBeUndefined()
      native.config=values
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:zzz'}})
    }else await route.fulfill({json:native})
  })
  async function expand(){
    await nav(page,'绝区零').click()
    await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
    await page.getByRole('button',{name:'展开或收起规则：独立盘子',exact:true}).click()
  }
  await page.goto('/');await expand()
  for(const [slot,stat] of [['4','暴击率'],['5','暴击伤害'],['6','']]){
    await page.getByRole('checkbox',{name:`${slot} 号盘使用独立副词条`,exact:true}).check()
    const region=page.getByRole('region',{name:`${slot} 号盘条件`,exact:true})
    await expect(region.getByRole('button',{name:'移除异常精通',exact:true})).toBeVisible()
    await region.getByRole('button',{name:`${slot} 号盘必须同时具有的副词条`,exact:true}).click()
    await region.getByRole('button',{name:'清空选择',exact:true}).click()
    if(stat)await region.getByRole('checkbox',{name:stat,exact:true}).check()
    await region.getByRole('button',{name:`${slot} 号盘必须同时具有的副词条`,exact:true}).click()
  }
  await expect(page.getByRole('checkbox',{name:'1 号盘使用独立副词条',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload();await expand()
  await expect(page.getByRole('checkbox',{name:'4 号盘使用独立副词条',exact:true})).toBeChecked()
  await expect(page.getByRole('region',{name:'5 号盘条件',exact:true}).getByRole('button',{name:'移除暴击伤害',exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'6 号盘必须同时具有的副词条',exact:true})).toContainText('不限')
  await page.screenshot({path:'../.tmp/zzz-slot-substat-rules.png',fullPage:true})
  for(const slot of ['4','5','6']){
    await page.getByRole('checkbox',{name:`${slot} 号盘使用独立副词条`,exact:true}).uncheck()
    await expect(page.getByRole('region',{name:`${slot} 号盘条件`,exact:true}).getByText('使用统一副词条：',{exact:false})).toContainText('异常精通')
  }
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saves).toBe(2)
})

test('识别窗口只填入所选 EXE 返回的标题，不启动任务',async({page})=>{
  const calls:string[]=[]
  await page.route('**/api/native/starrail/windows',async route=>{
    expect(route.request().postDataJSON().game_path).toBe('C:/Fixture/Game.exe')
    calls.push('detect')
    await route.fulfill({json:{windows:[{title:'实际游戏窗口',pid:123}],message:'已找到'}})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  await expect(page.getByText('开始时按游戏程序自动识别',{exact:true})).toBeVisible()
  await page.getByLabel('游戏程序路径',{exact:false}).fill('C:/Fixture/Game.exe')
  await page.getByRole('button',{name:'识别窗口',exact:true}).click()
  await expect(page.getByText('实际游戏窗口',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'只读检测画面'})).toBeEnabled()
  expect(calls).toEqual(['detect'])
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
  await page.screenshot({path:'../.tmp/window-detection.png',fullPage:true})
})

test('星铁一套规则分别选择躯干脚部主词条，保存重载及清空不限',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'分部位板子',sets:['野穗伴行的快枪手'],slots:[],mains:[],required:['速度'],any_of:[],minimum_matches:0,minimum_values:{}}]
  let saves=0
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON();saves++
      expect(values.rules[0].mains).toEqual([])
      expect(values.rules[0].required).toEqual(['速度'])
      expect(values.rules[0].mains_by_slot).toEqual(saves===1?{'躯干':['暴击率'],'脚部':['速度']}:{'躯干':['暴击率']})
      native.config=values
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  async function expand(){
    await nav(page,'崩铁').click()
    await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
    await page.getByRole('button',{name:'展开或收起规则：分部位板子',exact:true}).click()
  }
  await expand()
  await expect(page.getByRole('button',{name:'主词条',exact:true})).toHaveCount(0)
  await expect(page.getByRole('button',{name:/头部主词条|手部主词条/})).toHaveCount(0)
  await page.getByRole('button',{name:'躯干主词条（留空不限）',exact:true}).click()
  await page.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await expect(page.getByRole('checkbox',{name:'速度',exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'脚部主词条（留空不限）',exact:true}).click()
  await page.getByRole('checkbox',{name:'速度',exact:true}).check()
  await expect(page.getByRole('checkbox',{name:'暴击率',exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload();await expand()
  await expect(page.getByRole('button',{name:'移除暴击率',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'脚部主词条（留空不限）',exact:true}).click()
  await page.getByRole('button',{name:'清空选择',exact:true}).click()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saves).toBe(2)
  await page.screenshot({path:'../.tmp/slot-main-rules.png',fullPage:true})
})

test('部位副词条覆盖统一条件，冲突提示、独立留空、保存重载及恢复统一',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'独立副词条板子',sets:['戏梦点星的伶人'],slots:[],mains:[],
    mains_by_slot:{'躯干':['暴击率','暴击伤害'],'脚部':['速度']},required:[],
    any_of:['暴击率','暴击伤害','速度'],minimum_matches:2,minimum_values:{}}]
  let saves=0
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      const values=route.request().postDataJSON();saves++
      const rule=values.rules[0]
      expect(rule.slots).toEqual([])
      expect(rule.mains_by_slot).toEqual({'躯干':['暴击率','暴击伤害'],'脚部':['速度']})
      expect(rule.any_of).toEqual(['暴击率','暴击伤害','速度'])
      expect(rule.minimum_matches).toBe(2)
      expect(rule.required).toEqual(['效果抵抗'])
      if(saves===1){
        expect(rule.substats_by_slot['躯干']).toEqual({required:['效果命中'],any_of:[],minimum_matches:0,minimum_values:{}})
        expect(rule.substats_by_slot['脚部']).toEqual({required:[],any_of:[],minimum_matches:0,minimum_values:{}})
      }else expect(rule.substats_by_slot).toBeUndefined()
      native.config=values
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  async function expand(){
    await nav(page,'崩铁').click()
    await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
    await page.getByRole('button',{name:'展开或收起规则：独立副词条板子',exact:true}).click()
  }
  await page.goto('/');await expand()
  const body=page.getByRole('region',{name:'躯干条件',exact:true})
  const feet=page.getByRole('region',{name:'脚部条件',exact:true})
  await expect(body.getByRole('note')).toHaveCount(0)
  await expect(body.getByText('使用统一副词条：',{exact:false})).toContainText('至少 2 种')
  await page.getByRole('checkbox',{name:'躯干使用独立副词条',exact:true}).check()
  await body.getByRole('button',{name:'躯干候选副词条',exact:true}).click()
  await body.getByRole('button',{name:'清空选择',exact:true}).click()
  await body.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await body.getByRole('checkbox',{name:'暴击伤害',exact:true}).check()
  await body.getByLabel('躯干候选词条至少命中几种').fill('2')
  await expect(body.getByRole('note')).toHaveCount(2)
  await body.getByRole('button',{name:'清空选择',exact:true}).click()
  await body.getByRole('button',{name:'躯干必须同时具有的副词条',exact:true}).click()
  await body.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await expect(body.getByRole('note')).toContainText('暴击率主词条与必有副词条')
  await body.getByRole('checkbox',{name:'暴击率',exact:true}).uncheck()
  await body.getByRole('checkbox',{name:'效果命中',exact:true}).check()
  await expect(body.getByRole('note')).toHaveCount(0)
  await page.getByRole('checkbox',{name:'脚部使用独立副词条',exact:true}).check()
  await feet.getByRole('button',{name:'脚部候选副词条',exact:true}).click()
  await feet.getByRole('button',{name:'清空选择',exact:true}).click()
  await feet.getByRole('button',{name:'脚部候选副词条',exact:true}).click()
  await page.getByRole('button',{name:'必须同时具有的副词条',exact:true}).click()
  await page.getByRole('checkbox',{name:'效果抵抗',exact:true}).check()
  await page.getByRole('button',{name:'必须同时具有的副词条',exact:true}).click()
  await expect(page.getByRole('region',{name:'头部条件',exact:true}).getByText('使用统一副词条：',{exact:false})).toBeVisible()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  await page.reload();await expand()
  await expect(page.getByRole('checkbox',{name:'躯干使用独立副词条',exact:true})).toBeChecked()
  await expect(body.getByRole('button',{name:'移除效果命中',exact:true})).toBeVisible()
  await expect(feet.getByRole('button',{name:'脚部必须同时具有的副词条',exact:true})).toContainText('不限')
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:'../.tmp/slot-substat-rules.png',fullPage:true})
  await page.getByRole('checkbox',{name:'躯干使用独立副词条',exact:true}).uncheck()
  await page.getByRole('checkbox',{name:'脚部使用独立副词条',exact:true}).uncheck()
  await expect(body.getByText('使用统一副词条：',{exact:false})).toContainText('至少 2 种')
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saves).toBe(2)
})

test('旧单部位双暴主词条可显式改为整套，始终显示其他部位且保留副词条',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'旧躯干规则',sets:['戏梦点星的伶人'],slots:['躯干'],mains:['暴击率','暴击伤害'],required:['速度'],any_of:['暴击率','暴击伤害'],minimum_matches:2,minimum_values:{}}]
  let saved=false
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      const rule=route.request().postDataJSON().rules[0]
      expect(rule.slots).toEqual([]);expect(rule.mains).toEqual([])
      expect(rule.mains_by_slot).toEqual({'躯干':['暴击率','暴击伤害'],'脚部':['速度']})
      expect(rule.required).toEqual(['速度']);expect(rule.any_of).toEqual(['暴击率','暴击伤害']);expect(rule.minimum_matches).toBe(2)
      saved=true;await route.fulfill({json:{id:'fixture',enabled:true}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await page.getByRole('button',{name:'展开或收起规则：旧躯干规则',exact:true}).click()
  await expect(page.getByRole('button',{name:'脚部主词条（留空不限）',exact:true})).toBeVisible()
  await page.getByRole('button',{name:'脚部主词条（留空不限）',exact:true}).click()
  await page.getByRole('checkbox',{name:'速度',exact:true}).check()
  await page.getByRole('button',{name:'改为整套适用，保留已有条件',exact:true}).click()
  await expect(page.getByRole('button',{name:'主词条',exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存');expect(saved).toBe(true)
  await page.screenshot({path:'../.tmp/whole-set-rules.png',fullPage:true})
})

test('旧规则目录外的值仍可见，保存时保留原值',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=[{name:'旧规则',sets:['旧套装名'],slots:['旧部位'],mains:['旧主词条'],required:['暴击率'],any_of:[],minimum_matches:0,minimum_values:{'暴击率':3.2}}]
  let saved=false
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      expect(route.request().postDataJSON().rules).toEqual(native.config.rules);saved=true
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await page.getByRole('button',{name:'展开或收起规则：旧规则',exact:true}).click()
  await expect(page.getByRole('button',{name:'移除旧套装名'})).toBeVisible()
  await expect(page.getByRole('button',{name:'移除旧主词条'})).toBeVisible()
  await expect(page.getByText('此规则还保留了数值门槛',{exact:false})).toBeVisible()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saved).toBe(true)
})

test('副本直接选择、按掉落搜索，筛选列表不改写已有目标',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  const target=native.stage_catalog.stages.find((s:{drops:string})=>s.drops.includes('快枪手'))
  await page.goto('/')
  await nav(page,'崩铁').click()
  await expect(page.getByLabel('关卡名称',{exact:true})).toHaveCount(0)
  await page.getByRole('combobox',{name:'副本类型',exact:true}).selectOption('侵蚀隧洞')
  await page.getByRole('searchbox',{name:'搜索副本',exact:true}).fill('快枪手')
  await expect(page.getByText('参数未保存',{exact:true})).toHaveCount(0)
  await page.getByRole('combobox',{name:'选择副本',exact:true}).selectOption(target.value)
  await expect(page.getByText('已选：侵蚀隧洞',{exact:false})).toContainText(target.name)
  await page.getByRole('combobox',{name:'副本类型',exact:true}).selectOption('凝滞虚影')
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue(target.value)
  await expect(page.getByText('参数未保存',{exact:true})).toBeVisible()
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
  await page.screenshot({path:'../.tmp/stage-picker-desktop.png',fullPage:true})
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
})

test('表单尚未填完时可只读读取关卡，新目录外名称也无需手输',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture'
  native.config.tasks=['power'];native.config.stage='';native.config.rules=[];native.config.auto_battle_confirmed=false
  let reads=0
  await page.route('**/api/native/starrail',route=>route.fulfill({json:native}))
  await page.route('**/api/native/starrail/stage/inspect',async route=>{
    expect(route.request().postDataJSON()).toEqual({game_path:'C:/Fixture/Game.exe',window_title:'Fixture'})
    reads++
    await route.fulfill({json:{stage:{value:'测试之径',name:'测试之径',category:'画面读取',region:'',drops:'目录未收录，未推断掉落内容'},message:'仅读取关卡，未点击挑战、未消耗体力；请核对目标后保存'}})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'读取当前关卡',exact:true}).click()
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue('测试之径')
  await expect(page.getByRole('status')).toContainText('未消耗体力')
  expect(reads).toBe(1)
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
})

test('新配置默认刷当前体力，手动轮数可选，切回自动后无需填写次数',async({page})=>{
  await page.goto('/')
  await nav(page,'崩铁').click()
  const mode=page.getByRole('combobox',{name:'刷本次数',exact:true})
  await expect(mode).toHaveValue('current_power')
  await expect(page.getByRole('spinbutton',{name:'挑战轮数',exact:true})).toHaveCount(0)
  await expect(page.getByText('不使用药品、储备或货币补充体力。',{exact:true})).toBeVisible()
  await mode.selectOption('fixed')
  await page.getByRole('spinbutton',{name:'挑战轮数',exact:true}).fill('3')
  await mode.selectOption('current_power')
  await expect(page.getByRole('spinbutton',{name:'挑战轮数',exact:true})).toHaveCount(0)
  await expect(page.getByRole('button',{name:'开始',exact:true})).toBeDisabled()
  await page.screenshot({path:'../.tmp/current-power-mode.png',fullPage:true})
})


test('密伶之径可按名称、任一掉落套装、区域全类型搜索并点击选择',async({page})=>{
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('combobox',{name:'副本类型',exact:true}).selectOption('凝滞虚影')
  const search=page.getByRole('searchbox',{name:'搜索副本',exact:true})
  const result=page.getByRole('button',{name:'选择密伶之径（生研院）',exact:true})
  for(const keyword of ['密伶','戏梦点星','贪噬禁果','生研院','密伶 生研院']){
    await search.fill(keyword)
    await expect(result).toBeVisible()
  }
  await result.click()
  await expect(page.getByText('已选：侵蚀隧洞 · 密伶之径',{exact:false})).toBeVisible()
  await search.fill('不存在的副本名字')
  await expect(page.getByText(/^没有找到/)).toBeVisible()
  await expect(page.getByText('已选：侵蚀隧洞 · 密伶之径',{exact:false})).toBeVisible()
  await search.fill('伶人')
  await page.screenshot({path:'../.tmp/stage-search.png',fullPage:true})
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
})


test('成功和错误气泡固定可见，任务通知可打开记录且不丢当前规则',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.rules=[{name:'保留我的规则',sets:['戏梦点星的伶人'],slots:[],mains:[],required:['暴击率'],any_of:[],minimum_matches:0,minimum_values:{}}]
  let notifications:unknown[]=[]
  const run={id:'notify-fixture',game:'starrail',profile_name:'通知隔离任务',status:'needs_attention',created_at:new Date().toISOString(),message:'结算页面需要校准',items:[]}
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT')await route.fulfill({status:400,json:{detail:'请检查测试路径'}})
    else await route.fulfill({json:native})
  })
  await page.route('**/api/native/starrail/windows',route=>route.fulfill({json:{windows:[],message:'未找到游戏窗口'}}))
  await page.route('**/api/notifications*',async route=>route.fulfill({json:{items:notifications,cursor:notifications.length?1:0}}))
  await page.route('**/api/runs/notify-fixture',route=>route.fulfill({json:run}))
  await page.route('**/api/runs/notify-fixture/logs',route=>route.fulfill({json:[]}))
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await page.getByRole('button',{name:'展开或收起规则：保留我的规则',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'规则 1 名称'})).toHaveValue('保留我的规则')
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  const error=page.locator('.toast.error')
  await expect(error).toBeVisible()
  await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight))
  await expect(error).toBeInViewport()
  await error.getByRole('button',{name:'关闭通知：操作未完成'}).click()
  notifications=[{seq:1,run_id:run.id,title:'任务需要处理',message:'结算页面需要校准',level:'warning'}]
  const warning=page.locator('.toast.warning')
  await expect(warning).toBeVisible()
  await warning.getByRole('button',{name:'查看任务记录'}).click()
  await expect(page.getByText('通知隔离任务',{exact:true})).toBeVisible()
  await expect(page.getByRole('textbox',{name:'规则 1 名称'})).toHaveValue('保留我的规则')
  await page.screenshot({path:'../.tmp/notification-toasts.png',fullPage:true})
})


test('规则默认折叠、批量展开收起、新规则自动展开且删除不串位',async({page})=>{
  const native=await(await page.request.get('/api/native/starrail')).json()
  native.config.game_path='C:/Fixture/Game.exe';native.config.window_title='Fixture';native.config.tasks=['email']
  native.config.rules=['第一套板子','第二套板子'].map(name=>({name,sets:['戏梦点星的伶人'],slots:[],mains:[],required:['暴击率'],any_of:[],minimum_matches:0,minimum_values:{}}))
  let saved=false
  await page.route('**/api/native/starrail',async route=>{
    if(route.request().method()==='PUT'){
      const rules=route.request().postDataJSON().rules
      expect(rules.map((r:{name:string})=>r.name)).toEqual(['第二套板子','新规则'])
      expect(rules[0]).toEqual(native.config.rules[1]);saved=true
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:starrail'}})
    }else await route.fulfill({json:native})
  })
  await page.goto('/')
  await nav(page,'崩铁').click()
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await expect(page.getByRole('textbox',{name:/规则 .* 名称/})).toHaveCount(0)
  await expect(page.getByRole('button',{name:'展开或收起规则：第一套板子',exact:true})).toHaveAttribute('aria-expanded','false')
  await expect(page.getByText('参数未保存',{exact:true})).toHaveCount(0)
  await page.screenshot({path:'../.tmp/rules-folded.png',fullPage:true})
  await page.getByRole('button',{name:'全部展开',exact:true}).click()
  await expect(page.getByRole('textbox',{name:/规则 .* 名称/})).toHaveCount(2)
  await page.getByRole('button',{name:'全部收起',exact:true}).click()
  await expect(page.getByRole('textbox',{name:/规则 .* 名称/})).toHaveCount(0)
  await expect(page.getByText('参数未保存',{exact:true})).toHaveCount(0)
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  await page.getByRole('textbox',{name:'规则 3 名称',exact:true}).fill('新规则')
  await page.getByRole('button',{name:'必须同时具有的副词条',exact:true}).click()
  await page.getByRole('checkbox',{name:'暴击率',exact:true}).check()
  await page.getByRole('button',{name:'展开或收起规则：第一套板子',exact:true}).click()
  await page.locator('.rule-card').first().getByRole('button',{name:'删除',exact:true}).click()
  await expect(page.getByRole('textbox',{name:'规则 2 名称',exact:true})).toHaveValue('新规则')
  await expect(page.getByRole('button',{name:'展开或收起规则：第二套板子',exact:true})).toHaveAttribute('aria-expanded','false')
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.getByRole('status')).toContainText('配置已保存')
  expect(saved).toBe(true)
})
