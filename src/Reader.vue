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
  PanelRight,
} from '@lucide/vue'
import ChatPanel from './ChatPanel.vue'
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
const uploaded = ref(false), recent = ref([])
const visited = ref(false)
const shelf = ref('文献搜索')
const ready = ref(false)
function navigate(name) {
  pdfOpen.value = false
  clearReport()
  uploaded.value = false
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
  percent = ref(null)
const trail = ref([]),
  saving = ref(false)
const pdfOpen = ref(false), chatOpen = ref(true), chatWidth = ref(340)
watch(() => shelf.value === '文献搜索' && !paper.value && !results.value, async show => {
  if (!show) return
  try {
    const response = await fetch('/api/reading')
    if (response.ok) recent.value = (await response.json()).slice(0, 4)
  } catch { recent.value = [] }
}, { immediate:true })
function resizeChat(e) {
  if (e.currentTarget.hasPointerCapture(e.pointerId))
    chatWidth.value = Math.max(250, Math.min(innerWidth * 0.46, innerWidth - e.clientX))
}
const hasPdf = computed(() =>
  !!(paper.value?.has_local_pdf || paper.value?.pdf),
)
const pdfFrameUrl = computed(() =>
  job.value ? '/zreader/host.html?job=' + encodeURIComponent(job.value) : '',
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
function openPdf() {
  if (!hasPdf.value) {
    error.value = '当前来源未提供可直接阅读的 PDF'
    return
  }
  chatOpen.value = true
  pdfOpen.value = true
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
const later = ref([]), loadingLater = ref(false), laterError = ref('')
async function follow() {
  const id = job.value
  loadingLater.value = true
  laterError.value = ''
  try {
    const r = await fetch('/api/followups/' + id)
    const data = await r.json()
    if (!r.ok) throw Error(data.detail)
    if (job.value === id) later.value = data.items.slice(0,10)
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
  trail.value = []
  job.value = ''
  ready.value = false
  busy.value = false
  history.replaceState(null, '', location.pathname)
  results.value = paper.value = null
  query.value = links.value = error.value = ''
}
async function refreshContributions(id) {
  while (job.value === id && paper.value?.ai_pending) {
    await new Promise(resolve => setTimeout(resolve, 1800))
    if (job.value !== id) return
    try {
      const response = await fetch('/api/paper/' + id)
      if (!response.ok) throw Error()
      const { contributions, ai_pending } = await response.json()
      if (job.value === id && paper.value) paper.value = { ...paper.value, contributions, ai_pending }
    } catch {
      if (job.value === id && paper.value) paper.value = { ...paper.value, ai_pending:false }
      return
    }
  }
}
async function loadJob(id) {
  laterError.value = ''
  later.value = []
  loadingLater.value = false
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
        message.value = ''
        if (paper.value.online && (paper.value.openalex || paper.value.doi)) follow()
        if (paper.value.ai_pending) refreshContributions(id)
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
    const next = (
      file ? await sendFile(body) : await api('', { method: 'POST', body })
    ).id
    if (job.value !== source) return
    if (file) {
      percent.value = null
      navigate('我的文献')
      uploaded.value = true
      return
    }
    job.value = next
    message.value = '正在读取论文'
    percent.value = null
    loadJob(job.value)
  } catch (e) {
    error.value = e.message
    busy.value = false
  }
}
async function openGraph(sample = false) {
  pdfOpen.value = false
  try {
    dataset.value = sample ? undefined : await api('/' + job.value + '/graph')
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
        开启后会将上传论文正文、书目和摘要发送给 DeepSeek 分析贡献。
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
        <button v-if="paper" :disabled="!ready" @click="openGraph()">
          <Network :size="17" />知识图谱
        </button>
        <button v-if="paper" class="primary" :disabled="!hasPdf" :title="hasPdf ? '打开原文 PDF' : '当前来源未提供可阅读的 PDF'" @click="openPdf"><BookOpen :size="17"/>进入阅读</button>
        <button v-if="!paper" title="检索设置" aria-label="检索设置" @click="settings.showModal()"><SlidersHorizontal :size="18" /></button>
      </header>
      <p v-if="uploaded && !paper" class="stage" role="status">已加入我的文献</p>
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
          <p>输入论文标题、标识符或研究问题，查找原文与相关研究。</p>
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
          <div class="examples" v-if="recent.length">
            <h3>继续阅读</h3>
            <button v-for="x in recent" :key="x.id" type="button" @click="openFromShelf(x.id)">
              <BookOpen :size="16"/>{{ x.title }}
            </button>
          </div>
          <div class="examples samples">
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
      />
      <article v-else>
        <div class="titleblock">
          <h1>{{ paper.title }}</h1>
          <div class="authors">
            {{ paper.authors?.join('　') || '作者未提供' }}
          </div>
          <p v-if="paper.institutions.length">{{ paper.institutions.join('　') }}</p>
          <small>{{ [paper.venue, paper.cited != null ? '被引 '+paper.cited.toLocaleString()+' 次' : '', paper.arxiv ? 'arXiv '+paper.arxiv : ''].filter(Boolean).join(' · ') }}</small>
        </div>
        <dl>
          <dt>摘要</dt>
          <dd>{{ paper.abstract || '未获取到原文摘要' }}</dd>
          <dt>关键词</dt>
          <dd class="authors">{{ paper.keywords?.join('； ') || '未提供' }}{{ paper.keyword_source === 'title' ? '（从标题提取）' : '' }}</dd>
          <dt>DOI</dt><dd>{{ paper.doi || '未收录' }}</dd>
          <dt>发表时间</dt><dd>{{ paper.date || paper.year || '未收录' }}</dd>
        </dl>
        <nav class="actions">
          <button :disabled="saving" :aria-pressed="paper.saved" @click="collect">
            <LibraryBig :size="16" />{{ paper.saved ? '移出我的文献' : '加入我的文献' }}
          </button>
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
        <h2>论文贡献</h2>
        <p v-if="paper.ai_pending || generating">DeepSeek Flash 正在分析论文贡献…</p>
        <p v-else-if="!ready && !error">正在解析论文…</p>
        <button v-else-if="ready" class="link" @click="analyzeContributions">{{ paper.contributions.length ? '重新分析' : '使用 DeepSeek Flash 分析贡献' }}</button>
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
        <div class="bibliography">
          <div v-for="(list,label) in {'参考文献':paper.refs, '施引文献':later}" :key="label">
            <h2>{{ label }}</h2>
            <p v-if="label==='施引文献' && loadingLater">正在查询…</p>
            <button v-else-if="label==='施引文献' && laterError" class="link" @click="follow">查询失败，重新加载</button>
            <button v-else-if="label==='施引文献' && !paper.online && !list.length && (paper.openalex || paper.doi)" class="link" @click="follow">联网查询施引文献</button>
            <p v-else-if="!list.length">暂无{{ label }}</p>
            <button v-for="(x,i) in list.slice(0,10)" :key="x.node || x.openalex || i" class="citation" :title="x.title" @click="explore(x)">
              <span>[{{ x.numbers?.[0] || i+1 }}]</span><span>{{ x.title }}{{ x.year ? ' · '+x.year : '' }}</span>
            </button>
          </div>
        </div>
      </article>
      <p v-if="(paper || results) && error" role="alert">{{ error }}</p>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="pdfOpen && hasPdf && paper" class="pdf-reader-overlay" role="dialog" aria-label="原文 PDF 阅读器">
      <header class="pdf-reader-bar">
        <button class="pdf-back" title="关闭内置阅读器，返回论文详情" @click="pdfOpen = false">
          <ArrowLeft :size="16" />返回论文详情
        </button>
        <strong :title="paper.title">{{ paper.title }}</strong>
        <button :aria-pressed="chatOpen" title="展开或折叠 AI 对话" @click="chatOpen=!chatOpen"><PanelRight :size="17"/>AI 对话</button>
        <a :href="pdfDownloadUrl" download="paper.pdf" class="pdf-dl">
          <Download :size="15" />下载 PDF
        </a>
      </header>
      <div class="reading-area">
      <iframe
        :src="pdfFrameUrl"
        class="pdf-frame"
        title="内置 PDF 阅读器"
        allow="fullscreen"
      ></iframe>
      <div v-show="chatOpen" class="split" role="separator" aria-label="调整对话栏宽度" aria-orientation="vertical"
        @pointerdown="$event.currentTarget.setPointerCapture($event.pointerId)" @pointermove="resizeChat"></div>
      <ChatPanel v-show="chatOpen" :style="{width:'min('+chatWidth+'px,46vw)'}" :job="job"/>
      </div>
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
  max-width: 1020px;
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
  font:600 18px system-ui;
  margin:0;
}
.workspace header small {
  margin-left: auto;
  font-size: 12px;
  color: #657987;
}
.home form {
  margin: clamp(28px,7vh,80px) auto;
  max-width: 850px;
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
  margin-right: 4px;
  flex: 0 0 86px;
  padding: 5px 12px 5px 0;
}
.lookup input {
  flex: 1;
  min-width: 0;
  padding-left: 4px;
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
  font-size: 16px;
  line-height: 1.9;
}
.titleblock {
  text-align: center;
  margin-bottom: 32px;
}
.titleblock small {
  display: block;
  color: #566f77;
}
.titleblock .authors { font-size:17px; margin: 0 auto 8px; max-width: 780px }
.titleblock h1 {
  font-family: Georgia, "Songti SC", SimSun, serif;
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
.note strong { font:600 17px/1.6 system-ui; color:#143c40 }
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
.home h2 { font-size:30px; margin:0; letter-spacing:-.6px }
.samples { display:grid; grid-template-columns:1fr 1fr; column-gap:26px }
.samples h3 { grid-column:1/-1 }
.examples:not(.samples) svg { margin:0 7px 0 0 }
.bibliography { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:32px; margin:24px 0 }
.citation { width:100%; align-items:baseline; text-align:left; font-size:14px; line-height:1.5; border-top:1px solid var(--line); border-radius:0; padding:12px 4px }
.citation span:first-child { color:#08776f; min-width:26px }
.citation span:last-child { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden }
.reading-area { display:flex; flex:1; min-height:0 }
.split { flex:none; width:6px; cursor:col-resize; touch-action:none; background:#e8eeee }
.split:hover,.split:active { background:#119486 }
@media(max-width:760px) { .bibliography,.samples { grid-template-columns:1fr } }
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
  font:600 13px system-ui;
  margin:0;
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
  min-width: 0;
  border: 0;
  display: block;
}
header .primary {
  background: #08776f;
  padding: 12px 22px;
}
article h2 {
  font: 650 22px system-ui;
}
@media (max-width: 600px) {
  header .primary {
    padding: 10px;
    font-size: 13px;
  }
  .samples span { min-width:60px }
  .workspace header { gap:7px }
  .workspace header strong { font-size:14px }
  .workspace header:has(.primary) strong { display:none }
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
