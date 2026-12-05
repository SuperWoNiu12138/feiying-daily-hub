import { expect, test } from '@playwright/test'

test.beforeEach(async({page})=>{
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
})

const profile=(game:string,id:string)=>({id,game,name:'我的日常',instance_id:'',timeout_seconds:3600,enabled:true,tasks:[]})
// Runs are only shown for the current local day, so fixtures are anchored to today.
const today=(s:string)=>{const d=new Date();d.setHours(12,0,0,0);return new Date(d.getTime()+(Date.parse(s)-Date.parse('2026-10-24T00:00:00Z'))%86400000).toISOString()}
const run=(id:string,game:string,status:string,at:string,items:any[]=[])=>({id,profile_id:game,profile_name:'我的日常',game,status,created_at:today(at),started_at:today(at),finished_at:null,message:'',items})
const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

async function fixture(page:any,runs:any[]){
  const overview=await(await page.request.get('/api/overview')).json()
  overview.tool={available:true,path:'C:/Fixture/MaaEnd',version:'test',current_instance_id:'maa',
    instances:[{id:'maa',name:'日常',supported:true,controller:'Win32-Front',tasks:[{id:'t',name:'t',label:'日常奖励'}]}],message:'ok'}
  overview.queue_hold=null;overview.runs=runs
  overview.games=[
    {id:'endfield',name:'终末地',short:'终末地',adapter:'MaaEnd',available:true,profiles:[]},
    {id:'starrail',name:'星铁',short:'星铁',adapter:'native',available:true,profiles:[profile('starrail','sr-p')]},
    {id:'zzz',name:'绝区零',short:'绝区零',adapter:'native',available:true,profiles:[profile('zzz','zzz-p')]},
  ]
  await page.route('**/api/overview',(route:any)=>route.fulfill({json:overview}))
  await page.route(/\/api\/runs\/[^/]+\/logs/,(route:any)=>{
    const id=route.request().url().split('/runs/')[1].split('/')[0]
    route.fulfill({json:[{seq:1,timestamp:'2026-10-24T03:00:00Z',level:'info',message:`开始：${id}任务`}]})
  })
  return overview
}

test('打开首页默认就是全部执行页，无需点击',async({page})=>{
  await fixture(page,[])
  await page.goto('/')
  await expect(page.getByRole('heading',{name:'全部执行'})).toBeVisible()
  await expect(nav(page,'全部执行')).toHaveClass(/\bchosen\b/)
})

test('全部执行页按顺序为勾选的游戏各提交一次，未保存配置的游戏不可选',async({page})=>{
  await fixture(page,[])
  const posted:string[]=[]
  await page.route('**/api/runs',async route=>{
    if(route.request().method()!=='POST')return route.fallback()
    posted.push(route.request().postDataJSON().profile_id)
    await route.fulfill({json:{run:null,message:''}})
  })
  await page.goto('/')
  await page.getByRole('button',{name:'全部执行',exact:true}).first().click()
  await expect(page.getByRole('heading',{name:'全部执行'})).toBeVisible()
  await page.getByLabel('执行星铁').uncheck()
  await page.getByRole('button',{name:'全部执行（2 个游戏）'}).click()
  await expect.poll(()=>posted.length).toBe(2)
  expect(posted).toEqual(['endfield:current','zzz-p'])
})

const gameOrder=(page:any)=>page.locator('.all-game strong').allTextContents()
const handle=(page:any,name:string)=>page.getByRole('button',{name:`拖动排序${name}（也可用上下方向键）`})
const DEFAULT_ORDER=['endfield','starrail','zzz']

test('全部执行页拖动排序：立刻变化、刷新后还在，并按新顺序提交',async({page})=>{
  await fixture(page,[])
  const posted:string[]=[]
  await page.route('**/api/runs',async route=>{
    if(route.request().method()!=='POST')return route.fallback()
    posted.push(route.request().postDataJSON().profile_id)
    await route.fulfill({json:{run:null,message:''}})
  })
  try{
    await page.goto('/')
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','星铁','绝区零'])
    // Up: the dragged game lands above the row it is dropped on.
    await handle(page,'绝区零').dragTo(page.locator('.all-game-row').first())
    await expect.poll(()=>gameOrder(page)).toEqual(['绝区零','终末地','星铁'])
    await expect.poll(async()=>(await(await page.request.get('/api/preferences')).json()).run_order).toEqual(['zzz','endfield','starrail'])
    // Down: it lands below.
    await handle(page,'绝区零').dragTo(page.locator('.all-game-row').nth(1))
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','绝区零','星铁'])
    await page.reload()
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','绝区零','星铁'])
    await page.locator('.log-tabs').waitFor()
    await expect(page.locator('.log-tabs button')).toHaveText(['终末地','绝区零','星铁'])
    await page.getByRole('button',{name:'全部执行（3 个游戏）'}).click()
    await expect.poll(()=>posted.length).toBe(3)
    expect(posted).toEqual(['endfield:current','zzz-p','sr-p'])
  }finally{
    await page.request.put('/api/preferences',{data:{run_order:DEFAULT_ORDER}})
  }
})

