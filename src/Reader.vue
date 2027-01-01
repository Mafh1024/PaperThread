<script setup>
import { nextTick, computed, defineAsyncComponent, onBeforeUnmount, ref, shallowRef, watch, watchEffect } from 'vue'
import { computePosition, flip, offset, shift } from '@floating-ui/dom'
import { motion, useReducedMotion } from 'motion-v'
import { Toaster, toast } from 'vue-sonner'
import { prefs, graphActive as view, dark, toggleTheme, shortcutKey, shortcutLabel } from './preferences'
import { notice } from './labels'
import Settings from './Settings.vue'
import CommandPalette from './CommandPalette.vue'
import Discovery from './Discovery.vue'
import NumberFlow from '@number-flow/vue'
import {
  LibraryBig, History, Globe, Copy, Settings as SettingsIcon, Moon, Sun, X, UploadCloud,
  Search,
  Plus,
  ArrowLeft,
  SlidersHorizontal,
  Network,
  Download,
  LoaderCircle,
  ExternalLink,
  BookOpen,
  PanelRight,
  Sparkles,
  Calendar,
  BookMarked,
  Quote,
} from '@lucide/vue'
import ChatPanel from './ChatPanel.vue'
import Platforms from './Platforms.vue'
import Results from './Results.vue'
import ShelfView from './ShelfView.vue'
import { intents } from './graph'
import Mark from './Mark.vue'
const Graph = defineAsyncComponent(() => import('./App.vue'))

const reduce = useReducedMotion()
/* 根据后台消息映射右下角任务卡片的阶段指示点（affectUI 运行态范式） */
const taskSteps = ['提交', '解析', '书目', '就绪']
const taskStep = computed(() => {
  const m = message.value || ''
  if (/贡献|完成|就绪|分析/.test(m)) return 3
  if (/书目|引用|补全|检索|摘要|匹配/.test(m)) return 2
  if (/解析|提取|读取|排队|队列|打开/.test(m)) return 1
  return 0
})
const icons = { '上传论文': Plus, 我的文献: LibraryBig, 阅读历史: History, 文献搜索: Search, 知识图谱: Network, 平台聚合: Globe }
/* 侧栏入口各自对应一个 Radix 色相，增强视觉区分度 */
const hues = { '上传论文': 'indigo', 我的文献: 'violet', 阅读历史: 'amber', 文献搜索: 'cyan', 知识图谱: 'pink', 平台聚合: 'teal' }
const hueStyle = (name) => {
  const h = hues[name] || 'indigo'
  return { '--h3': `var(--${h}-3)`, '--h4': `var(--${h}-4)`, '--h9': `var(--${h}-9)`, '--h11': `var(--${h}-11)` }
}
const savedRail = window.platformTabs?.loadRail?.() || JSON.parse(localStorage.getItem('rail') || '[]')
const rail = ref([...new Set([...savedRail.map(name => name==='上传 PDF'?'上传论文':name), ...Object.keys(icons)])].filter(name => icons[name]))
let dragging
function moveButton(name) {
  if (!dragging || dragging === name) return
  const index = rail.value.indexOf(name)
  rail.value.splice(rail.value.indexOf(dragging), 1)
  rail.value.splice(index, 0, dragging)
  if (window.platformTabs?.saveRail) window.platformTabs.saveRail([...rail.value])
  else localStorage.setItem('rail', JSON.stringify(rail.value))
}
function fromGraph(id) {
  back()
  if (dataset.value && id===dataset.value.center) return
  const ref = paper.value?.refs.find(x=>x.node===id)
  if (ref) return explore(ref)
  if (/^W\d+$/.test(id)) {
    if (paper.value) return explore({openalex:id})
    navigate('文献搜索')
    openResult(id)
  }
}
function choose(name) {
  if (name === '上传论文') return pickPdf()
  if (name === '知识图谱') {
    if (!view.value && (!paper.value || ready.value)) openGraph(!paper.value)
    return
  }
  if (view.value) back()
  navigate(name)
}
const settings = ref(), discovery = ref(), palette = ref()
const dropping = ref(false)
// 侧栏折叠后悬停图标立即显示名称浮层，避免原生 title 延迟或被裁剪。
const railTip = ref(null)
function showRailTip(event, text) {
  if (!prefs.collapsed && innerWidth > 850) return
  const rect = event.currentTarget.getBoundingClientRect()
  railTip.value = { text, top: rect.top + rect.height / 2, left: rect.right + 10 }
}
function hideRailTip() {
  railTip.value = null
}
watch(() => prefs.collapsed, hideRailTip)
function onShortcut(event) {
  if (event.defaultPrevented) return
  const openDialog = document.querySelector('dialog[open]')
  if (openDialog && !palette.value?.isOpen()) return
  const key = shortcutKey(event)
  if (!key) return
  const name = Object.keys(prefs.shortcuts).find(name => prefs.shortcuts[name] === key)
  if (!name) return
  event.preventDefault()
  if (name === '文献搜索') {
    palette.value?.open()
    return
  }
  if (palette.value?.isOpen()) palette.value.close()
  if (name === '设置') settings.value.open()
  else if (name === '收放侧栏') prefs.collapsed = !prefs.collapsed
  else if (name === '切换明暗') toggleTheme()
  else choose(name)
}
window.addEventListener('keydown', onShortcut)
onBeforeUnmount(() => window.removeEventListener('keydown', onShortcut))

// 外部文件才接管拖放；分组、导航排序和对话附件各自处理。
function dragOver(event) {
  if (event.dataTransfer.types.includes('Files') && !busy.value) {
    event.preventDefault()
    dropping.value = true
  }
}
function dropFiles(event) {
  dropping.value = false
  if (!event.dataTransfer.files.length) return
  upload([...event.dataTransfer.files])
}
const shelfPanel = ref(), pdfFrame = ref(), chatPanel = ref(), initialPage = ref(0)
let resultScroll = 0
function pickPdf() {
  picker.value.click()
}
const uploading = ref(false), cancelled = ref(false)
let activeUpload
function cancelUpload() {
  cancelled.value = true
  activeUpload?.abort()
}
const visited = ref(false)
const shelf = ref('文献搜索')
const ready = ref(false)
let openingTask = Promise.resolve()
async function navigate(name) {
  pdfOpen.value = false
  clearReport()
  shelf.value = name
  if (name === '平台聚合') visited.value = true
  window.scrollTo(0, 0)
  if (name === '我的文献' || name === '阅读历史') {
    await openingTask
    await nextTick()
    shelfPanel.value?.load()
  }
}
async function openResult(id) {
  resultScroll = window.scrollY
  query.value = id
  await submit()
}
function jumpToPage(page) {
  pdfFrame.value?.contentWindow.postMessage({type:'pt-go-page', page}, location.origin)
}
const copied = ref(false)
async function copyCitation() {
  const x = paper.value
  const citation = [x.authors?.join(', '), x.title, x.venue, x.date || x.year,
    x.doi ? 'https://doi.org/'+x.doi : hasExternalPage.value ? referenceUrl(x) : ''].filter(Boolean).join('. ')
  try {
    await navigator.clipboard.writeText(citation)
    copied.value = true
    setTimeout(()=>copied.value=false,1800)
  } catch { error.value = '无法写入剪贴板' }
}
const dataset = shallowRef(),
  picker = ref(),
  searchOptions = ref(),
  job = ref('')
const query = ref(''),
  links = ref(''),
  busy = ref(false),
  error = ref(''),
  message = ref('')
const results = shallowRef(),
  paper = shallowRef(),
  percent = ref(null)
const trail = ref([]),
  saving = ref(false),
  refsShown = ref(10)
const pdfOpen = ref(false), chatOpen = ref(true), chatWidth = ref(340), pdfBackBtn = ref()
let pdfTrigger = null
const narrowReader = matchMedia('(max-width:620px)')
const fitChat = e => { if (e.matches) chatOpen.value = false }
narrowReader.addEventListener('change',fitChat)
onBeforeUnmount(() => narrowReader.removeEventListener('change',fitChat))
const activeSection = computed(() => view.value ? '知识图谱' : shelf.value)
const pageTitle = computed(() => view.value ? '知识图谱' : pdfOpen.value ? '原文阅读' : paper.value ? '论文详情' : results.value ? '检索结果' : shelf.value)
watchEffect(() => { document.title = 'PaperThread · ' + pageTitle.value })

