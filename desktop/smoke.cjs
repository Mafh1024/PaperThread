const { _electron } = require('playwright-core')
const { resolve } = require('node:path')
const { mkdtempSync, rmSync } = require('node:fs')
const { tmpdir } = require('node:os')
const assert = require('node:assert/strict')

async function smoke() {
  const profile = mkdtempSync(resolve(tmpdir(), 'paperthread-smoke-'))
  const executablePath = resolve('release/win-unpacked/PaperThread.exe')
  let app
  try {
    app = await _electron.launch({
      executablePath,
      args: ['--user-data-dir=' + profile],
      timeout: 60000,
    })
    const page = await app.firstWindow({ timeout: 60000 })
    page.on('pageerror', error => console.error(error.message))
    page.setDefaultTimeout(20000)
    await page.getByTitle('文献搜索').waitFor()
    await page.getByLabel('搜索论文').waitFor()
    const api = await page.evaluate(async () => {
      const response = await fetch('/api/reading')
      return { status: response.status, body: await response.text() }
    })
    assert.equal(api.status, 200, api.body)
    for (const title of ['我的文献', '阅读历史', '文献搜索']) {
      await page.getByTitle(title).click()
    }
    await page.getByTitle('知识图谱').click()
    await page.locator('.canvas canvas').waitFor()
    await page.locator('.status').waitFor({ state: 'hidden' })
    await page.locator('button.back').click()
    await page.getByLabel('搜索论文').waitFor()
    console.log('Packaged Windows navigation, API and graph passed')
  } finally {
    await app?.close()
    rmSync(profile, { recursive: true, force: true })
  }
}
smoke().catch(error => { console.error(error); process.exitCode = 1 })
