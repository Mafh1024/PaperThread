const { _electron } = require('playwright-core')
const { resolve } = require('node:path')
const { mkdtempSync, rmSync } = require('node:fs')
const { tmpdir } = require('node:os')
const assert = require('node:assert/strict')

async function smoke() {
  // 使用临时配置、文件和数据库，源码版验收也不碰开发者的书架。
  const profile = mkdtempSync(resolve(tmpdir(), 'paperthread-smoke-'))
  const source = process.argv.includes('--source')
  const executablePath = source ? undefined : resolve('release/win-unpacked/PaperThread.exe')
  const args = ['--user-data-dir=' + profile]
  if (source) args.push(resolve('.'))
  const mod = process.platform === 'darwin' ? 'Meta' : 'Control'
  let app
  try {
    app = await _electron.launch({
      executablePath, args, timeout: 60000,
      env: {
        ...process.env,
        DATABASE_URL: 'sqlite:///' + resolve(profile, 'test.sqlite').replaceAll('\\', '/'),
        PT_PDF_DIR: resolve(profile, 'pdfs'),
      },
    })
    const page = await app.firstWindow({ timeout: 60000 })
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    page.setDefaultTimeout(20000)
    const rail = name => page.locator('.rail').getByTitle(name, { exact:true }).click()
    const scheme = value => page.locator('html[lang="zh-CN"][data-theme="'+value+'"]').waitFor()
    await page.getByLabel('搜索论文').waitFor()
    await scheme('light')
    assert.equal(await page.locator('.samples button').count(), 4)
    assert.equal(await page.getByText('继续阅读').count(), 0)
    const api = await page.evaluate(async () => {
      const response = await fetch('/api/reading')
      return { status: response.status, body: await response.text() }
    })
    assert.equal(api.status, 200, api.body)
    await rail('我的文献')
    await page.locator('.tiles').waitFor()
    await page.getByTitle('列表', { exact:true }).click()
    await page.locator('table.saved').waitFor()
    await rail('阅读历史')
    await page.getByText('一键清除阅读历史').waitFor()

    await rail('设置')
    await page.locator('.settings').getByRole('button', { name: '编辑', exact: true }).click()
    const shortcut = page.locator('.keys-dialog .keyrow [aria-label="我的文献"]')
    await shortcut.click()
    await page.keyboard.press(mod + '+2')
    await page.getByText('此快捷键已用于「阅读历史」').waitFor()
    await page.keyboard.press(mod + '+Shift+y')
    await page.locator('.keys-dialog').getByRole('button', { name:'完成', exact:true }).click()
    await page.locator('.settings').getByRole('button', { name:'完成', exact:true }).click()
    await page.reload()
    await page.getByLabel('搜索论文').waitFor()
    await page.keyboard.press(mod + '+Shift+y')
    await page.locator('.tiles').waitFor()
    await page.getByTitle('列表', { exact:true }).click()
    await page.locator('table.saved').waitFor()
    await page.getByTitle('图标视图', { exact:true }).click()
    await page.locator('.tiles').waitFor()
    await rail('文献搜索')
    await rail('知识图谱')
    await scheme('dark')
    await page.locator('.canvas canvas').waitFor()
    await page.locator('.status').waitFor({ state: 'hidden' })
    await page.locator('button.back').click()
    await scheme('light')
    await page.getByLabel('搜索论文').waitFor()
    assert.deepEqual(errors, [])
    console.log('桌面导航、书架视图、快捷键保存、中文界面、接口与图谱明暗切换通过')
  } finally {
    await app?.close()
    rmSync(profile, { recursive:true, force:true })
  }
}
smoke().catch(error => { console.error(error); process.exitCode = 1 })
