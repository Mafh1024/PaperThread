import { computed, reactive, ref, watch, watchEffect } from 'vue'
import { toast } from 'vue-sonner'

export const defaults = {
  文献搜索: 'Mod+K', '上传论文': 'Mod+O', 我的文献: 'Mod+1', 阅读历史: 'Mod+2',
  知识图谱: 'Mod+3', 平台聚合: 'Mod+4', 收放侧栏: 'Mod+B', 切换明暗: 'Mod+Shift+L', 设置: 'Mod+,',
}
export const mac = navigator.platform.startsWith('Mac')
const storageKey = 'paperthread.preferences'
const desktop = window.platformTabs
function load() {
  try {
    return desktop?.loadPreferences?.() || JSON.parse(localStorage.getItem(storageKey)) || {}
  } catch { return {} }
}
const saved = load()
export const prefs = reactive({
  // 旧版的明暗值只来自图谱，不继承到普通页面。
  theme: saved.theme || 'light',
  graphDark: saved.graphDark ?? true,
  online: saved.online ?? true,
  collapsed: saved.collapsed ?? false,
  shortcuts: { ...defaults, ...saved.shortcuts },
  libraryView: 'grid',
  density: saved.density === 'compact' ? 'compact' : 'comfortable',
})
export const graphActive = ref(false)
const media = matchMedia('(prefers-color-scheme: dark)')
const systemDark = ref(media.matches)
const followSystem = e => { systemDark.value = e.matches }
media.addEventListener('change', followSystem)
if (import.meta.hot) import.meta.hot.dispose(() => media.removeEventListener('change', followSystem))
export const dark = computed(() => graphActive.value ? prefs.graphDark :
  prefs.theme === 'system' ? systemDark.value : prefs.theme === 'dark')
export function toggleTheme() {
  if (graphActive.value) prefs.graphDark = !prefs.graphDark
  else prefs.theme = dark.value ? 'light' : 'dark'
}
watchEffect(() => {
  const root = document.documentElement
  root.lang = 'zh-CN'
  root.classList.toggle('graph-mode', graphActive.value)
  root.dataset.theme = dark.value ? 'dark' : 'light'
  root.classList.toggle('dark', dark.value)
})
watch(prefs, () => {
  // 安装包的服务端口会变。桌面用用户目录，浏览器和旧版源码联动用当前站点存储。
  const json = JSON.stringify(prefs)
  try {
    if (desktop?.savePreferences) {
      if (!desktop.savePreferences(JSON.parse(json))) throw Error()
    } else localStorage.setItem(storageKey, json)
  } catch {
    toast.error('无法保存偏好设置')
  }
})

export function shortcutLabel(key) {
  const keys = key.replace('Mod', mac ? '⌘' : 'Ctrl')
  return mac ? keys.replace('Shift', '⇧').replace('Alt', '⌥').replaceAll('+', '') : keys
}
export function shortcutKey(event) {
  if (event.isComposing || event.repeat || !(mac ? event.metaKey : event.ctrlKey)) return ''
  if (mac ? event.ctrlKey : event.metaKey) return ''
  const key = event.code === 'Comma' ? ',' : event.code.replace(/^(Key|Digit)/, '')
  if (!/^[A-Z0-9,]$/.test(key)) return ''
  return ['Mod', event.altKey && 'Alt', event.shiftKey && 'Shift', key].filter(Boolean).join('+')
}