function resizeChat(e) {
  if (e.currentTarget.hasPointerCapture(e.pointerId))
    chatWidth.value = Math.max(250, Math.min(innerWidth * 0.46, innerWidth - e.clientX))
}
const hasPdf = computed(() =>
  !!(paper.value?.has_local_pdf || paper.value?.pdf),
)
const pdfFrameUrl = computed(() =>
  job.value ? '/zreader/host.html?' + new URLSearchParams({
    job:job.value, page:initialPage.value,
  }) : '',
)
const pdfDownloadUrl = computed(() => '/api/pdf/' + job.value + '?download=true')
const hasExternalPage = computed(() =>
  !!(
    paper.value?.doi ||
    paper.value?.arxiv ||
    paper.value?.openalex ||
    paper.value?.s2 ||
    paper.value?.urls?.some((u) => /^https?:/.test(u))
  ),
)
function openPdf(page=0) {
  initialPage.value = page
  if (!hasPdf.value) {
    error.value = '当前来源未提供可直接阅读的原文'
    return
  }
  pdfTrigger = document.activeElement
  chatOpen.value = !narrowReader.matches
  pdfOpen.value = true
  nextTick(() => pdfBackBtn.value?.focus?.())
}
function closePdf() {
  if (!pdfOpen.value) return
  pdfOpen.value = false
  const target = pdfTrigger
  pdfTrigger = null
  nextTick(() => target?.focus?.())
}
function readerTheme() {
  pdfFrame.value?.contentWindow.postMessage({type:'pt-theme', dark:dark.value},location.origin)
}
watch(dark, readerTheme)
function onPdfMessage(e) {
  if (e.origin !== location.origin || e.source !== pdfFrame.value?.contentWindow) return
  if (e.data?.type === 'pt-reader-close') closePdf()
  else if (e.data?.type === 'pt-reader-activity') bumpActive()
  else if (e.data?.type === 'pt-quote') {
    chatOpen.value = true
    nextTick(() => chatPanel.value?.quote(e.data.quotes))
  }
}
window.addEventListener('message', onPdfMessage)
onBeforeUnmount(() => window.removeEventListener('message', onPdfMessage))
watch(job, () => {
  pdfOpen.value = false
  refsShown.value = 10
  closeExplain()
})
function uses(x) {
  return Object.keys(intents)
    .map((name) => ({
      name,
      count: x.contexts.filter((h) => h.intent === name).length,
    }))
    .filter((x) => x.count)
    .sort((a, b) => b.count - a.count)
}
const explainBox = ref(), explainState = ref(null)
let explainAbort = null
function closeExplain() {
  explainAbort?.abort()
  explainAbort = null
  explainState.value = null
}
function onOutsideExplain(e) {
  if (!explainState.value) return
  if (explainBox.value?.contains(e.target)) return
  if (e.target.closest?.('.explain-chip')) return
  closeExplain()
}
function onExplainEsc(e) {
  if (e.key === 'Escape' && explainState.value) {
    e.stopPropagation()
    closeExplain()
  }
}
window.addEventListener('pointerdown', onOutsideExplain)
window.addEventListener('keydown', onExplainEsc)
onBeforeUnmount(() => {
  explainAbort?.abort()
  window.removeEventListener('pointerdown', onOutsideExplain)
  window.removeEventListener('keydown', onExplainEsc)
})
async function askEntity(kind, text, event) {
  const clean = (text || '').trim()
  if (!clean || !job.value) return
  const anchor = event.currentTarget
  if (explainState.value?.kind === kind && explainState.value?.text === clean) {
    closeExplain()
    return
  }
  explainAbort?.abort()
  const controller = new AbortController()
  explainAbort = controller
  explainState.value = { kind, text: clean, content: '', loading: true, error: '' }
  await nextTick()
  if (explainBox.value && anchor) {
    const { x, y } = await computePosition(anchor, explainBox.value, {
      strategy: 'fixed', placement: 'bottom-start',
      middleware: [offset(8), flip({ padding: 12 }), shift({ padding: 12 })],
    })
    Object.assign(explainBox.value.style, { left: x + 'px', top: y + 'px' })
  }
  try {
    const res = await fetch('/api/explain/' + job.value, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, text: clean }),
      signal: controller.signal,
    })
    if (!res.ok) {
      const data = await res.json().catch(() => ({}))
      throw Error(typeof data.detail === 'string' ? data.detail : 'AI 解释暂时不可用')
    }
    const reader = res.body?.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (reader) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const blocks = buffer.split('\n\n')
      buffer = blocks.pop() || ''
      for (const block of blocks) {
        for (const line of block.split('\n')) {
          if (!line.startsWith('data:')) continue
          const raw = line.slice(5).trim()
          if (raw === '[DONE]') continue
          const payload = JSON.parse(raw)
          if (payload.error) throw Error(payload.error)
          if (payload.delta && explainState.value) {
            explainState.value.content += payload.delta
          }
        }
      }
    }
    if (explainState.value && !explainState.value.content) {
      explainState.value.error = '暂未获取到解释内容'
    }
  } catch (e) {
    if (e.name !== 'AbortError' && explainState.value) {
      explainState.value.error = notice(e.message)
    }
  } finally {
    if (explainAbort === controller) {
      explainAbort = null
      if (explainState.value) explainState.value.loading = false
    }
  }
}
async function collect() {
  if (!paper.value || saving.value) return
  const id = job.value
  const prevSaved = !!paper.value.saved
  const nextSaved = !prevSaved
  saving.value = true
  error.value = ''
  // 乐观更新收藏状态，失败时回滚。
  paper.value = { ...paper.value, saved: nextSaved }
  try {
    const response = await fetch('/api/collection/' + id + '?saved=' + nextSaved, {
      method: 'PUT',
    })
    if (!response.ok) throw Error()
    const data = await response.json()
    if (job.value === id) paper.value = { ...paper.value, saved: data.saved }
  } catch {
    if (job.value === id && paper.value) paper.value = { ...paper.value, saved: prevSaved }
    toast.error('收藏更新失败，请重试')
  } finally {
    saving.value = false
  }
}
const later = ref([]), loadingLater = ref(false), laterError = ref(''), laterPage = ref(0), laterMore = ref(false)
async function follow(append = false) {
  const id = job.value
  const nextPage = append ? laterPage.value + 1 : 1
  loadingLater.value = true
  laterError.value = ''
  try {
    const r = await fetch('/api/followups/' + id + '?page=' + nextPage)
    const data = await r.json()
    if (!r.ok) throw Error(data.detail)
    if (job.value === id) {
      later.value = append ? [...later.value, ...data.items] : data.items
      laterPage.value = nextPage
      laterMore.value = !!data.more
    }
  } catch (e) {
    if (job.value === id) laterError.value = e.message
  } finally {
    if (job.value === id) loadingLater.value = false
  }
}
async function explore(x) {
  if (busy.value) return
  const from = job.value
  trail.value.push({
    id: from,
    scroll: window.scrollY,
  })
  query.value = x.openalex || x.doi || x.arxiv || x.title
  await submit()
  if (job.value === from && trail.value.length) trail.value.pop()
}
async function goBack() {
  if (trail.value.length) {
    const previous = trail.value.pop()
    await loadJob(previous.id)
    if (job.value !== previous.id) return
    requestAnimationFrame(() => {
      window.scrollTo(0, previous.scroll)
    })
    return
  }
  if (paper.value && results.value) {
    await flushReadingTime()
    job.value = ''
    paper.value = null
    error.value = ''
    history.replaceState(null,'','?q='+encodeURIComponent(results.value.query)+(mode.value==='topic'?'&topic=true':''))
    await nextTick()
    window.scrollTo(0,resultScroll)
    return
  }
  if (shelf.value !== '文献搜索') {
    await flushReadingTime()
    navigate(shelf.value)
    await shelfPanel.value?.load()
    return
  }
  clearReport()
}
function referenceUrl(x) {
  if (x.arxiv && x.doi?.startsWith('10.48550/'))
    return 'https://arxiv.org/abs/' + x.arxiv
  if (x.doi) return 'https://doi.org/' + x.doi
  if (x.arxiv) return 'https://arxiv.org/abs/' + x.arxiv
  if (x.openalex) return 'https://openalex.org/' + x.openalex
  if (x.s2) return 'https://www.semanticscholar.org/paper/' + x.s2
  return (
    x.urls?.find((u) => /^https?:/.test(u)) ||
    'https://scholar.google.com/scholar?q=' + encodeURIComponent(x.title)
  )
}
const mode = ref(
  new URLSearchParams(location.search).get('topic') ? 'topic' : 'auto',
)
async function search(text) {
  if (!text.trim() || busy.value) return
  busy.value = true
  message.value = '正在检索相关论文'
  error.value = ''
  query.value = text.trim()
  try {
    if (mode.value === 'title') {
      busy.value = false
      await submit()
      return
    }
    const params =
      '?q=' +
      encodeURIComponent(text) +
      (mode.value === 'topic' ? '&topic=true' : '')
    const response = await fetch('/api/search' + params)
    if (!response.ok) throw Error('检索失败，请检查后端服务')
    const data = await response.json()
    if (data.direct) {
      query.value = data.direct
      busy.value = false
      await submit()
      return
    }
    results.value = data
    history.replaceState(null, '', params)
    window.scrollTo(0, 0)
  } catch (e) {
    error.value = notice(e.message)
  } finally {
    busy.value = false
  }
}
function sendFile(body) {
  return new Promise((resolve, reject) => {
    const req = new XMLHttpRequest()
    activeUpload = req
    req.onabort = () => reject(Error('已取消上传'))
    req.open('POST', '/api/jobs')
    req.responseType = 'json'
    percent.value = 0
    req.upload.onprogress = (e) => {
      if (e.lengthComputable)
        percent.value = Math.round((100 * e.loaded) / e.total)
    }
    req.onload = () => {
      if (req.status === 202) resolve(req.response)
      else if (req.status === 503) resolve(null)
      else reject(Error(req.response?.detail || '上传失败，请检查论文文件'))
    }
    req.onerror = () => reject(Error('服务连接失败，请重试'))
    req.send(body)
  })
}
async function api(url, options) {
  const res = await fetch('/api/jobs' + url, options)
  if (res.status === 500 || res.status === 502)
    throw Error('请检查后端服务是否已启动')
  const data = await res.json()
  if (!res.ok)
    throw Error(
      typeof data.detail === 'string' ? data.detail : '请检查文件与输入内容',
    )
  return data
}
function back() {
  view.value = false
}
function clearReport() {
  pdfOpen.value = false
  trail.value = []
  job.value = ''
  ready.value = false
  busy.value = false
  history.replaceState(null, '', location.pathname)
  results.value = paper.value = null
  query.value = links.value = error.value = ''
}
async function loadJob(id, resume = false) {
  laterError.value = ''
  later.value = []
  laterPage.value = 0
  laterMore.value = false
  loadingLater.value = false
  refsShown.value = 10
  job.value = id
  history.replaceState(null, '', '?job=' + id)
  busy.value = true
  ready.value = false
  paper.value = null
  error.value = ''
  try {
    let previous,
      openedSent = false
    while (job.value === id) {
      const state = await api('/' + id)
      if (job.value !== id) return
      message.value = notice(state.message || '正在打开论文')
      const finished = ['done', 'partial'].includes(state.status)
      if (!paper.value || finished || previous !== state.message) {
        const response = await fetch('/api/paper/' + id)
        if (response.ok) {
          const data = await response.json()
          if (job.value !== id) return
          if (!paper.value) window.scrollTo(0, 0)
          paper.value = data
          busy.value = false
          if (!openedSent) {
            openedSent = true
            if (resume && hasPdf.value) openPdf()
            openingTask = fetch('/api/reading/' + id + '/open', { method: 'POST' }).catch(() => {})
          }
        } else if (response.status !== 409 || finished) throw Error('题录读取失败')
        previous = state.message
      }
      if (job.value !== id) return
      if (state.status === 'failed') throw Error(message.value)
      if (finished) {
        ready.value = true
        message.value = ''
        if (paper.value.online && (paper.value.openalex || paper.value.doi)) follow()
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 800))
    }
  } catch (e) {
    if (job.value === id) {
      error.value = notice(e.message)
      message.value = ''
    }
  } finally {
    if (job.value === id) busy.value = false
  }
}
/* ---- 有效阅读时长自动统计（驱动「阅读进度」自动估算） ---- */
let lastActiveAt = Date.now(),
  pendingSec = 0,
  trackedJob = job.value
