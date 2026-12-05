import {expect,test} from '@playwright/test'

const pixel=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5xkAAAAASUVORK5CYII=','base64')
const nav=(page:any,name:string)=>page.getByRole('navigation',{name:'主菜单'}).getByRole('button',{name,exact:true})
for(const game of ['starrail','zzz'])test(`${game} 副本与套装图标、筛选、选择保存和手机布局`,async({page})=>{
  const native=await(await page.request.get('/api/native/'+game)).json()
  const target=native.stage_catalog.stages.find((s:{category:string})=>s.category===(game==='starrail'?'侵蚀隧洞':'驱动盘'))
  const option=native.catalog.sets.find((s:{value:string})=>s.value===target.icons[0].label)
  native.config={...native.config,game_path:'C:/Fixture/Game.exe',window_title:'Fixture',tasks:['email'],stage:'',rules:[]}
  let saves=0,images=0
  await page.route('https://raw.githubusercontent.com/**',async route=>{
    expect(route.request().headers().referer).toBeUndefined()
    images++
    await route.fulfill({contentType:'image/png',body:pixel})
  })
  await page.route('https://static.nanoka.cc/assets/**',async route=>{
    expect(route.request().headers().referer).toBeUndefined()
    images++
    await route.fulfill({contentType:'image/png',body:pixel})
  })
  await page.route('**/api/health',route=>route.fulfill({json:{status:'ok',worker_running:true}}))
  await page.route('**/api/runs',()=>{throw new Error('Catalog editing must not start tasks')})
  await page.route('**/api/native/'+game,async route=>{
    if(route.request().method()==='PUT'){
      const config=route.request().postDataJSON()
      expect(config.stage).toBe(target.value)
      expect(config.tasks).toEqual(['email'])
      expect(JSON.stringify(config)).not.toContain('https://')
      if(saves===1)expect(config.rules[0].sets).toEqual([option.value])
      native.config=config;saves++
      await route.fulfill({json:{id:'fixture',enabled:true,instance_id:'native:'+game}})
    }else await route.fulfill({json:native})
  })
  async function openGame(){
    await page.goto('/')
    await nav(page,game==='zzz'?'绝区零':'崩铁').click()
    await page.getByRole('button',{name:/^清体力/}).click()
  }
  await openGame()
  await page.getByRole('combobox',{name:'副本类型',exact:true}).selectOption(target.category)
  const list=page.getByLabel('副本图文列表',{exact:true})
  const row=list.getByRole('button',{name:`选择${target.name}（${target.region||target.category}）`,exact:true})
  await expect(row.locator('img')).toHaveCount(2)
  await expect(row.locator('img').first()).toHaveAttribute('referrerpolicy','no-referrer')
  await page.getByRole('searchbox',{name:'搜索副本',exact:true}).fill(target.icons[0].label)
  await expect(row).toBeVisible()
  await row.click()
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue(target.value)
  await expect(page.locator('.stage-chosen img')).toHaveCount(2)
  await expect(page.locator('.stage-chosen img').first()).toHaveJSProperty('naturalWidth',1)
  await page.getByRole('searchbox',{name:'搜索副本',exact:true}).fill('')
  const category=native.stage_catalog.stages.find((s:{category:string})=>s.category!==target.category).category
  await page.getByRole('combobox',{name:'副本类型',exact:true}).selectOption(category)
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue(target.value)
  await expect(page.locator('.stage-chosen')).toContainText(target.name)
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  await openGame()
  await expect(page.getByRole('combobox',{name:'选择副本',exact:true})).toHaveValue(target.value)
  await page.getByRole('button',{name:'装备保留规则',exact:true}).click()
  await page.getByRole('button',{name:'添加规则',exact:true}).click()
  await page.getByRole('button',{name:'套装（留空不限）',exact:true}).click()
  await page.getByRole('searchbox',{name:'搜索套装（留空不限）',exact:true}).fill(option.value)
  const checkbox=page.getByRole('checkbox',{name:option.label,exact:true})
  await expect(checkbox.locator('..').locator('img')).toHaveAttribute('alt',option.value)
  await checkbox.check()
  const chip=page.getByRole('button',{name:'移除'+option.label,exact:true})
  await expect(chip.locator('img')).toHaveAttribute('src',option.icon.url)
  await page.getByRole('button',{name:'套装（留空不限）',exact:true}).click()
  await page.getByRole('button',{name:'保存配置',exact:true}).click()
  await expect(page.locator('.toast.success')).toContainText('配置已保存')
  await page.setViewportSize({width:390,height:844})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true)
  await page.screenshot({path:`../.tmp/${game}-catalog-icons-mobile.png`,fullPage:true})
  expect(saves).toBe(2)
  expect(images).toBeGreaterThan(0)
})

test('图标加载失败可见、不影响名称与选择，切换后恢复',async({page})=>{
  const native=await(await page.request.get('/api/native/zzz')).json()
  const heating=native.stage_catalog.stages.find((s:{name:string})=>s.name==='升温测试')
  const other=native.stage_catalog.stages.find((s:{name:string})=>s.name==='冰结测试')
  native.config={...native.config,stage:heating.value}
  await page.route('**/api/native/zzz',route=>route.fulfill({json:native}))
  await page.route('https://static.nanoka.cc/assets/**',route=>route.request().url()===heating.icons[0].url?
    route.abort('failed'):route.fulfill({contentType:'image/png',body:pixel}))
  await page.route('https://raw.githubusercontent.com/**',route=>route.fulfill({contentType:'image/png',body:pixel}))
  await page.goto('/')
  await nav(page,'绝区零').click()
  await page.getByRole('button',{name:/^清体力/}).click()
  await expect(page.locator('.stage-chosen')).toContainText('加载失败')
  await expect(page.locator('.stage-chosen')).toContainText('升温测试')
  await page.getByRole('searchbox',{name:'搜索副本',exact:true}).fill(other.name)
  await page.getByRole('button',{name:`选择${other.name}（${other.region}）`,exact:true}).click()
  await expect(page.locator('.stage-chosen img')).toHaveAttribute('alt',other.icons[0].label)
  await expect(page.locator('.stage-chosen img')).toHaveJSProperty('naturalWidth',1)
  await expect(page.locator('.stage-chosen')).not.toContainText('加载失败')
})
