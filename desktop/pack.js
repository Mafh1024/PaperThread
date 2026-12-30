import { execFileSync } from 'node:child_process'

const python = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
execFileSync(python, ['-m', 'PyInstaller', '--noconfirm', '--paths', '.',
  '--clean', '--distpath', 'build/bin', '--specpath', 'build', '--name', 'service',
  'desktop/server.py'], { stdio: 'inherit' })
