// Generate a local shortcut. No machine-specific paths go into Git.
import { execFileSync } from 'node:child_process'
import { copyFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { join } from 'node:path'

const run = (cmd, args) => execFileSync(cmd, args, { stdio: 'inherit' })
run('uv', ['venv', '--allow-existing', '--python', '3.13'])
run('uv', ['pip', 'install', '-r', 'requirements.txt', 'pyinstaller==6.22.3'])
const exe = createRequire(import.meta.url)('electron')
const root = process.cwd()
if (process.platform === 'win32') {
  process.env.PT_EXE = exe
  process.env.PT_ROOT = root
  run('powershell.exe', ['-NoProfile', '-Command', `
    $ErrorActionPreference = 'Stop'
    $desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\\PaperThread.lnk")
    $link.TargetPath = $env:PT_EXE
    $link.WorkingDirectory = $env:PT_ROOT
    $link.Arguments = '.'
    $link.IconLocation = (Join-Path $env:PT_ROOT 'desktop/app-icon.ico') + ',0'
    $link.Save()
  `])
} else if (process.platform === 'darwin') {
  const target = join(homedir(), 'Desktop', 'PaperThread.app')
  const quote = s => "'" + s.replaceAll("'", "'\\''") + "'"
  const cmd = 'cd ' + quote(root) + ' && ' + quote(exe) + ' . </dev/null >/tmp/paperthread-' + process.getuid() + '.log 2>&1 &'
  run('osacompile', ['-o', target, '-e', 'do shell script ' + JSON.stringify(cmd)])
  const contents = join(target, 'Contents')
  copyFileSync(join(root, 'desktop', 'app-icon.icns'), join(contents, 'Resources', 'PaperThread.icns'))
  for (const key of ['CFBundleIconFile', 'CFBundleIconName']) {
    run('plutil', ['-replace', key, '-string', 'PaperThread', join(contents, 'Info.plist')])
  }
  run('codesign', ['--force', '--sign', '-', target])
}