const bumpActive = () => {
  lastActiveAt = Date.now()
}
for (const ev of ['mousemove', 'mousedown', 'wheel', 'scroll', 'keydown', 'touchstart']) {
  window.addEventListener(ev, bumpActive, { passive: true })
}
function isActivelyReading() {
  return (
    !view.value && !document.querySelector('dialog[open]') &&
    !!paper.value &&
    !!job.value &&
    document.visibilityState === 'visible' &&
    document.hasFocus() &&
    Date.now() - lastActiveAt < 60000
  )
}
async function flushReadingTime(useBeacon = false) {
  const id = trackedJob
  const secs = Math.min(120, Math.floor(pendingSec))
  if (!id || secs < 1) return
  pendingSec -= secs
  const url = '/api/reading/' + id + '/progress'
  const body = JSON.stringify({ seconds: secs })
  try {
    if (useBeacon && navigator.sendBeacon) {
      if (navigator.sendBeacon(url, new Blob([body], { type: 'application/json' }))) return
      throw Error('beacon failed')
    }
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
    })
    if (!res.ok) throw Error('report failed')
  } catch {
    if (trackedJob === id) pendingSec = Math.min(120, pendingSec + secs)
  }
}
watch(job, id => {
  flushReadingTime()
  trackedJob = id
  pendingSec = 0
  lastActiveAt = Date.now()
}, {flush:'sync'})
const readingTimer = setInterval(() => {
  if (isActivelyReading()) pendingSec += 1
  if (pendingSec >= 20) flushReadingTime()
}, 1000)
const onVisibility = () => {
  if (document.visibilityState !== 'visible') flushReadingTime()
}
const onPageHide = () => flushReadingTime(true)
document.addEventListener('visibilitychange', onVisibility)
window.addEventListener('pagehide', onPageHide)
onBeforeUnmount(() => {
  clearInterval(readingTimer)
  document.removeEventListener('visibilitychange', onVisibility)
  window.removeEventListener('pagehide', onPageHide)
})

const savedJob = new URLSearchParams(location.search).get('job')
if (/^[a-f0-9]{32}$/.test(savedJob)) {
  loadJob(savedJob)
} else {
  const params = new URLSearchParams(location.search)
  if (params.get('paper')) {
    query.value = params.get('paper')
    submit()
  } else if (params.get('q')) search(params.get('q'))
}
async function upload(inputFiles) {
  if (busy.value) return
  const files = inputFiles.filter(file => file.type === 'application/pdf' || /\.pdf$/i.test(file.name))
  if (files.length !== inputFiles.length) toast.error('已跳过无法导入的文件，请选择论文原文')
  if (!files.length) return
  busy.value = true
  uploading.value = true
  cancelled.value = false
  let count = 0
  const failed = []
  for (const file of files) {
    if (cancelled.value) break
    const body = new FormData()
    body.append('file',file)
    body.append('online',prefs.online)
    body.append('links',links.value)
    message.value = '上传 '+(count+failed.length+1)+' / '+files.length+'　'+file.name
    try {
      // 后台队列已满时先等待空位，避免批量导入时静默丢失后面的文件。
      while (!cancelled.value) {
        if (await sendFile(body)) { count++; break }
        message.value = '等待分析队列腾出空位 · '+file.name
        await new Promise(resolve=>setTimeout(resolve,3000))
      }
    } catch (e) { failed.push(file.name+' · '+notice(e.message)) }
  }
  busy.value = uploading.value = false
  activeUpload = null
  if (cancelled.value) failed.push('已停止，已提交的任务将继续分析')
  percent.value = null
  if (count) {
    view.value = false
    navigate('我的文献')
    await nextTick()
    await shelfPanel.value?.load()
  }
  if (count) toast.success('已加入我的文献 · '+count+' 篇')
  if (failed.length) toast.error(failed.join('；'), { duration:9000 })
}
async function submit() {
  if (busy.value || !query.value.trim()) return
  error.value = ''
  busy.value = true
  message.value = '正在提交'
  const source = job.value
  const body = new FormData()
  body.append('query', query.value.trim())
  body.append('links', links.value)
  try {
    const next = await api('', { method: 'POST', body })
    if (job.value === source) await loadJob(next.id)
  } catch (e) {
    error.value = notice(e.message)
    busy.value = false
  }
}
async function openGraph(sample = false) {
  pdfOpen.value = false
  try {
    const id = job.value
    const data = sample ? undefined : await api('/' + id + '/graph')
    if (id !== job.value) return
    dataset.value = data
    if (!sample) {
      const { papers } = dataset.value
      for (const x of paper.value.refs) {
        if (papers[x.node]) {
          papers[x.node].uses = uses(x)
          papers[x.node].contexts = x.contexts
        }
      }
    }
    view.value = true
    window.scrollTo(0, 0)
  } catch (e) {
    error.value = notice(e.message)
  }
}
</script>

