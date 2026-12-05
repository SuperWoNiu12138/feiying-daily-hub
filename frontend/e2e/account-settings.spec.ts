import {expect,test} from '@playwright/test'

const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})
const row=(id:string,name:string,settings:object={})=>({id,name,uid_tail:'0001',enabled:true,status:'ok',settings})

async function open(page:any,accounts:any[]){
  const native=await(await page.request.get('/api/native/zzz')).json()
  native.config={...native.config,game_path:'C:/Fixture/ZenlessZoneZero.exe',window_title:'Fixture',tasks:['email','daily'],coffee:'默认饮品',allow_coffee_purchase:false}
  native.profile={id:'fixture-zzz',enabled:true,instance_id:'native:zzz'}
  const state={rows:accounts,account:[] as any[],game:[] as any[]}
  await page.route('**/api/health',(route:any)=>route.fulfill({json:{status:'ok',worker_running:true}}))
  await page.route('**/api/native/zzz',async(route:any)=>{
    if(route.request().method()==='PUT'){state.game.push(route.request().postDataJSON());await route.fulfill({json:native.profile})}
    else await route.fulfill({json:native})
  })
  await page.route('**/api/native/zzz/accounts',(route:any)=>route.fulfill({json:{accounts:state.rows}}))
  await page.route(/\/api\/native\/zzz\/accounts\/[^/]+\/settings$/,async(route:any)=>{
    const body=route.request().postDataJSON()
    state.account.push(body)
    const id=route.request().url().split('/').at(-2)
    state.rows=state.rows.map((r:any)=>r.id===id?{...r,settings:body}:r)
    await route.fulfill({json:{accounts:state.rows}})
  })
  await page.goto('/')
  await nav(page,'绝区零').click()
  return state
}

test('没有保存账号时不显示账号切换',async({page})=>{
  await open(page,[])
  await expect(page.getByLabel('启用领取邮件')).toBeVisible()
  await expect(page.getByLabel('正在设置')).toHaveCount(0)
  await expect(page.getByLabel('这个账号单独设置任务勾选')).toHaveCount(0)
})

test('账号跟随默认时只读，勾选单独设置后保存到账号，不改默认配置',async({page})=>{
  const state=await open(page,[row('a','大号'),row('b','小号')])
  const email=page.getByLabel('启用领取邮件')
  await expect(page.getByLabel('正在设置')).toHaveValue('')
  await expect(email).toBeEnabled()

  await page.getByLabel('正在设置').selectOption('b')
  await expect(email).toBeChecked()
  await expect(email).toBeDisabled()
  await page.getByLabel('这个账号单独设置任务勾选').check()
  await expect(email).toBeEnabled()
  await email.uncheck()
  await page.getByLabel('启用活跃度奖励').uncheck()
  await page.getByLabel('启用丽都周纪').check()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  expect(state.account.at(-1)).toEqual({tasks:{tasks:['weekly']}})
  expect(state.game).toEqual([])
  // Back on the default the game's own ticks show; the account keeps its own.
  await page.getByLabel('正在设置').selectOption('')
  await expect(email).toBeChecked()
  await expect(page.getByLabel('启用丽都周纪')).not.toBeChecked()
  await page.getByLabel('正在设置').selectOption('b')
  await expect(page.getByLabel('这个账号单独设置任务勾选')).toBeChecked()
  await expect(page.getByLabel('启用丽都周纪')).toBeChecked()
  await expect(email).not.toBeChecked()
})

test('每一组单独决定：饮品单独设置，取消后恢复默认值并跟随',async({page})=>{
  const state=await open(page,[row('a','大号',{coffee:{coffee:'账号饮品',allow_coffee_purchase:true}})])
  await page.getByRole('button',{name:'咖啡',exact:true}).click()
  await page.getByLabel('正在设置').selectOption('a')
  const buy=page.getByLabel('允许购买此饮品并承担对应花费')
  const own=page.getByLabel('这个账号单独设置饮品')
  await expect(own).toBeChecked()
  await expect(buy).toBeChecked()
  await expect(buy).toBeEnabled()
  await own.uncheck()
  await expect(buy).not.toBeChecked()
  await expect(buy).toBeDisabled()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  expect(state.account.at(-1)).toEqual({})
})

test('选中账号时隐藏单项执行，共用设置只读',async({page})=>{
  await open(page,[row('a','大号')])
  await page.getByRole('button',{name:'领取邮件',exact:true}).click()
  await expect(page.getByRole('button',{name:'执行此项'})).toBeVisible()
  await page.getByLabel('正在设置').selectOption('a')
  await expect(page.getByRole('button',{name:'执行此项'})).toHaveCount(0)
  await page.getByRole('button',{name:'游戏与窗口',exact:true}).click()
  await expect(page.getByText('所有账号共用，在「默认」下修改。')).toBeVisible()
  await expect(page.getByLabel('配置名称')).toBeDisabled()
  await page.getByLabel('正在设置').selectOption('')
  await expect(page.getByLabel('配置名称')).toBeEnabled()
})

test('未保存时切换账号要确认，取消后留在原来的账号',async({page})=>{
  await open(page,[row('a','大号'),row('b','小号')])
  await page.getByLabel('正在设置').selectOption('a')
  await page.getByLabel('这个账号单独设置任务勾选').check()
  page.once('dialog',(dialog:any)=>dialog.dismiss())
  await page.getByLabel('正在设置').selectOption('b')
  await expect(page.getByLabel('正在设置')).toHaveValue('a')
  await expect(page.getByLabel('这个账号单独设置任务勾选')).toBeChecked()
})

test('多账号列表拖动手柄排序并保存',async({page})=>{
  const state=await open(page,[row('a','大号'),row('b','小号'),row('c','三号')])
  const saved:string[][]=[]
  await page.route('**/api/native/zzz/accounts',async(route:any)=>{
    if(route.request().method()==='PUT'){
      const ids=route.request().postDataJSON().map((r:any)=>r.id)
      saved.push(ids)
      state.rows=ids.map((id:string)=>state.rows.find((r:any)=>r.id===id))
    }
    await route.fulfill({json:{accounts:state.rows}})
  })
  await page.getByRole('button',{name:'多账号',exact:true}).click()
  const rows=page.locator('.account-list li')
  await expect(rows).toHaveCount(3)
  await rows.nth(2).locator('.handle').dragTo(rows.first())
  await expect.poll(()=>saved).toEqual([['c','a','b']])
  await expect(page.getByLabel('备注名').nth(1)).toHaveValue('三号')
})