test('拖动手柄不改变勾选，方向键也能排序',async({page})=>{
  await fixture(page,[])
  try{
    await page.goto('/')
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','星铁','绝区零'])
    await expect(page.getByLabel('执行星铁')).toBeChecked()
    await handle(page,'星铁').click()
    await expect(page.getByLabel('执行星铁')).toBeChecked()
    await handle(page,'星铁').focus()
    await page.keyboard.press('ArrowDown')
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','绝区零','星铁'])
    await expect(handle(page,'星铁')).toBeFocused()
    await page.keyboard.press('ArrowDown')  // already last
    await expect.poll(()=>gameOrder(page)).toEqual(['终末地','绝区零','星铁'])
  }finally{
    await page.request.put('/api/preferences',{data:{run_order:DEFAULT_ORDER}})
  }
})

test('有任务时不能排序，保存失败时恢复原顺序',async({page})=>{
  await fixture(page,[])
  await page.route('**/api/preferences',(route:any)=>route.request().method()==='PUT'
    ?route.fulfill({status:400,json:{detail:'保存失败'}}):route.fallback())
  await page.goto('/')
  await expect.poll(()=>gameOrder(page)).toEqual(['终末地','星铁','绝区零'])
  await handle(page,'绝区零').focus()
  await page.keyboard.press('ArrowUp')
  await expect(page.getByRole('alert').filter({hasText:'保存失败'})).toBeVisible()
  await expect.poll(()=>gameOrder(page)).toEqual(['终末地','星铁','绝区零'])
  await fixture(page,[run('zzz-new','zzz','running','2026-10-24T03:30:00Z')])
  await page.reload()
  await expect(page.locator('.all-game-handle.disabled')).toHaveCount(3)
  await handle(page,'绝区零').dragTo(page.locator('.all-game-row').first())
  await handle(page,'绝区零').focus()
  await page.keyboard.press('ArrowUp')
  await expect.poll(()=>gameOrder(page)).toEqual(['终末地','星铁','绝区零'])
})

test('每个游戏页默认显示该游戏最近一次记录，无需点击，且按游戏分开',async({page})=>{
  await fixture(page,[
    run('zzz-new','zzz','succeeded','2026-10-24T03:30:00Z'),
    run('sr-new','starrail','needs_attention','2026-10-24T03:20:00Z'),
    run('zzz-old','zzz','failed','2026-10-24T02:00:00Z'),
  ])
  await page.goto('/')
  await nav(page,'星铁').click()
  await expect(page.getByText('绯英开始帮你「sr-new任务」啦')).toBeVisible()
  await expect(page.getByText('绯英开始帮你「zzz-new任务」啦')).toHaveCount(0)
  await nav(page,'绝区零').click()
  await expect(page.getByText('绯英开始帮你「zzz-new任务」啦')).toBeVisible()
  await page.getByLabel('历史执行记录').selectOption('zzz-old')
  await expect(page.getByText('绯英开始帮你「zzz-old任务」啦')).toBeVisible()
})

test('右栏记录每天清空：昨天的记录不显示，也不进历史下拉',async({page})=>{
  const old=run('zzz-yesterday','zzz','succeeded','2026-10-24T03:30:00Z')
  old.created_at=new Date(Date.now()-24*3600*1000).toISOString()
  await fixture(page,[old])
  await page.goto('/')
  await nav(page,'绝区零').click()
  await expect(page.getByText('绯英开始帮你「zzz-yesterday任务」啦')).toHaveCount(0)
  await expect(page.locator('.panel-title').filter({hasText:'绯英的日常记录'})).toContainText('未开始')
  await page.getByRole('button',{name:'全部执行',exact:true}).first().click()
  await expect(page.locator('.task-state').filter({hasText:'未开始'}).first()).toBeVisible()
})

test('全部执行页右侧用标签分游戏查看记录',async({page})=>{
  await fixture(page,[run('zzz-new','zzz','succeeded','2026-10-24T03:30:00Z'),run('sr-new','starrail','succeeded','2026-10-24T03:20:00Z')])
  await page.goto('/')
  await page.getByRole('button',{name:'全部执行',exact:true}).first().click()
  await page.locator('.log-tabs').getByRole('button',{name:'星铁'}).click()
  await expect(page.getByText('绯英开始帮你「sr-new任务」啦')).toBeVisible()
  await page.locator('.log-tabs').getByRole('button',{name:'绝区零'}).click()
  await expect(page.getByText('绯英开始帮你「zzz-new任务」啦')).toBeVisible()
})


