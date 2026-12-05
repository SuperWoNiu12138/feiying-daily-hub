import { expect, test } from '@playwright/test'

const today=()=>{const d=new Date();d.setHours(12,0,0,0);return d.toISOString()}
const items=(shop:string,extra:any={})=>[
  {id:'signin',name:'signin',label:'每日签到',status:'succeeded'},
  {id:'shop',name:'shop',label:'录像店经营',status:shop,...extra},
  {id:'email',name:'email',label:'领取邮件',status:'pending'}]
const run=(shopItem:any[])=>({id:'r-wait',profile_id:'zzz-p',profile_name:'我的日常',game:'zzz',status:'running',
  created_at:today(),started_at:today(),finished_at:null,message:'等你处理：录像店经营：录像店经营页无法确认',items:shopItem})

async function fixture(page:any,runs:any[]){
  await page.route('**/api/health',(route:any)=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const overview=await(await page.request.get('/api/overview')).json()
  overview.queue_hold=null;overview.runs=runs
  overview.games=[
    {id:'endfield',name:'终末地',short:'终末地',adapter:'MaaEnd',available:true,profiles:[]},
    {id:'starrail',name:'星铁',short:'星铁',adapter:'native',available:true,profiles:[]},
    {id:'zzz',name:'绝区零',short:'绝区零',adapter:'native',available:true,profiles:[]},
  ]
  await page.route('**/api/overview',(route:any)=>route.fulfill({json:overview}))
  await page.route(/\/api\/runs\/[^/]+\/logs/,(route:any)=>route.fulfill({json:[]}))
  await page.route(/\/api\/runs\/r-wait$/,(route:any)=>route.fulfill({json:runs[0]}))
}

for(const [button,action] of [['处理好了，继续','continue'],['跳过此项','skip'],['停止任务','stop']] as const){
  test(`暂停等你处理时提示原因，点「${button}」只回应这一项`,async({page})=>{
    const waiting=run(items('waiting_user',{reason:'录像店经营页无法确认'}))
    await fixture(page,[waiting])
    const posted:any[]=[]
    await page.route('**/api/runs/r-wait/resolve',async(route:any)=>{
      posted.push(route.request().postDataJSON())
      await route.fulfill({json:{...waiting,items:items('waiting_user',{reason:'录像店经营页无法确认',decision:action})}})
    })
    await page.goto('/')
    const banner=page.getByRole('alert').filter({hasText:'绯英卡住啦'})
    await expect(banner).toContainText('录像店经营')
    await expect(banner).toContainText('录像店经营页无法确认')
    await expect(page.getByText('绯英在等你处理，现在可以放心操作游戏')).toBeVisible()
    await banner.getByRole('button',{name:button}).click()
    await expect.poll(()=>posted).toEqual([{item_id:'shop',action}])
  })
}

test('没有暂停的项目时不显示处理提示',async({page})=>{
  await fixture(page,[run(items('running'))])
  await page.goto('/')
  await expect(page.getByText('绯英正在帮你打游戏，先别抢鼠标哦')).toBeVisible()
  await expect(page.getByText('绯英卡住啦')).toHaveCount(0)
})

test('全部执行时后面排队的游戏不会挡住正在暂停的那个，停止也只停它',async({page})=>{
  const waiting={...run(items('waiting_user',{reason:'游戏需要登录或确认协议'})),created_at:'2026-10-28T01:18:58.194Z'}
  const queued={...run(items('pending')),id:'r-queued',game:'starrail',status:'queued',started_at:null,
    created_at:'2026-10-28T01:18:58.206Z',message:'已加入队列'}
  await fixture(page,[queued,waiting])  // newest first, exactly as the overview lists them
  const posted:string[]=[]
  await page.route(/\/api\/runs\/[^/]+\/cancel$/,async(route:any)=>{posted.push(route.request().url());await route.fulfill({json:waiting})})
  await page.goto('/')
  await expect(page.getByRole('alert').filter({hasText:'绯英卡住啦'})).toContainText('游戏需要登录或确认协议')
  await expect(page.getByRole('contentinfo')).toContainText('执行中')
  await page.getByRole('contentinfo').getByRole('button',{name:'停止'}).click()
  await expect.poll(()=>posted).toEqual([expect.stringContaining('/api/runs/r-wait/cancel')])
})
