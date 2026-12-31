/**
 * 更新内置 Zotero Reader（web build 官方预构建产物）到 public/zreader。
 *
 * 用法：node scripts/sync-reader.mjs [commitSha]
 * - 不指定 SHA 时固定使用当前仓库已验证的官方提交。
 * - 产物来自 Zotero 官方 CI 上传到公开 S3 的预构建包，无需本地编译 pdf.js。
 * - Zotero Reader 以 AGPL-3.0 开源，COPYING 许可证全文一并复制到 public/zreader/COPYING。
 */
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'

const DEFAULT_SHA = 'bd8fdb86dc88fbce38fc4496195f0b67a6643470'
const sha = process.argv[2] || DEFAULT_SHA
const url = `https://zotero-download.s3.amazonaws.com/ci/reader/${sha}.zip`
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'pt-zreader-'))
const zipPath = path.join(tmpDir, 'reader.zip')

console.log(`Downloading official Zotero Reader web build (${sha})...`)
execFileSync('curl', ['-fL', '--retry', '3', '-o', zipPath, url], { stdio: 'inherit' })

execFileSync(
  'python',
  [
    '-c',
    `import sys, zipfile, pathlib
out = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2]) as z:
    for name in z.namelist():
        if name.startswith('web/'):
            z.extract(name, out)`,
    tmpDir,
    zipPath,
  ],
  { stdio: 'inherit' },
)

const dest = path.resolve('public/zreader')
const hostHtml = path.join(dest, 'host.html')
const savedHost = fs.existsSync(hostHtml) ? fs.readFileSync(hostHtml) : null
fs.rmSync(dest, { recursive: true, force: true })
fs.cpSync(path.join(tmpDir, 'web'), dest, { recursive: true })
if (savedHost) fs.writeFileSync(hostHtml, savedHost)

// 附带 AGPL-3.0 许可证全文
execFileSync('curl', ['-fL', '--retry', '3', '-o', path.join(dest, 'COPYING'),
  `https://raw.githubusercontent.com/zotero/reader/${sha}/COPYING`], { stdio: 'inherit' })

fs.rmSync(tmpDir, { recursive: true, force: true })
console.log(`Synced Zotero Reader web build to ${dest}`)
console.log('已自动保留自维护桥接页 public/zreader/host.html；升级后建议复测批注回调签名。')
