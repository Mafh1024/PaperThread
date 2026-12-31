<script setup>
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import {
  LibraryBig, History, Globe,
  Search,
  Plus,
  ArrowLeft,
  SlidersHorizontal,
  ArrowRight,
  Network,
  Download,
  LoaderCircle,
  ExternalLink,
  BookOpen,
  Upload,
} from '@lucide/vue'
import Platforms from './Platforms.vue'
import Results from './Results.vue'
import ShelfView from './ShelfView.vue'
import { intents } from './graph'
import Graph from './App.vue'

const icons = { '上传 PDF': Plus, 我的文献: LibraryBig, 阅读历史: History, 文献搜索: Search, 知识图谱: Network, 平台聚合: Globe }
const savedRail = window.platformTabs?.loadRail?.() || JSON.parse(localStorage.getItem('rail') || '[]')
const rail = ref([...new Set([...savedRail, ...Object.keys(icons)])].filter(name => icons[name]))
let dragging
function moveButton(name) {
  if (!dragging || dragging === name) return
  const index = rail.value.indexOf(name)
  rail.value.splice(rail.value.indexOf(dragging), 1)
  rail.value.splice(index, 0, dragging)
  if (window.platformTabs?.saveRail) window.platformTabs.saveRail([...rail.value])
  else localStorage.setItem('rail', JSON.stringify(rail.value))
}
function choose(name) {
  if (name === '上传 PDF') picker.value.click()
  else if (name === '知识图谱') openGraph(!paper.value)
  else navigate(name)
}
const visited = ref(false)
const shelf = ref('文献搜索')
const ready = ref(false)
function navigate(name) {
  pdfOpen.value = false
  clearReport()
  shelf.value = name
  if (name === '平台聚合') visited.value = true
  window.scrollTo(0, 0)
}
function openFromShelf(id) {
  loadJob(id)
}
const view = ref(false),
  dataset = shallowRef(),
  picker = ref(),
  settings = ref(),
  job = ref('')
const query = ref(''),
  links = ref(''),
  online = ref(true),
  busy = ref(false),
  error = ref(''),
  message = ref('')
const results = shallowRef(),
  paper = shallowRef(),
  expanded = ref(false),
  percent = ref(null),
  localPdf = ref('')
const filter = ref(''),
  trail = ref([]),
  saving = ref(false)
const pdfOpen = ref(false),
  pdfSaving = ref(false),
  pdfInput = ref()
const hasPdf = computed(() =>
  !!(paper.value?.has_local_pdf || paper.value?.pdf || localPdf.value),
)
const pdfFrameUrl = computed(() =>
  job.value ? '/zreader/host.html?job=' + encodeURIComponent(job.value) : '',
)
const pdfDownloadUrl = computed(() =>
  paper.value?.has_local_pdf || paper.value?.pdf
    ? '/api/pdf/' + job.value + '?download=true'
    : localPdf.value,
)
const hasExternalPage = computed(() =>
  !!(
    paper.value?.doi ||
    paper.value?.arxiv ||
    paper.value?.openalex ||
    paper.value?.s2 ||
    paper.value?.urls?.some((u) => /^https?:/.test(u))
  ),
)
function openPdf() {
  if (!hasPdf.value) {
    pdfInput.value?.click()
    return
  }
  pdfOpen.value = true
}
async function attachPdf(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file || pdfSaving.value || !job.value) return
  const id = job.value
  pdfSaving.value = true
  error.value = ''
  try {
    const body = new FormData()
    body.append('file', file)
    const res = await fetch('/api/jobs/' + id + '/pdf', { method: 'POST', body })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw Error(data.detail || '原文 PDF 上传失败')
    if (job.value !== id) return
    paper.value = { ...paper.value, has_local_pdf: true }
    if (localPdf.value) {
      URL.revokeObjectURL(localPdf.value)
      localPdf.value = ''
    }
    pdfOpen.value = true
  } catch (e) {
    error.value = e.message
  } finally {
    pdfSaving.value = false
  }
}
function onPdfMessage(e) {
  if (e.origin !== location.origin) return
  if (e.data?.type === 'pt-reader-close') pdfOpen.value = false
  else if (e.data?.type === 'pt-reader-activity') bumpActive()
}
window.addEventListener('message', onPdfMessage)
onBeforeUnmount(() => window.removeEventListener('message', onPdfMessage))
watch(job, () => {
  pdfOpen.value = false
})
const filtered = computed(() =>
  (paper.value?.refs || []).filter(
    (x) => !filter.value || x.contexts.some((h) => h.intent === filter.value),
  ),
)
function uses(x) {
  return Object.keys(intents)
    .map((name) => ({
      name,
      count: x.contexts.filter((h) => h.intent === name).length,
    }))
    .filter((x) => x.count)
    .sort((a, b) => b.count - a.count)
}
const generating = ref(false)
async function analyzeContributions() {
  const id = job.value
  generating.value = true
  error.value = ''
  try {
    const response = await fetch('/api/contributions/' + id, { method: 'POST' })
    const data = await response.json()
    if (!response.ok) throw Error(data.detail)
    if (job.value === id) paper.value = { ...paper.value, contributions: data }
  } catch (e) {
    if (job.value === id) error.value = e.message
  } finally {
    generating.value = false
  }
}
async function collect() {
  const id = job.value
  saving.value = true
  try {
    error.value = ''
    const response = await fetch('/api/collection/' + id + '?saved=' + !paper.value.saved, {
      method: 'PUT',
    })
    if (!response.ok) throw Error()
    const data = await response.json()
    if (job.value === id) paper.value = { ...paper.value, saved: data.saved }
  } catch {
    error.value = '收藏更新失败，请重试'
  } finally {
    saving.value = false
  }
}
const laterPanel = ref(),
  later = ref([]),
  loadingLater = ref(false),
  more = ref(false)
