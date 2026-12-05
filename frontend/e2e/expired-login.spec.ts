import {expect,test} from '@playwright/test'

// The isolated server cannot put an account into needs_login without a real game (only a multi-account run
// does that), so the overview and the account list are answered here, as in pause-for-user.spec.ts.
const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})

async function fixture(page:any){
  const state={expired:[{game:'zzz',id:'a',name:'大号'},{game:'zzz',id:'b',name:'小号'}] as any[]}
  const rows=()=>[{id:'a',name:'大号',uid_tail:'0001',enabled:true,status:state.expired.some(e=>e.id==='a')?'needs_login':'ok',settings:{}},
    {id:'b',name:'小号',uid_tail:'0002',enabled:true,status:state.expired.some(e=>e.id==='b')?'needs_login':'ok',settings:{}}]
  await page.route('**/api/health',(route:any)=>route.fulfill({json:{status:'ok',worker_running:true}}))
  const overview=await(await page.request.get('/api/overview')).json()
  expect(overview.expired_logins).toEqual([])
  await page.route('**/api/overview',(route:any)=>route.fulfill({json:{...overview,queue_hold:null,expired_logins:state.expired}}))
  const native=await(await page.request.get('/api/native/zzz')).json()
  await page.route('**/api/native/zzz',(route:any)=>route.fulfill({json:native}))
  await page.route('**/api/native/zzz/accounts',(route:any)=>route.fulfill({json:{accounts:rows()}}))
  return state
}

test('登录失效的账号在每页顶部提示，去多账号打开该游戏的多账号页，重新保存后提示消失',async({page})=>{
  const state=await fixture(page)
  await page.goto('/')
  const banner=page.locator('.alert.expired-login')
  await expect(banner).toHaveCount(1)
  await expect(banner).toContainText('绝区零「大号、小号」登录失效')
  await expect(banner).toContainText('在游戏里重新登录，再点「保存当前账号」。')
  // Still shown on another game's page and on settings.
  await nav(page,'崩铁').click()
  await expect(banner).toHaveCount(1)
  await page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name:'设置'}).click()
  await expect(banner).toHaveCount(1)

  await banner.getByRole('button',{name:'去多账号'}).click()
  await expect(nav(page,'绝区零')).toHaveClass(/chosen/)
  await expect(page.getByRole('button',{name:'多账号',exact:true})).toHaveClass(/chosen/)
  await expect(page.locator('.account-list li')).toHaveCount(2)
  await expect(page.getByText('登录失效，请重新保存')).toHaveCount(2)

  state.expired=[{game:'zzz',id:'b',name:'小号'}]
  await expect(banner).toContainText('绝区零「小号」登录失效')
  state.expired=[]
  await expect(banner).toHaveCount(0)
})