test('右栏记录很多时固定高度内部滚动，页面不被撑长，并自动跟到最新',async({page})=>{
  await fixture(page,[run('zzz-new','zzz','running','2026-10-24T03:30:00Z')])
  await page.route(/\/api\/runs\/[^/]+\/logs/,(route:any)=>route.fulfill({json:Array.from({length:120},(_,i)=>({seq:i+1,timestamp:'2026-10-24T03:00:00Z',level:'info',message:`第${i+1}条记录`}))}))
  await page.setViewportSize({width:1500,height:900})
  await page.goto('/')
  await nav(page,'绝区零').click()
  const logs=page.locator('.logs')
  await expect(page.getByText('第120条记录')).toBeVisible()
  const metrics=await logs.evaluate((el:HTMLElement)=>({scrollable:el.scrollHeight>el.clientHeight,atBottom:el.scrollHeight-el.scrollTop-el.clientHeight<4}))
  expect(metrics.scrollable).toBe(true)
  expect(metrics.atBottom).toBe(true)
  const panel=await page.locator('.log-panel').boundingBox()
  expect(panel!.height).toBeLessThanOrEqual(900)
  await logs.evaluate((el:HTMLElement)=>{el.scrollTop=0})
  await expect(page.getByText('第1条记录',{exact:true})).toBeVisible()
})


test('切换游戏记录不闪：首次显示骨架，再次切回立即显示缓存且从不出现空闲图',async({page})=>{
  await fixture(page,[run('zzz-new','zzz','succeeded','2026-10-24T03:30:00Z'),run('sr-new','starrail','succeeded','2026-10-24T03:20:00Z')])
  await page.route(/\/api\/runs\/[^/]+\/logs/,async(route:any)=>{
    const id=route.request().url().split('/runs/')[1].split('/')[0]
    await new Promise(r=>setTimeout(r,800))
    await route.fulfill({json:[{seq:1,timestamp:'2026-10-24T03:00:00Z',level:'info',message:`开始：${id}任务`}]})
  })
  await page.goto('/')
  await nav(page,'星铁').click()
  await expect(page.getByLabel('记录加载中')).toBeVisible()
  await expect(page.getByText('好无聊呀')).toHaveCount(0)
  await expect(page.getByText('绯英开始帮你「sr-new任务」啦')).toBeVisible()
  await nav(page,'绝区零').click()
  await expect(page.getByText('绯英开始帮你「zzz-new任务」啦')).toBeVisible()
  await nav(page,'星铁').click()
  // Cached: visible at once, no skeleton, never the idle picture.
  await expect(page.getByText('绯英开始帮你「sr-new任务」啦')).toBeVisible({timeout:300})
  await expect(page.getByLabel('记录加载中')).toHaveCount(0)
  await expect(page.getByText('好无聊呀')).toHaveCount(0)
})


test('页面级滚动条隐藏，切换长短页面时宽度不抖动',async({page})=>{
  await fixture(page,[])
  await page.goto('/')
  const width=()=>page.evaluate(()=>document.documentElement.clientWidth)
  expect(await page.evaluate(()=>getComputedStyle(document.documentElement).scrollbarWidth)).toBe('none')
  const widths=new Set<number>()
  for(const name of ['全部执行','星铁','绝区零','终末地']){
    await page.getByRole('button',{name,exact:true}).first().click()
    await page.waitForTimeout(200)
    widths.add(await width())
  }
  expect(widths.size).toBe(1)
})


test('记录图标：开始/完成用粉色樱花小图标，提示/出错/获得物品用绯英表情，等待行无图标',async({page})=>{
  await fixture(page,[run('zzz-new','zzz','needs_attention','2026-10-24T03:30:00Z')])
  const rows=[['info','开始：每日签到'],['info','等待：绝区零快捷手册'],['success','完成：咖啡'],['warning','游戏未进入可操作画面'],['error','出错了']]
  await page.route(/\/api\/runs\/[^/]+\/logs/,(route:any)=>route.fulfill({json:rows.map(([level,message],i)=>({seq:i+1,timestamp:'2026-10-24T03:00:00Z',level,message}))}))
  await page.goto('/')
  await nav(page,'绝区零').click()
  await expect(page.getByText('绯英帮你搞定了「咖啡」')).toBeVisible()
  const entry=(text:string)=>page.locator('.log-entry',{hasText:text})
  await expect(entry('绯英开始帮你「每日签到」啦').locator('svg.sakura:not(.sakura-deep) .petal')).toHaveCount(5)
  await expect(entry('绯英开始帮你「每日签到」啦').locator('img.log-face')).toHaveCount(0)
  await expect(entry('绯英帮你搞定了「咖啡」').locator('svg.sakura.sakura-deep .petal')).toHaveCount(5)
  await expect(entry('绯英帮你搞定了「咖啡」').locator('img.log-face')).toHaveCount(0)
  await expect(entry('游戏未进入可操作画面').locator('img.log-face')).toHaveCount(1)
  await expect(entry('出错了').locator('img.log-face')).toHaveCount(1)
  await expect(entry('等待：绝区零快捷手册').locator('img.log-face, svg.sakura')).toHaveCount(0)
  const sources=await page.locator('.log-entry img.log-face').evaluateAll((els:any[])=>new Set(els.map(e=>e.getAttribute('src'))).size)
  expect(sources).toBe(2)
})