const laterError = ref(''),
  latest = ref(false)
async function follow(sort, page = 1) {
  if (loadingLater.value) return
  const id = job.value
  loadingLater.value = true
  latest.value = sort
  laterError.value = ''
  if (page === 1) {
    later.value = []
    more.value = false
  }
  try {
    const r = await fetch('/api/followups/' + id + '?latest=' + sort + '&page=' + page)
    const data = await r.json()
    if (!r.ok) throw Error(data.detail)
    if (job.value !== id) return
    later.value.push(...data.items)
    more.value = data.more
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
    pdf: localPdf.value,
    scroll: window.scrollY,
    filter: filter.value,
    expanded: expanded.value,
    later: later.value,
    more: more.value,
    latest: latest.value,
    open: laterPanel.value?.open,
  })
  localPdf.value = ''
  query.value = x.openalex || x.doi || x.arxiv || x.title
  await submit()
  if (job.value === from && trail.value.length) localPdf.value = trail.value.pop().pdf
}
async function goBack() {
  if (trail.value.length) {
    const previous = trail.value.pop()
    localPdf.value = previous.pdf
    await loadJob(previous.id)
    if (job.value !== previous.id) return
    filter.value = previous.filter
    expanded.value = previous.expanded
    later.value = previous.later
    latest.value = previous.latest
    more.value = previous.more
    requestAnimationFrame(() => {
      if (laterPanel.value && previous.open) laterPanel.value.open = true
      window.scrollTo(0, previous.scroll)
    })
    return
  }
  if (shelf.value !== '文献搜索') return navigate(shelf.value)
  clearReport()
}
function light() {
  document.documentElement.dataset.theme = 'light'
  document.documentElement.lang = 'zh-CN'
  document.title = 'PaperThread · 论文阅读'
}
light()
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
  query.value = text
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
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function sendFile(body) {
  return new Promise((resolve, reject) => {
    const req = new XMLHttpRequest()
    req.open('POST', '/api/jobs')
    req.responseType = 'json'
    percent.value = 0
    req.upload.onprogress = (e) => {
      if (e.lengthComputable)
        percent.value = Math.round((100 * e.loaded) / e.total)
    }
    req.onload = () =>
      req.status === 202
        ? resolve(req.response)
        : reject(Error(req.response?.detail || '上传失败，请检查 PDF'))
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
  light()
}
function clearReport() {
  pdfOpen.value = false
  for (const item of trail.value) if (item.pdf) URL.revokeObjectURL(item.pdf)
  trail.value = []
  job.value = ''
  ready.value = false
  busy.value = false
  history.replaceState(null, '', location.pathname)
  if (localPdf.value) URL.revokeObjectURL(localPdf.value)
  localPdf.value = ''
  expanded.value = false
  results.value = paper.value = null
  query.value = links.value = error.value = ''
}
async function loadJob(id) {
  filter.value = laterError.value = ''
  later.value = []
  latest.value = expanded.value = more.value = loadingLater.value = false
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
      message.value = state.message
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
            fetch('/api/reading/' + id + '/open', { method: 'POST' }).catch(() => {})
          }
        } else if (response.status !== 409 || finished) throw Error('题录读取失败')
        previous = state.message
      }
      if (job.value !== id) return
      if (state.status === 'failed') throw Error(state.message)
      if (finished) {
        ready.value = true
        message.value = state.status === 'partial' ? '部分资料未获取，已保留可用结果' : ''
        return
      }
      await new Promise((resolve) => setTimeout(resolve, 800))
    }
  } catch (e) {
    if (job.value === id) {
      error.value = e.message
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
    !view.value &&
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
  if (!id || secs < 5) return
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
    pendingSec = Math.min(120, pendingSec + secs)
  }
}
const readingTimer = setInterval(() => {
  if (job.value !== trackedJob) {
    flushReadingTime()
    trackedJob = job.value
    pendingSec = 0
    lastActiveAt = Date.now()
  }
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
function upload(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (file) {
    navigate('文献搜索')
    localPdf.value = URL.createObjectURL(file)
    submit(file)
  }
}
async function submit(file) {
  if (busy.value || (!file && !query.value.trim())) return
  error.value = ''
  busy.value = true
  message.value = '正在提交'
  const source = job.value
  const body = new FormData()
  if (file) body.append('file', file)
  else body.append('query', query.value.trim())
  body.append('links', links.value)
  body.append('online', file ? online.value : true)
  try {
    if (!file && localPdf.value) {
      URL.revokeObjectURL(localPdf.value)
      localPdf.value = ''
    }
    const next = (
      file ? await sendFile(body) : await api('', { method: 'POST', body })
    ).id
    if (job.value !== source) return
    job.value = next
    message.value = '正在读取论文'
    percent.value = null
    loadJob(job.value)
  } catch (e) {
    error.value = e.message
    busy.value = false
  }
}
async function retryMissing() {
  const id = job.value
  ready.value = false
  try {
    const next = await api('/' + id + '/retry', { method: 'POST' })
    if (job.value === id) loadJob(next.id)
  } catch (e) {
    if (job.value === id) {
      ready.value = true
      error.value = e.message
    }
  }
}
async function openGraph(sample = false) {
  pdfOpen.value = false
  try {
    dataset.value = sample ? undefined : await api('/' + job.value + '/graph')
    if (!sample) {
      const { center, papers, names } = dataset.value
      for (const x of paper.value.refs) {
        if (papers[x.node]) {
          papers[x.node].uses = uses(x)
          papers[x.node].contexts = x.contexts
        }
      }
      // 只合并用户主动加载的后续研究，引用方向始终指向被引论文。
      for (const x of later.value) {
        if (papers[x.openalex]) {
          const refs = papers[x.openalex].refs
          if (x.openalex !== center && !refs.includes(center)) refs.push(center)
          continue
        }
        const row = (papers[x.openalex] = {
          title: x.title,
          year: x.year,
          urls: x.urls,
          refs: [center],
        })
        for (const layer of ['author', 'keyword']) {
          row[layer] = [
            ...new Set(
              x[layer + 's'].filter(Boolean).map((name) => {
                const key =
                  layer +
                  ':' +
                  name
                    .trim()
                    .toLowerCase()
                    .replace(/[^\p{L}\p{N}]/gu, '')
                names[key] = name
                return key
              }),
            ),
          ]
        }
      }
    }
    view.value = true
    window.scrollTo(0, 0)
  } catch (e) {
    error.value = e.message
  }
}
</script>

<template>
  <Graph v-if="view" :dataset="dataset" @back="back" />
  <div v-show="!view" class="reader">
    <div class="rail">
      <div class="brand">
        <svg viewBox="0 0 52 52" aria-hidden="true">
          <path fill="#94ded3" d="M2 13 31 3v34L2 47z" />
          <path fill="#19a999" d="M10 8 40 3v36L10 44z" />
          <path fill="#08776f" d="M18 5 49 10v36L18 41z" />
          <path
            stroke="white"
            stroke-width="2.7"
            stroke-linecap="round"
            d="m25 16 17 3m-17 5 17 3m-17 5 9 1.6"
          /></svg
        ><span>PaperThread</span>
      </div>
      <button v-for="name in rail" :key="name" :title="name" :aria-label="name"
        :class="{ import: name === '上传 PDF', chosen: shelf === name && !paper }"
        :disabled="name === '知识图谱' && !!paper && !ready"
        draggable="true" @dragstart="dragging = name" @dragend="dragging = null"
        @dragover.prevent @drop.prevent="moveButton(name)" @click="choose(name)">
        <component :is="icons[name]" /><span>{{ name }}</span>
      </button>
    </div>
    <input
      ref="picker"
      type="file"
      hidden
      accept="application/pdf"
      @change="upload"
    />
    <dialog ref="settings">
      <h2>更多选项</h2>
      <label
        >论文或代码链接<input v-model="links" placeholder="多个链接用空格分隔"
      /></label>
      <label class="check"
        ><input
          type="checkbox"
          v-model="online"
        />上传后联网补全书目和开放全文</label
      >
      <p>
        文献搜索会发送标题或标识符。若配置了大模型，还会发送贡献摘录与重点卡片。
      </p>
      <nav>
        <button class="primary" @click="settings.close()">完成</button>
      </nav>
    </dialog>
    <Platforms v-if="visited" v-show="shelf === '平台聚合'" />
    <div v-if="shelf !== '平台聚合'" class="workspace">
      <header>
        <button v-if="paper || results || trail.length" aria-label="返回" @click="goBack">
          <ArrowLeft :size="19" />
        </button>
        <strong>{{ paper ? '论文阅读' : results ? '检索结果' : shelf }}</strong>
        <span class="head-spacer"></span>
        <button v-if="paper" :disabled="!ready" class="primary" @click="openGraph()">
          <Network :size="17" />知识图谱
        </button>
        <button v-if="!paper" title="检索设置" aria-label="检索设置" @click="settings.showModal()"><SlidersHorizontal :size="18" /></button>
      </header>
      <p v-if="paper && message" class="stage" role="status">
        {{ message }}
        <button v-if="ready" @click="retryMissing">重新获取缺失资料</button>
      </p>
      <div v-if="busy" class="loading" role="status">
        <LoaderCircle :size="30" />{{
          percent !== null ? '上传 PDF　' + percent + '%' : message
        }}<progress v-if="percent !== null" :value="percent" max="100" />
      </div>
      <Results
        v-if="results && !paper"
        :key="results.query"
        :data="results"
        @search="search"
      />
      <div v-else-if="!paper && shelf === '文献搜索'" class="home">
        <form @submit.prevent="search(query)">
          <h2>检索学术文献</h2>
          <div class="lookup">
            <select v-model="mode" aria-label="检索方式">
              <option value="auto">自动</option>
              <option value="title">单篇</option>
              <option value="topic">主题</option>
            </select>
            <input
              v-model="query"
              aria-label="搜索论文"
              :placeholder="
                mode === 'topic'
                  ? '研究领域、关键词或问题'
                  : mode === 'title'
                    ? '论文标题、DOI 或平台 ID'
                    : '标题、DOI、平台 ID、领域或问题'
              "
              maxlength="500"
              :disabled="busy"
            />
            <button aria-label="搜索" :disabled="busy || !query.trim()">
              <ArrowRight :size="21" />
            </button>
          </div>
          <p>检索来源　OpenAlex、arXiv、Semantic Scholar、Crossref</p>
          <div class="examples">
            <h3>检索示例</h3>
            <button
              type="button"
              v-for="(text, kind) in {
                论文标题: 'Attention Is All You Need',
                'arXiv ID': '1706.03762',
                DOI: '10.1038/nature14539',
                研究主题: '深度学习',
              }"
              :key="kind"
              @click="mode = kind === '研究主题' ? 'topic' : 'auto'; query = text; search(text)"
            >
              <span>{{ kind }}</span>{{ text }}<ArrowRight :size="16" />
            </button>
          </div>
          <p v-if="error" role="alert">{{ error }}</p>
        </form>
      </div>
      <ShelfView
        v-else-if="!paper && (shelf === '我的文献' || shelf === '阅读历史')"
        :key="shelf"
        :mode="shelf"
        @open="openFromShelf"
        @upload="picker.click()"
        @go-search="navigate('文献搜索')"
      />
      <article v-else>
        <div class="titleblock">
          <small
            >{{ paper.venue }}　{{ paper.date || paper.year }}　{{
              paper.cited != null
                ? '被引 ' + paper.cited.toLocaleString() + ' 次'
                : ''
            }}</small
          >
          <h1>{{ paper.title }}</h1>
          <div class="authors">
            {{ paper.authors?.join('　') || '作者未提供' }}
          </div>
          <p>{{ paper.institutions.join('　') }}</p>
        </div>
        <dl>
          <dt>摘要</dt>
          <dd>{{ paper.abstract || '未获取到原文摘要' }}</dd>
          <dt>{{ paper.keyword_source === 'title' ? '标题词' : '关键词' }}</dt>
          <dd class="authors">{{ paper.keywords?.join('； ') || '未提供' }}</dd>
          <template v-if="paper.doi"
            ><dt>DOI</dt>
            <dd>{{ paper.doi }}</dd></template
          >
        </dl>
        <nav class="actions">
          <button :disabled="saving" :aria-pressed="paper.saved" @click="collect">
            <LibraryBig :size="16" />{{ paper.saved ? '移出我的文献' : '加入我的文献' }}
          </button>
          <button
            v-if="hasPdf"
            class="read-pdf"
            title="在软件内使用内置阅读器阅读原文（支持高亮、批注、缩放与搜索）"
            @click="openPdf"
          >
            <BookOpen :size="16" />阅读 PDF
          </button>
          <button
            class="attach-pdf"
            :class="{ primary: !hasPdf }"
            :disabled="pdfSaving"
            title="重新关联本地 PDF 原件，不影响分析结果、标签、分组和备注"
            @click="pdfInput.click()"
          >
            <Upload :size="15" />{{
              pdfSaving
                ? '正在保存原文…'
                : paper.has_local_pdf
                  ? '更换原文'
                  : '补传原文 PDF'
            }}
          </button>
          <input
            ref="pdfInput"
            type="file"
            accept="application/pdf"
            style="display: none"
            @change="attachPdf"
          />
          <a
            v-if="hasPdf"
            :href="pdfDownloadUrl"
            download="paper.pdf"
            ><Download :size="16" />下载 PDF</a
          >
          <a
            v-if="hasExternalPage"
            :href="referenceUrl(paper)"
            target="_blank"
            rel="noopener"
            ><ExternalLink :size="16" />外部来源</a
          >
          <a
            v-else-if="paper.oa?.some((u) => u?.startsWith('https://'))"
            :href="paper.oa.find((u) => u?.startsWith('https://'))"
            target="_blank"
            rel="noopener"
            >开放 PDF 来源</a
          >
          <span v-if="paper.has_local_pdf" class="pdf-saved-note">本地原文已保存</span>
          <span v-else-if="!hasPdf" class="pdf-saved-note">未获取到开放全文，可补传本地 PDF 直接阅读</span>
        </nav>
        <h2 v-if="ready || paper.claims.length">核心贡献</h2>
        <div v-if="ready" class="uses">
          <button class="link" :disabled="generating" @click="analyzeContributions">
            {{ generating ? 'DeepSeek Flash 分析中…' : paper.contributions.length ? '重新分析' : '使用 DeepSeek Flash 分析' }}
          </button>
          <small>点击后将正文或摘要、参考文献题名和摘要发送给 DeepSeek</small>
        </div>
        <div class="note" v-for="(item,i) in paper.contributions" :key="i">
          <strong>{{ i + 1 }} · {{ item.title }}</strong>
          <p><small>作者原文　{{ item.quote.page ? '第 '+item.quote.page+' 页' : '摘要' }}</small></p>
          <p>{{ item.quote.text }}</p>
          <template v-if="item.related.length">
            <small>相关参考文献 · AI 关联</small>
            <div v-for="r in item.related" :key="r">
              <button class="link" @click="explore(paper.refs[r])">
                [{{ paper.refs[r].numbers?.[0] || r+1 }}] {{ paper.refs[r].title }} →
              </button>
            </div>
          </template>
          <p><small>AI 补充 · DeepSeek Flash</small></p>
          <p>{{ item.explanation }}</p>
        </div>
        <template v-if="!paper.contributions.length && paper.claims.length">
          <div class="note" v-for="(claim, i) in paper.claims" :key="i">
            <small>{{ claim.page ? '第 ' + claim.page + ' 页 · ' : '' }}{{ claim.section }}</small>
            <p>{{ claim.text }}</p>
            <details v-if="claim.related.length">
              <summary>同句引用 · {{ claim.related.length }}</summary>
              <div v-for="r in claim.related" :key="r">
                <button class="link" @click="explore(paper.refs[r])">
                  [{{ paper.refs[r].numbers?.[0] || r + 1 }}] {{ paper.refs[r].title }} →
                </button>
                <p v-if="paper.refs[r].abstract">{{ paper.refs[r].abstract }}</p>
              </div>
            </details>
          </div>
          <div class="note" v-if="paper.synthesis">
            <strong>AI 解读</strong>
            <p>{{ paper.synthesis }}</p>
            <small v-for="(title, i) in paper.card_titles" :key="i"
              >[R{{ i + 1 }}] {{ title }}<br
            /></small>
          </div>
        </template>
        <h2>参考文献 <span>{{ paper.refs.length }}</span></h2>
        <div class="uses" v-if="paper.refs.some((x) => uses(x).length)">
                  <button :aria-pressed="!filter" @click="filter=''; expanded=false">全部</button>
                  <button v-for="(color,name) in intents" :key="name" :style="{color}"
                    :aria-pressed="filter===name" @click="filter=name; expanded=false">
                    {{ name }} {{ paper.refs.filter(x=>x.contexts.some(h=>h.intent===name)).length }}
                  </button>
                </div>
        <ol>
                  <li v-for="x in filtered.slice(0, expanded ? undefined : 10)" :key="x.node"
                      :value="x.numbers?.[0] || paper.refs.indexOf(x)+1">
                    <a :href="referenceUrl(x)" target="_blank" rel="noopener">{{ x.title }} <ExternalLink :size="14"/></a>
                    <small>{{ x.authors?.slice(0,3).join('，') }}　{{ x.year }}</small>
                    <div class="uses">
                      <span class="tag" v-for="u in uses(x)" :key="u.name" :style="{color:intents[u.name]}">{{ u.name }} × {{ u.count }}</span>
                      <button @click="explore(x)">阅读详情 →</button>
                    </div>
                    <details v-if="x.contexts.length">
                      <summary>查看 {{ x.contexts.length }} 处正文引用</summary>
                      <div class="note" v-for="(h,i) in x.contexts" :key="i">
                        <small :style="{color:intents[h.intent]}">{{ h.intent }}　{{ h.page ? '第 '+h.page+' 页' : '' }} {{ h.section }}</small>
                        <p>{{ h.text }}</p>
                      </div>
                    </details>
                    <details v-if="x.abstract"><summary>文献摘要</summary>{{ x.abstract }}</details>
                  </li>
                </ol>
        <button v-if="filtered.length > 10" class="expand" @click="expanded = !expanded">
                  {{ expanded ? '收起参考文献' : '展开其余 '+(filtered.length-10)+' 篇' }}
                </button>
        <details
          ref="laterPanel"
          v-if="ready && (paper.openalex || paper.doi)"
          @toggle="$event.target.open && !later.length && follow(latest)"
        >
                  <summary>后续研究 · 联网查看引用本文的论文</summary>
                  <div class="uses">
                    <button :disabled="loadingLater" :aria-pressed="!latest" @click="follow(false)">高被引</button>
                    <button :disabled="loadingLater" :aria-pressed="latest" @click="follow(true)">最新发表</button>
                  </div>
                  <ol><li v-for="x in later" :key="x.openalex">
                    <button class="link" @click="explore(x)">{{ x.title }}</button>
                    <small>{{ x.year }} {{ x.cited == null ? '' : '· 被引 '+x.cited+' 次' }}</small>
                  </li></ol>
                  <p v-if="loadingLater">正在查询 OpenAlex…</p>
                  <p v-else-if="laterError">{{ laterError }}</p>
                  <p v-else-if="!later.length">OpenAlex 暂无后续研究</p>
                  <button class="expand" v-if="more && !loadingLater" @click="follow(latest, later.length/10+1)">查看更多</button>
                </details>
      </article>
      <p v-if="(paper || results) && error" role="alert">{{ error }}</p>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="pdfOpen && hasPdf" class="pdf-reader-overlay" role="dialog" aria-label="原文 PDF 阅读器">
      <header class="pdf-reader-bar">
        <button class="pdf-back" title="关闭内置阅读器，返回论文详情" @click="pdfOpen = false">
          <ArrowLeft :size="16" />返回论文详情
        </button>
        <strong :title="paper.title">{{ paper.title }}</strong>
        <a :href="pdfDownloadUrl" download="paper.pdf" class="pdf-dl">
          <Download :size="15" />下载 PDF
        </a>
      </header>
      <iframe
        :src="pdfFrameUrl"
        class="pdf-frame"
        title="内置 PDF 阅读器"
        allow="fullscreen"
      ></iframe>
    </div>
  </Teleport>
</template>

<style scoped>
.brand {
  margin-right: auto;
}
form,
article,
[role='alert'] {
  max-width: 720px;
  margin: 32px auto 0;
  padding: 0 24px 24px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
article {
  max-width: 900px;
}
h1 {
  font-size: clamp(26px, 4vw, 38px);
  line-height: 1.25;
  margin: 14px 0;
}
p {
  color: var(--muted);
  margin: 6px 0 18px;
}
small,
a {
  color: var(--blue);
}

.reader {
  --blue: #087e74;
  --line: #e3e9ed;
  --wash: #e9f2f3;
  --ink: #1b3441;
  --muted: #5d7380;
  display: grid;
  grid-template-columns: 206px minmax(0, 1fr);
}
.rail {
  background: #f4f7f9;
  position: sticky;
  top: 0;
  height: 100dvh;
  border-right: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  padding: 0 14px 18px;
  gap: 4px;
  overflow: auto;
}
.rail .brand {
  height: 68px;
  flex: none;
  padding: 0 7px;
  gap: 9px;
  color: #173643;
  font-size: 20px;
}
.brand svg {
  width: 30px;
}
.rail button {
  font-size: 14px;
  font-weight: 500;
  gap: 12px;
  padding: 12px 14px;
  color: #415966;
  border-radius: 7px;
}
.rail button :deep(svg) {
  width: 18px;
  height: 18px;
}
.rail .import {
  justify-content: center;
  color: white;
  background: #087e74;
  margin: 12px 2px 5px;
  gap: 7px;
}
.rail .import:hover,
.primary:hover {
  background: #076c63;
  color: white;
}
.rail .chosen {
  color: #047368;
  background: #dcefeb;
  font-weight: 650;
}
.group {
  font-size: 12px;
  font-weight: 550;
  color: #6c8290;
  margin: 24px 14px 6px;
}
.spacer {
  flex: 1;
}
.workspace {
  min-width: 0;
}
.workspace header {
  padding: 0 24px;
  gap: 12px;
  height: 68px;
}
.workspace header strong {
  font-size: 18px;
}
.workspace header small {
  margin-left: auto;
  font-size: 12px;
  color: #657987;
}
.home form {
  margin: 32px 0;
  max-width: 870px;
}
.home p {
  font-size: 13px;
  margin: 18px 0;
}
@media (max-width: 850px) {
  .reader {
    grid-template-columns: 58px minmax(0, 1fr);
  }
  .rail {
    padding: 0 6px 14px;
  }
  .rail span,
  .group {
    display: none;
  }
  .rail .brand {
    padding: 0 8px;
  }
  .workspace header {
    padding: 0 14px;
  }
  .workspace header strong {
    font-size: 16px;
  }
}
.lookup {
  display: flex;
  align-items: center;
  gap: 14px;
  background: white;
  border: 1px solid #cddeda;
  border-radius: 9px;
  padding: 9px 10px 9px 22px;
  box-shadow:
    0 10px 34px #22594e0d,
    0 2px 5px #183a3306;
  color: #688580;
}
.lookup:focus-within {
  border-color: #189586;
  box-shadow: 0 0 0 4px #12998415;
}
.lookup select {
  font: inherit;
  color: #086c64;
  background: white;
  border: 0;
  border-right: 1px solid #d6e2df;
  padding: 5px 8px 5px 0;
}
.lookup input {
  flex: 1;
  min-width: 0;
  font-size: 16px;
}
.lookup input::placeholder {
  color: #75868b;
}
.lookup button {
  border-radius: 7px;
  background: #08776f;
  color: white;
  padding: 11px;
}
.lookup button:hover {
  background: #065e58;
}
.examples {
  margin-top: 38px;
}
.examples button {
  width: 100%;
  text-align: left;
  border-top: 1px solid var(--line);
  border-radius: 0;
  padding: 16px 8px;
}
.examples span {
  color: var(--muted);
  min-width: 84px;
}
.examples svg {
  margin-left: auto;
  flex: none;
  color: #08776f;
}
form p {
  margin: 22px auto 0;
  padding: 0;
}
dialog {
  width: min(92%, 410px);
  border: 0;
  border-radius: 20px;
  padding: 26px;
  color: var(--ink);
  background: white;
}
dialog::backdrop {
  background: #16343b33;
}
dialog h2 {
  margin-top: 0;
  font: 600 20px system-ui;
}
dialog input:not([type]) {
  border: 1px solid #cadbd7;
  border-radius: 8px;
  margin: 8px 0 18px;
  padding: 0 10px;
}
dialog nav {
  justify-content: space-between;
  margin-bottom: 0;
}
@media (max-width: 480px) {
  .lookup {
    gap: 8px;
    padding: 7px 7px 7px 14px;
  }
  .lookup input {
    font-size: 14px;
  }
  .lookup button {
    padding: 8px;
  }
}
.check,
nav {
  display: flex;
  align-items: center;
  gap: 12px;
}
.check input {
  width: 16px;
  height: 16px;
  margin: 0;
}
dialog p {
  font-size: 12px;
}
.primary {
  background: #087e74;
  color: white;
  padding: 11px 20px;
  border-radius: 9px;
  justify-content: center;
  font-weight: 600;
}

button:disabled {
  opacity: 0.55;
  cursor: default;
}
nav {
  margin: 20px 0;
  flex-wrap: wrap;
  gap: 24px;
}
[role='alert'] {
  color: var(--gold);
  margin-top: 0;
}

.reader {
  background: white;
  color: #16343b;
  min-height: 100dvh;
  font-family: system-ui, 'PingFang SC', sans-serif;
}
.stage { margin: 12px 24px; }
.stage { color: #08776f; font-size: 14px; }
.head-spacer { flex: 1; }
.loading {
  position: fixed;
  inset: 0;
  z-index: 9;
  background: #ffffffef;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 16px;
  color: #08776f;
  font-size: 17px;
}
.loading svg {
  animation: spin 0.9s linear infinite;
}
progress {
  accent-color: #08776f;
  width: min(320px, 80vw);
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .loading svg {
    animation: none;
  }
}
article {
  max-width: 1020px;
  font-size: 16px;
  line-height: 1.9;
}
.titleblock {
  text-align: left;
  margin-bottom: 32px;
}
.titleblock small {
  display: block;
  color: #566f77;
}
.titleblock h1 {
  font-size: clamp(25px, 3vw, 36px);
  line-height: 1.45;
  margin: 14px 0 20px;
}
.authors,
article a {
  color: #08776f;
}
dl {
  display: grid;
  grid-template-columns: 4em minmax(0, 1fr);
  gap: 14px;
}
dt {
  font-weight: 650;
}
dd {
  margin: 0;
  color: #425565;
}
.uses {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0;
  align-items: center;
}
.uses button,
.tag {
  font-size: 13px;
  padding: 5px 10px;
  border-radius: 7px;
  background: #eff4f6;
}
.uses button[aria-pressed='true'] {
  box-shadow: inset 0 0 0 1.5px currentColor;
}
details {
  margin: 10px 0;
  line-height: 1.65;
}
summary,
.link {
  cursor: pointer;
  color: #08776f;
  font-size: 14px;
}
.note {
  padding: 12px 16px;
  background: #f4f8f8;
  border-left: 3px solid #14998a;
  margin: 10px 0;
  overflow-wrap: anywhere;
}
.note p {
  margin: 4px 0;
  white-space: pre-wrap;
}
.actions {
  flex-wrap: wrap;
  padding: 20px 0;
  border-block: 1px solid #dae3e5;
  margin: 32px 0;
  gap: 18px;
}
.actions a {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.actions .read-pdf {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: #08776f;
  color: #ffffff;
  padding: 10px 20px;
  border-radius: 8px;
  font-weight: 600;
}
.actions .read-pdf:hover {
  background: #065e58;
  color: #ffffff;
}
.actions .attach-pdf {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 14px;
  border: 1px solid #cfe2de;
  border-radius: 8px;
  color: #08776f;
  font-size: 13px;
}
.actions .attach-pdf:hover {
  background: #edf7f5;
}
.actions .attach-pdf.primary {
  background: #08776f;
  border-color: #08776f;
  color: #ffffff;
  font-weight: 600;
}
.pdf-saved-note {
  font-size: 12px;
  color: #6a7f8a;
}
.pdf-reader-overlay {
  position: fixed;
  inset: 0;
  z-index: 3000;
  background: #ffffff;
  display: flex;
  flex-direction: column;
}
.pdf-reader-bar {
  height: 46px;
  flex: none;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 16px;
  border-bottom: 1px solid #dfe8ea;
  background: #ffffff;
}
.pdf-reader-bar strong {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  color: #2a4653;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pdf-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #eaf6f3;
  color: #08776f;
  font-weight: 600;
  font-size: 13px;
  padding: 6px 12px;
  border-radius: 6px;
}
.pdf-back:hover {
  background: #d9efe9;
}
.pdf-dl {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 13px;
  color: #08776f;
  white-space: nowrap;
}
.pdf-frame {
  flex: 1;
  width: 100%;
  border: 0;
  display: block;
}
header .primary {
  margin-left: auto;
  background: #08776f;
  padding: 12px 22px;
}
article h2 {
  font: 650 22px system-ui;
}
h2 span,
li small {
  color: #687883;
  font-size: 14px;
}
li {
  padding: 10px 0;
  border-bottom: 1px solid #edf1f3;
}
li a {
  display: block;
}
li svg {
  vertical-align: middle;
}
.expand {
  margin: 18px auto;
  padding: 8px 20px;
  background: #e4f4f0;
  color: #08776f;
}
@media (max-width: 600px) {
  header .primary {
    padding: 10px;
    font-size: 13px;
  }
  .return {
    display: none;
  }
  article {
    padding: 0 18px;
  }
  dl {
    display: block;
  }
  dt {
    margin-top: 12px;
  }
  .lookup input {
    font-size: 13px;
  }
}
</style>