<template>
  <Toaster :theme="dark?'dark':'light'" rich-colors position="top-center" container-aria-label="消息通知" :toast-options="{closeButtonAriaLabel:'关闭通知'}" close-button/>
  <Settings ref="settings"/>
  <CommandPalette
    ref="palette"
    :has-paper="!!paper"
    :has-pdf="hasPdf"
    :paper-saved="!!paper?.saved"
    :ready="ready"
    @navigate="choose"
    @open-paper="id => { view = false; loadJob(id) }"
    @search="text => { view = false; navigate('文献搜索'); search(text) }"
    @upload="pickPdf"
    @open-graph="openGraph()"
    @open-pdf="openPdf()"
    @copy-citation="copyCitation"
    @toggle-collect="collect"
    @toggle-theme="toggleTheme"
    @toggle-rail="prefs.collapsed = !prefs.collapsed"
    @open-settings="settings.open()"
  />
  <div class="reader" :inert="pdfOpen" :class="{collapsed:prefs.collapsed}" @dragover="dragOver" @drop.prevent="dropFiles"
    @dragleave="!$event.relatedTarget && (dropping=false)">
    <nav class="rail" aria-label="主导航">
      <div class="brand"><Mark /><span class="grad-text">PaperThread</span></div>
      <div class="navigation">
        <button v-for="name in rail" :key="name" :title="name" :aria-label="name"
          :style="hueStyle(name)"
          :class="{ import: name === '上传论文', chosen: activeSection===name }"
          :aria-current="activeSection===name ? 'page' : undefined"
          :disabled="(name==='上传论文' && uploading) || (name==='知识图谱' && !!paper && !ready)"
          draggable="true" @dragstart="dragging = name; hideRailTip()" @dragend="dragging = null"
          @mouseenter="showRailTip($event, name)" @mouseleave="hideRailTip"
          @focusin="showRailTip($event, name)" @blur="hideRailTip"
          @dragover.prevent @drop.prevent="moveButton(name)" @click="hideRailTip(); choose(name)">
          <motion.i v-if="activeSection===name" aria-hidden="true" :layout-id="reduce?undefined:'current-section'"
            :transition="{duration:.2,ease:[.2,0,0,1]}"/>
          <component :is="icons[name]" /><span>{{ name }}</span>
        </button>
      </div>
      <div class="bottom">
        <button title="设置" aria-label="设置" @mouseenter="showRailTip($event, '设置')" @mouseleave="hideRailTip"
          @focusin="showRailTip($event, '设置')" @blur="hideRailTip"
          @click="hideRailTip(); settings.open()"><SettingsIcon/><span>设置</span><kbd>{{shortcutLabel(prefs.shortcuts['设置'])}}</kbd></button>
      </div>
      <button class="rail-toggle" :title="prefs.collapsed?'展开侧栏':'收起侧栏'"
        :aria-label="prefs.collapsed?'展开侧栏':'收起侧栏'" @click="prefs.collapsed=!prefs.collapsed">
        <svg class="rail-arrow" viewBox="0 0 8 12" width="7" height="11" aria-hidden="true">
          <path d="M6 1 L1 6 L6 11 Z" fill="currentColor"/>
        </svg>
      </button>
    </nav>
    <input ref="picker" type="file" hidden multiple accept="application/pdf"
      @change="upload([...picker.files]);picker.value=''"/>
    <dialog ref="searchOptions" class="search-options">
      <div class="dialog-head"><h2>检索设置</h2><button class="icon" aria-label="关闭" @click="searchOptions.close()"><X :size="18"/></button></div>
      <label>论文或代码链接<input v-model="links" placeholder="多个链接用空格分隔"/></label>
      <label class="check"><input type="checkbox" v-model="prefs.online"/>上传后联网补全书目和开放全文</label>
      <p>开启后会将上传论文正文、书目和摘要发送给 DeepSeek 分析贡献。</p>
      <button class="primary" @click="searchOptions.close()">完成</button>
    </dialog>
    <div class="drop-zone" v-if="dropping">
      <UploadCloud :size="42"/>松开以导入论文
    </div>
    <div v-if="busy" class="status-pill" role="status" aria-live="polite">
      <div class="pill-main">
        <LoaderCircle :size="16" class="spin" />
        <span class="status-text">{{ percent !== null ? message + ' · ' + percent + '%' : message }}</span>
        <button v-if="uploading" :disabled="cancelled" @click="cancelUpload">停止</button>
      </div>
      <div class="pill-meter">
        <div class="pill-track">
          <span class="pill-fill" :class="{ indeterminate: percent === null }" :style="percent !== null ? { width: percent + '%' } : undefined"></span>
        </div>
        <div v-if="!uploading" class="pill-steps" aria-hidden="true">
          <span v-for="(label, idx) in taskSteps" :key="label" :class="{ done: idx < taskStep, active: idx === taskStep }">
            <i></i>{{ label }}
          </span>
        </div>
      </div>
    </div>
    <Graph v-if="view" :dataset="dataset" @back="back" @read="fromGraph" />
    <Platforms v-if="visited" v-show="!view && shelf==='平台聚合'"/>
    <div v-if="shelf !== '平台聚合'" v-show="!view" class="workspace">
      <header>
        <button v-if="paper || results || trail.length" class="icon" aria-label="返回" @click="goBack">
          <ArrowLeft :size="19" />
        </button>
        <strong>{{ pageTitle }}</strong>
        <span class="head-spacer"></span>
        <button v-if="paper" class="secondary-cta" :disabled="!ready" @click="openGraph()">
          <Network :size="17" />知识图谱
        </button>
        <button v-if="paper" class="primary" :disabled="!hasPdf" @click="openPdf()">
          <BookOpen :size="17"/>阅读 PDF
        </button>
        <template v-if="!paper">
          <button class="cmd-trigger" title="命令面板" @click="palette.open()">
            <Search :size="15"/><span>命令</span><kbd>{{shortcutLabel(prefs.shortcuts['文献搜索'])}}</kbd>
          </button>
          <button class="icon theme-swap-btn" :title="dark?'切换到浅色':'切换到深色'" @click="toggleTheme">
            <Transition name="pt-icon-swap" mode="out-in">
              <Sun v-if="dark" key="sun" :size="18"/>
              <Moon v-else key="moon" :size="18"/>
            </Transition>
          </button>
          <button class="icon" v-if="shelf==='文献搜索'" title="检索设置" aria-label="检索设置" @click="searchOptions.showModal()"><SlidersHorizontal :size="18" /></button>
        </template>
        <div v-if="busy" class="top-progress" aria-hidden="true"></div>
      </header>
      <Results
        v-if="results" v-show="!paper"
        :key="results.query"
        :data="results"
        @search="search" @open="openResult"
      />
      <Discovery v-else-if="!paper && shelf==='文献搜索'" ref="discovery" v-model:mode="mode"
        v-model:query="query" :busy="busy" :error="error" @search="search" @open-palette="palette.open()"/>
      <ShelfView
        v-if="shelf === '我的文献' || shelf === '阅读历史'" v-show="!paper"
        ref="shelfPanel" @upload="pickPdf"
        :key="shelf"
        :mode="shelf"
        @open="loadJob"
      />
      <article v-if="paper">
        <div class="titleblock pt-stagger" style="--i:0">
          <h1>{{ paper.title }}</h1>
          <div class="authors-row">
            <template v-if="paper.authors?.length">
              <button
                v-for="(author, idx) in paper.authors"
                :key="idx"
                type="button"
                class="explain-chip author-chip"
                :aria-expanded="explainState?.kind === 'author' && explainState?.text === author"
                title="点击让 AI 介绍该作者"
                @click="askEntity('author', author, $event)"
              >{{ author }}</button>
            </template>
            <span v-else>作者未提供</span>
          </div>
          <p v-if="paper.institutions.length" class="institutions-row">
            <span v-for="(inst, idx) in paper.institutions" :key="idx">{{ inst }}</span>
          </p>
          <div class="meta-badges" v-if="paper.year || paper.date || paper.refs?.length || later.length">
            <span v-if="paper.year || paper.date" class="meta-pill pill-indigo">
              <Calendar :size="13"/>{{ paper.year || String(paper.date).slice(0, 4) }}
            </span>
            <span v-if="paper.refs?.length" class="meta-pill pill-violet">
              <BookMarked :size="13"/>参考文献 <NumberFlow :value="paper.refs.length"/>
            </span>
            <span v-if="later.length" class="meta-pill pill-cyan">
              <Quote :size="13"/>施引文献 <span class="meta-num"><NumberFlow :value="later.length"/>{{ laterMore ? '+' : '' }}</span>
            </span>
          </div>
        </div>
        <dl class="pt-stagger" style="--i:1">
          <dt>摘要</dt>
          <dd class="prose-measure">{{ paper.abstract || '未获取到原文摘要' }}</dd>
          <dt>关键词</dt>
          <dd class="keywords-row">
            <template v-if="paper.keywords?.length">
              <button
                v-for="(kw, idx) in paper.keywords"
                :key="idx"
                type="button"
                class="explain-chip keyword-chip"
                :aria-expanded="explainState?.kind === 'keyword' && explainState?.text === kw"
                title="点击让 AI 解释该关键词"
                @click="askEntity('keyword', kw, $event)"
              >{{ kw }}</button>
              <small v-if="paper.keyword_source === 'title'">（从标题提取）</small>
            </template>
            <span v-else>未提供</span>
          </dd>
          <dt>DOI</dt><dd class="mono-num">{{ paper.doi || '未收录' }}</dd>
          <dt>发表时间</dt><dd class="mono-num">{{ paper.date || paper.year || '未收录' }}</dd>
        </dl>
        <nav class="actions pt-stagger" style="--i:2">
          <button @click="copyCitation"><Copy :size="16"/>{{copied?'已复制':'复制引用'}}</button>
          <button :disabled="saving" :aria-pressed="paper.saved" @click="collect">
            <LibraryBig :size="16" />{{ paper.saved ? '移出我的文献' : '加入我的文献' }}
          </button>
          <a
            v-if="hasPdf"
            :href="pdfDownloadUrl"
            download="论文原文.pdf"
            ><Download :size="16" />下载原文</a
          >
          <a
            v-if="hasExternalPage"
            :href="referenceUrl(paper)"
            target="_blank"
            rel="noopener"
            ><ExternalLink :size="16" />跳转原链接</a
          >
          <a
            v-else-if="paper.oa?.some((u) => u?.startsWith('https://'))"
            :href="paper.oa.find((u) => u?.startsWith('https://'))"
            target="_blank"
            rel="noopener"
            >跳转原链接</a
          >
        </nav>
        <div class="bibliography pt-stagger" style="--i:3">
          <div>
            <h2>参考文献</h2>
            <p v-if="!paper.refs.length">暂无参考文献</p>
            <button
              v-for="(x,i) in paper.refs.slice(0, refsShown)"
              :key="x.node || x.openalex || i"
              class="citation pt-stagger"
              :style="{ '--i': i }"
              :title="x.title"
              @click="explore(x)"
            >
              <span class="mono-num">[{{ x.numbers?.[0] || i+1 }}]</span><span>{{ x.title }}{{ x.year ? ' · '+x.year : '' }}</span>
            </button>
            <button
              v-if="paper.refs.length > refsShown"
              type="button"
              class="show-more-divider"
              :title="'展开更多（剩余 ' + (paper.refs.length - refsShown) + ' 条）'"
              :aria-label="'展开更多参考文献（剩余 ' + (paper.refs.length - refsShown) + ' 条）'"
              @click="refsShown += 10"
            >
              <span class="dash-line"></span>
              <svg class="tri-down" viewBox="0 0 12 8" width="11" height="7" aria-hidden="true">
                <path d="M1 1.2 L6 6.8 L11 1.2 Z" fill="currentColor" />
              </svg>
              <span class="dash-line"></span>
            </button>
          </div>
          <div>
            <h2>施引文献</h2>
            <div v-if="loadingLater && !later.length" class="bib-skeleton" role="status" aria-label="正在查询施引文献">
              <span class="skeleton sk-row" v-for="n in 3" :key="n"></span>
            </div>
            <button v-else-if="laterError && !later.length" class="link" @click="follow(false)">查询失败，重新加载</button>
            <button v-else-if="!paper.online && !later.length && (paper.openalex || paper.doi)" class="link" @click="follow(false)">联网查询施引文献</button>
            <p v-else-if="!later.length">暂无施引文献</p>
            <button
              v-for="(x,i) in later"
              :key="x.node || x.openalex || i"
              class="citation pt-stagger"
              :style="{ '--i': i }"
              :title="x.title"
              @click="explore(x)"
            >
              <span class="mono-num">[{{ i+1 }}]</span><span>{{ x.title }}{{ x.year ? ' · '+x.year : '' }}</span>
            </button>
            <button
              v-if="laterMore"
              type="button"
              class="show-more-divider"
              :disabled="loadingLater"
              :title="loadingLater ? '正在加载更多…' : '展开更多施引文献'"
              :aria-label="loadingLater ? '正在加载更多施引文献' : '展开更多施引文献'"
              @click="follow(true)"
            >
              <span class="dash-line"></span>
              <svg class="tri-down" viewBox="0 0 12 8" width="11" height="7" aria-hidden="true">
                <path d="M1 1.2 L6 6.8 L11 1.2 Z" fill="currentColor" />
              </svg>
              <span class="dash-line"></span>
            </button>
            <button v-else-if="laterError && later.length" class="link" @click="follow(true)">加载更多失败，点击重试</button>
          </div>
        </div>
      </article>
      <p v-if="(paper || results || shelf!=='文献搜索') && error" role="alert">{{ error }}</p>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="railTip" class="rail-tooltip" :style="{ top: railTip.top + 'px', left: railTip.left + 'px' }">
      {{ railTip.text }}
    </div>
    <div v-if="explainState" ref="explainBox" class="ai-glass-popover" role="dialog" :aria-label="explainState.text + ' AI 解释'">
      <div class="glass-head">
        <Sparkles :size="15" />
        <span class="glass-kind">{{ explainState.kind === 'author' ? '作者介绍' : '概念解释' }}</span>
        <strong :title="explainState.text">{{ explainState.text }}</strong>
        <button type="button" class="icon glass-close" aria-label="关闭" @click="closeExplain"><X :size="15"/></button>
      </div>
      <div class="glass-body">
        <p v-if="explainState.error" role="alert">{{ explainState.error }}</p>
        <p v-else-if="explainState.content">{{ explainState.content }}</p>
        <div v-else class="glass-skeleton" aria-label="AI 正在思考">
          <span class="skeleton sk-line"></span>
          <span class="skeleton sk-line"></span>
          <span class="skeleton sk-line short"></span>
        </div>
      </div>
    </div>
    <div v-if="pdfOpen && hasPdf && paper" class="pdf-reader-overlay" role="dialog" aria-label="原文阅读器" @keydown.esc="closePdf">
      <header class="pdf-reader-bar">
        <button ref="pdfBackBtn" class="pdf-back" title="关闭内置阅读器，返回论文详情" @click="closePdf">
          <ArrowLeft :size="16" />返回详情
        </button>
        <strong :title="paper.title">{{ paper.title }}</strong>
        <div class="pdf-bar-tools">
          <a :href="pdfDownloadUrl" download="论文原文.pdf" class="pdf-dl" title="下载论文 PDF">
            <Download :size="15" /><span>下载 PDF</span>
          </a>
          <span class="bar-divider" aria-hidden="true"></span>
          <button
            class="ai-toggle"
            :aria-pressed="chatOpen"
            :title="chatOpen ? '收起 AI 助手' : '展开 AI 助手'"
            @click="chatOpen=!chatOpen"
          ><PanelRight :size="16"/><span>AI 助手</span></button>
          <button class="icon" title="设置" aria-label="设置" @click="settings.open()"><SettingsIcon :size="17"/></button>
        </div>
      </header>
      <div class="reading-area">
      <iframe
        ref="pdfFrame" :src="pdfFrameUrl" @load="readerTheme"
        class="pdf-frame"
        title="内置原文阅读器"
        allow="fullscreen"
      ></iframe>
      <div v-show="chatOpen" class="split" role="separator" aria-label="调整对话栏宽度" aria-orientation="vertical"
        @pointerdown="$event.currentTarget.setPointerCapture($event.pointerId)" @pointermove="resizeChat"></div>
      <ChatPanel ref="chatPanel" @page="jumpToPage" @close="chatOpen=false" v-show="chatOpen" :style="{width:'min('+chatWidth+'px,46vw)'}" :job="job"/>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.reader {
  display:grid; grid-template-columns:var(--rail-width,214px) minmax(0,1fr); min-height:100dvh;
  transition:grid-template-columns var(--dur-3) var(--ease-out)
}
.rail {
  background:color-mix(in srgb,var(--rail) 70%,transparent);
  backdrop-filter:blur(18px) saturate(160%);
  -webkit-backdrop-filter:blur(18px) saturate(160%);
  position:sticky; top:0; height:100dvh; border-right:1px solid var(--line);
  display:flex; flex-direction:column; padding:0 14px; min-width:0; z-index:12
}
.rail .brand { height:var(--topbar); flex:none; padding:0 9px }
.rail .brand:hover :deep(.mark) { transform:rotate(-8deg) scale(1.06) }
.navigation { flex:1; overflow:auto; padding-block:16px; scrollbar-width:thin }
.rail :is(.navigation,.bottom) button {
  width:100%; font-size:14px; font-weight:500; gap:11px; padding:9px 12px;
  color:var(--text); border-radius:var(--radius); margin-bottom:6px; white-space:nowrap
}
.rail :is(.navigation,.bottom) button svg {
  width:30px; height:30px; padding:6px; border-radius:8px; flex:none;
  transition:transform var(--dur-3) var(--ease-spring),background-color var(--dur-2) var(--ease-out)
}
.rail .navigation button:not(.import) svg {
  color:var(--h11,var(--blue)); background:var(--h3,var(--wash))
}
.rail .bottom button svg { color:var(--slate-11); background:var(--slate-3) }
.rail .navigation button:not(.import):hover { background:var(--h3,var(--slate-4)); color:var(--h11,var(--ink)) }
.rail .bottom button:hover { background:var(--slate-3); color:var(--ink) }
.rail :is(.navigation,.bottom) button:hover svg { transform:scale(1.1) rotate(-6deg) }
.rail-toggle {
  position:absolute; top:50%; right:0; transform:translate(50%,-50%);
  width:18px; height:40px; padding:0; justify-content:center;
  background:var(--elevated); color:var(--text);
  border:1px solid var(--border); border-radius:999px;
  box-shadow:var(--shadow4); z-index:13
}
.rail-toggle:hover { background:var(--wash); color:var(--violet-11); border-color:var(--violet-7) }
.rail-arrow { transition:transform var(--dur-3) var(--ease-spring) }
.reader.collapsed .rail-arrow { transform:rotate(180deg) }
.rail-tooltip {
  position:fixed; transform:translateY(-50%); z-index:4000; pointer-events:none;
  padding:6px 11px; border-radius:8px; font-size:12px; font-weight:550; white-space:nowrap;
  background:var(--grad-brand); color:#fff; box-shadow:var(--glow)
}
.navigation button { position:relative; isolation:isolate }
.navigation button i {
  position:absolute; inset:0; z-index:-1; border-radius:inherit;
  background:linear-gradient(90deg,var(--h4,var(--indigo-4)),transparent);
  box-shadow:inset 3px 0 0 var(--h9,var(--indigo-9))
}
.rail .chosen { color:var(--h11,var(--blue)); font-weight:650 }
.rail .import {
  color:white; background:var(--grad-brand); background-size:160% 100%; background-position:0 0;
  font-weight:600; margin-bottom:20px; padding:11px 14px; justify-content:center;
  box-shadow:var(--glow); overflow:hidden
}
.rail .import svg { background:transparent; color:white; padding:0; width:19px; height:19px }
.rail .import::after {
  content:''; position:absolute; inset:0 auto 0 0; width:46%; pointer-events:none;
  background:linear-gradient(90deg,transparent,rgba(255,255,255,.32),transparent);
  transform:translateX(-120%) skewX(-20deg)
}
.rail .import:hover { color:white; background-position:100% 0; transform:translateY(-1px) }
.rail .import:hover::after { animation:pt-sheen .8s var(--ease-out) }
.bottom { padding:12px 0; border-top:1px solid var(--line); flex:none }
.bottom kbd { margin-left:auto; color:var(--muted) }
.reader.collapsed { --rail-width:68px }
.reader.collapsed .rail { padding:0 9px }
.reader.collapsed .rail :is(span,kbd) { display:none }
.reader.collapsed .rail :is(.navigation button,.bottom button,.brand) { justify-content:center; padding-inline:0 }
.reader.collapsed .rail .import { width:42px; height:42px; padding:0; margin-inline:auto; border-radius:12px }
/* 详情页次级 CTA：采用渐变描边降级，让「阅读 PDF」成为唯一实心主焦点 */
.secondary-cta {
  padding:8px 15px; font-weight:var(--fontWeightSemibold); white-space:nowrap;
  color:var(--pink-11);
  border:1.5px solid transparent;
  background:linear-gradient(var(--base),var(--base)) padding-box,var(--grad-warm) border-box;
  box-shadow:0 2px 8px color-mix(in srgb,var(--pink-9) 14%,transparent);
}
.secondary-cta:not(:disabled):hover {
  background:linear-gradient(var(--pink-3),var(--pink-3)) padding-box,var(--grad-warm) border-box;
  color:var(--pink-11); transform:translateY(-1px);
  box-shadow:0 6px 18px -6px color-mix(in srgb,var(--pink-9) 42%,transparent)
}
.secondary-cta:active:not(:disabled) { transform:scale(.97) }
.workspace { min-width:0 }
.workspace header { position:sticky; top:0; gap:10px }
.workspace header strong { font-size:17px; font-weight:630; letter-spacing:-.2px }
.head-spacer { flex:1 }
.cmd-trigger {
  height:34px; padding:0 10px; gap:7px; font-size:13px; color:var(--muted);
  border:1px solid var(--line); border-radius:9px; background:var(--surface)
}
.cmd-trigger:hover { border-color:var(--indigo-7); color:var(--blue); background:var(--wash) }
.cmd-trigger kbd { font-size:11px; padding:1px 5px; border-radius:4px; border:1px solid var(--line); background:var(--base) }
.search-options h2 { margin-top:0; font-size:19px }
.dialog-head,.check,.actions { display:flex; align-items:center; gap:10px }
.dialog-head { justify-content:space-between; align-items:baseline }
.search-options input:not([type]) { border:1px solid var(--border); border-radius:8px; padding:0 10px; margin:8px 0 18px }
.check input { width:16px; height:16px; margin:0; flex:none }
.search-options p { color:var(--muted); font-size:13px; line-height:1.7 }
.search-options .primary { margin-left:auto; min-width:78px }
.top-progress {
  position:absolute; left:0; right:0; bottom:-1px; height:2px; overflow:hidden; background:var(--wash); pointer-events:none
}
.top-progress::after {
  content:''; position:absolute; inset:0 auto 0 0; width:38%;
  background:var(--grad-brand); border-radius:999px
}
.status-pill {
  position:fixed; right:20px; bottom:20px; z-index:3100;
  display:flex; flex-direction:column; gap:8px; width:min(360px,calc(100vw - 32px));
  padding:12px 14px; border-radius:14px;
  background:linear-gradient(color-mix(in srgb,var(--elevated) 92%,transparent),color-mix(in srgb,var(--elevated) 92%,transparent)) padding-box,var(--grad-brand) border-box;
  backdrop-filter:blur(18px) saturate(160%);
  -webkit-backdrop-filter:blur(18px) saturate(160%);
  border:1.5px solid transparent; box-shadow:var(--shadow16);
  color:var(--ink); font-size:13px
}
.pill-main { display:flex; align-items:center; gap:9px; min-width:0 }
.status-pill .status-text { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-weight:550 }
.status-pill button { padding:4px 9px; font-size:12px; border:1px solid var(--border); background:var(--surface); white-space:nowrap }
.status-pill svg { color:var(--violet-11); flex:none }
.pill-meter { display:flex; flex-direction:column; gap:7px }
.pill-track { position:relative; height:4px; border-radius:999px; background:var(--slate-4); overflow:hidden }
.pill-fill {
  display:block; height:100%; border-radius:inherit; background:var(--grad-brand);
  transition:width var(--dur-2) var(--ease-out)
}
.pill-fill.indeterminate { width:38%; position:absolute; inset:0 auto 0 0 }
.pill-steps { display:flex; align-items:center; justify-content:space-between; gap:6px; font-size:11px; color:var(--muted) }
.pill-steps span { display:inline-flex; align-items:center; gap:4px; transition:color var(--dur-2) var(--ease-out) }
.pill-steps i { width:6px; height:6px; border-radius:50%; background:var(--slate-6); transition:background-color var(--dur-2) var(--ease-out),transform var(--dur-2) var(--ease-spring) }
.pill-steps span.done { color:var(--teal-11) }
.pill-steps span.done i { background:var(--teal-9) }
.pill-steps span.active { color:var(--violet-11); font-weight:600 }
.pill-steps span.active i { background:var(--violet-9); transform:scale(1.25) }
.drop-zone {
  position:fixed; inset:12px; z-index:20; color:var(--violet-11); pointer-events:none;
  background:color-mix(in srgb,var(--base) 85%,transparent);
  backdrop-filter:blur(8px); text-align:center; padding:24px;
  display:flex; align-items:center; justify-content:center; flex-direction:column; gap:16px;
  font-size:16px; font-weight:600; border:2px dashed var(--violet-8); border-radius:20px
}
@media(prefers-reduced-motion:no-preference) {
  .status-pill .spin { animation:spin .9s linear infinite }
  .pill-fill.indeterminate { animation:pt-indeterminate 1.25s ease-in-out infinite }
  .status-pill { animation:pt-pop var(--dur-2) var(--ease-spring) }
  .rail-tooltip { animation:pt-pop var(--dur-2) var(--ease-out) }
  .drop-zone { animation:pt-pop var(--dur-2) var(--ease-out) }
  .drop-zone svg { animation:pt-float 1.6s ease-in-out infinite }
  .top-progress::after { animation:pt-indeterminate 1.25s ease-in-out infinite }
  .ai-glass-popover { animation:pt-pop var(--dur-3) var(--ease-spring); transform-origin:top left }
  .glass-head svg { animation:pt-twinkle 2.4s ease-in-out infinite }
  .pdf-reader-overlay { animation:pt-rise-clean var(--dur-3) var(--ease-out) }
}
@keyframes pt-indeterminate { from { transform:translateX(-110%) } to { transform:translateX(300%) } }
@keyframes spin { to {transform:rotate(360deg)} }
article,[role=alert] { max-width:954px; margin:36px auto 0; padding:0 var(--page-pad) 28px; overflow-wrap:anywhere }
article { font-size:16px; line-height:1.85 }
.titleblock { position:relative; text-align:center; border-bottom:1px solid color-mix(in srgb,var(--line) 75%,transparent); margin-bottom:30px; padding-bottom:24px }
.titleblock::after {
  content:''; position:absolute; left:50%; bottom:-2px; transform:translateX(-50%);
  width:72px; height:3px; border-radius:999px; background:var(--grad-brand)
}
.titleblock h1 { font:650 clamp(27px,3vw,38px)/1.3 var(--serif); letter-spacing:-.6px; margin:14px 0 18px }
.authors-row,.institutions-row { display:flex; flex-wrap:wrap; justify-content:center; gap:6px 10px }
.authors-row,.authors,.link { color:var(--blue) }
.institutions-row { margin:10px auto 12px; font-size:14px; color:var(--muted) }
.meta-badges {
  display:flex; flex-wrap:wrap; justify-content:center; gap:8px; margin-top:12px
}
.meta-pill {
  display:inline-flex; align-items:center; gap:5px; padding:3px 10px; border-radius:999px;
  font-size:12.5px; font-weight:550; font-variant-numeric:tabular-nums
}
.meta-num { display:inline-flex; align-items:baseline }
.pill-indigo { background:var(--indigo-3); color:var(--indigo-11) }
.pill-violet { background:var(--violet-3); color:var(--violet-11) }
.pill-cyan { background:var(--cyan-3); color:var(--cyan-11) }
.keywords-row { display:flex; flex-wrap:wrap; align-items:center; gap:6px 8px }
.explain-chip {
  padding:3px 11px; border-radius:999px; font-size:14px; line-height:1.45;
  color:var(--blue); background:color-mix(in srgb,var(--wash) 72%,transparent);
  border:1px solid transparent;
  transition:background-color var(--dur-2) var(--ease-out),border-color var(--dur-2) var(--ease-out),transform var(--dur-2) var(--ease-spring),box-shadow var(--dur-2) var(--ease-out)
}
.explain-chip:hover,.explain-chip[aria-expanded=true] {
  background:var(--wash); border-color:var(--indigo-7); color:var(--blue);
  transform:translateY(-2px); box-shadow:0 6px 14px -8px color-mix(in srgb,var(--indigo-9) 60%,transparent)
}
/* 关键词胶囊循环使用 6 种色相 */
.keyword-chip { font-size:13.5px; color:var(--c11,var(--violet-11)); background:var(--c3,var(--violet-3)) }
.keyword-chip:nth-child(6n+1) { --c3:var(--violet-3); --c9:var(--violet-9); --c11:var(--violet-11) }
.keyword-chip:nth-child(6n+2) { --c3:var(--cyan-3); --c9:var(--cyan-9); --c11:var(--cyan-11) }
.keyword-chip:nth-child(6n+3) { --c3:var(--pink-3); --c9:var(--pink-9); --c11:var(--pink-11) }
.keyword-chip:nth-child(6n+4) { --c3:var(--amber-3); --c9:var(--amber-9); --c11:var(--amber-11) }
.keyword-chip:nth-child(6n+5) { --c3:var(--teal-3); --c9:var(--teal-9); --c11:var(--teal-11) }
.keyword-chip:nth-child(6n+6) { --c3:var(--indigo-3); --c9:var(--indigo-9); --c11:var(--indigo-11) }
.keyword-chip:hover,.keyword-chip[aria-expanded=true] {
  background:var(--c3); border-color:var(--c9); color:var(--c11);
  box-shadow:0 6px 14px -8px color-mix(in srgb,var(--c9) 65%,transparent)
}
.prose-measure { max-width:72ch }
.mono-num { font-variant-numeric:tabular-nums }
.sk-line { height:13px; width:100% }
.sk-line.short { width:62% }
.bib-skeleton { display:flex; flex-direction:column; gap:12px; padding-top:8px }
.sk-row { height:38px; width:100%; border-radius:8px }
.show-more-divider {
  width: 100%;
  margin-top: 8px;
  padding: 10px 4px;
  gap: 10px;
  color: var(--muted);
  border-radius: 8px;
}
.show-more-divider .dash-line {
  flex: 1;
  border-top: 1px dashed var(--border);
  transition: border-color var(--durationFast);
}
.show-more-divider .tri-down {
  flex: none;
  transition: transform var(--durationFast);
}
.show-more-divider:hover:not(:disabled) {
  background: transparent;
  color: var(--blue);
}
.show-more-divider:hover:not(:disabled) .dash-line {
  border-top-color: var(--blue);
}
.show-more-divider:hover:not(:disabled) .tri-down {
  transform: translateY(1.5px);
}
/* 苹果毛玻璃透明 AI 悬浮解释窗 */
.ai-glass-popover {
  position:fixed; z-index:3200; width:min(360px,calc(100vw - 24px));
  padding:14px 16px; border-radius:18px;
  background:rgba(255,255,255,.72);
  -webkit-backdrop-filter:blur(26px) saturate(185%);
  backdrop-filter:blur(26px) saturate(185%);
  border:1px solid rgba(255,255,255,.65);
  box-shadow:0 16px 40px rgba(15,23,42,.16), 0 1px 0 rgba(255,255,255,.7) inset;
  color:var(--ink)
}
:global(:root.dark) .ai-glass-popover {
  background:rgba(28,32,44,.72);
  border-color:rgba(255,255,255,.14);
  box-shadow:0 18px 44px rgba(0,0,0,.45), 0 1px 0 rgba(255,255,255,.08) inset
}
.glass-head { display:flex; align-items:center; gap:7px; margin-bottom:10px; padding-bottom:8px; border-bottom:1px solid color-mix(in srgb,var(--line) 65%,transparent) }
.glass-head svg { color:var(--pink-9) }
.glass-kind { font-size:11px; font-weight:600; color:#fff; background:var(--grad-brand); padding:2px 8px; border-radius:999px; flex:none }
.glass-head strong { flex:1; min-width:0; font-size:13.5px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.glass-close { width:26px; height:26px; border-radius:999px }
.glass-body { font-size:13.5px; line-height:1.72; color:var(--text) }
.glass-body p { margin:0; white-space:pre-wrap }
.glass-skeleton { display:flex; flex-direction:column; gap:8px; padding:2px 0 }
article h2 { margin:26px 0 14px }
dl { display:grid; grid-template-columns:max-content minmax(0,1fr); gap:15px 22px }
dt { color:var(--ink); font-weight:650; font-size:15px; display:flex; align-items:center; gap:8px; height:fit-content }
dt::before { content:''; width:6px; height:6px; border-radius:50%; background:var(--grad-brand); flex:none }
dd { margin:0; color:var(--text) }
.actions { flex-wrap:wrap; padding:17px 0; border-block:1px solid var(--line); margin:30px 0; gap:8px }
.actions button,.actions a,.link { font-size:14px; border-radius:8px; padding:6px 10px; text-align:left; transition:background-color var(--dur-2) var(--ease-out),color var(--dur-1) var(--ease-out) }
.actions a:hover { background:var(--wash); text-decoration:none }
.actions > :nth-child(1):hover { background:var(--cyan-3); color:var(--cyan-11) }
.actions > :nth-child(2):hover { background:var(--violet-3); color:var(--violet-11) }
.actions > :nth-child(3):hover { background:var(--teal-3); color:var(--teal-11) }
.actions > :nth-child(4):hover { background:var(--indigo-3); color:var(--indigo-11) }
.contribution-box {
  padding:16px 20px; background:var(--amber-2); border-radius:0 12px 12px 0;
  border-left:3px solid var(--amber-8); margin:14px 0; color:var(--text); line-height:1.9
}
.ref-box {
  display:inline-flex; align-items:center; justify-content:center;
  margin-left:6px; padding:1px 6px; min-width:26px; height:24px;
  font-size:12px; font-weight:600; color:var(--blue);
  background:var(--base); border:1px solid var(--indigo-7); border-radius:4px;
  vertical-align:middle
}
.ref-box:hover { background:var(--wash); border-color:var(--blue) }
.bibliography { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:32px; margin:24px 0 }
.citation {
  width:100%; align-items:baseline; text-align:left; font-size:14px; line-height:1.55;
  border-top:1px solid var(--line); border-radius:0 8px 8px 0; padding:12px 6px;
  transition:transform var(--dur-2) var(--ease-out),background-color var(--dur-2) var(--ease-out),box-shadow var(--dur-2) var(--ease-out)
}
.citation:hover {
  transform:translateX(4px);
  background:linear-gradient(90deg,var(--violet-2),transparent);
  box-shadow:inset 2px 0 0 var(--violet-9); color:var(--ink)
}
.citation span:first-child {
  display:inline-flex; justify-content:center; align-items:center;
  color:var(--violet-11); background:var(--violet-3);
  border-radius:6px; padding:1px 6px; min-width:28px; font-size:12px; font-weight:600; flex:none
}
.citation span:last-child { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden }
.pdf-reader-overlay { position:fixed; inset:0; z-index:3000; background:var(--base); display:flex; flex-direction:column }
.pdf-reader-bar { height:48px; flex:none; padding-inline:12px; gap:12px }
.pdf-reader-bar strong { flex:1; min-width:0; font:600 14px var(--font); margin:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.pdf-bar-tools { display:flex; align-items:center; gap:6px; flex:none }
.bar-divider { width:1px; height:18px; background:var(--line); margin-inline:2px }
.pdf-reader-bar button { height:32px; padding:0 10px; font-size:13px; white-space:nowrap }
.pdf-reader-bar button.icon { width:32px; padding:0 }
.pdf-back { color:var(--blue); background:var(--wash); font-weight:600 }
.pdf-dl { height:32px; padding:0 10px; border-radius:var(--borderRadiusXLarge); font-size:13px; color:var(--text); white-space:nowrap }
.pdf-dl:hover { background:var(--wash); color:var(--blue); text-decoration:none }
.ai-toggle { color:var(--text); border:1px solid var(--line); background:var(--surface) }
.ai-toggle[aria-pressed=true] { color:var(--blue); background:var(--wash); border-color:var(--indigo-7); font-weight:600 }
.reading-area { display:flex; flex:1; min-height:0 }
.pdf-frame { flex:1; min-width:0; border:0; display:block }
.split { flex:none; width:5px; cursor:col-resize; touch-action:none; background:var(--line) }
.split:hover,.split:active { background:var(--indigo-8) }
@media(max-width:850px){
  .reader,.reader.collapsed { --rail-width:60px }
  .reader .rail,.reader.collapsed .rail { padding:0 7px }
  .rail :is(span,kbd),.rail-toggle { display:none }
  .rail :is(button,.brand) { padding-inline:0; justify-content:center }
  .rail .import { width:42px; height:42px; padding:0; margin-inline:auto; border-radius:12px }
}
@media(max-width:740px){
  .bibliography { grid-template-columns:1fr; gap:0 }
  .workspace header { gap:4px }
  .workspace header strong { font-size:15px }
  .workspace header:has(.primary) strong,.pdf-reader-bar strong { display:none }
  .pdf-reader-bar { gap:6px; padding-inline:6px }
  .pdf-reader-bar button { padding:6px; font-size:12px }
  .pdf-dl { margin-left:auto }
  .cmd-trigger :is(span,kbd) { display:none }
  .cmd-trigger { padding:0 8px }
}
@media(max-width:620px) {
  .reading-area { position:relative }
  .reading-area :deep(.chat) { position:absolute; inset:0 0 0 auto; min-width:min(340px,100vw); box-shadow:var(--shadow16) }
  .split { display:none }
  header .primary,header .secondary-cta,.graph-link { padding:8px 10px; font-size:13px }
  dl { display:block }
  dt { margin-top:12px }
}
@media(max-width:470px) {
  .workspace header:has(.primary) { padding-inline:6px; gap:2px }
  .graph-link { font-size:0; gap:0 }
  .pdf-dl { font-size:0; gap:0; padding:8px }
}
</style>
