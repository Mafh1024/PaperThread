<script setup>
import { ref, shallowRef } from 'vue'
import {
  Layers,
  Upload,
  SlidersHorizontal,
  ArrowRight,
  Network,
  Download,
  LoaderCircle,
  ExternalLink,
} from '@lucide/vue'
import Results from './Results.vue'
import Graph from './App.vue'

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
  history.replaceState(null, '', location.pathname)
  if (localPdf.value) URL.revokeObjectURL(localPdf.value)
  localPdf.value = ''
  expanded.value = false
  results.value = paper.value = null
  query.value = links.value = error.value = ''
}
async function loadJob() {
  busy.value = true
  try {
    while (true) {
      const state = await api('/' + job.value)
      message.value = state.message
      if (state.status === 'failed') throw Error(state.message)
      if (['done', 'partial'].includes(state.status)) break
      await new Promise((resolve) => setTimeout(resolve, 800))
    }
    const response = await fetch('/api/paper/' + job.value)
    if (!response.ok) throw Error('题录读取失败，请重新检索')
    paper.value = await response.json()
    window.scrollTo(0, 0)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
const savedJob = new URLSearchParams(location.search).get('job')
if (/^[a-f0-9]{32}$/.test(savedJob)) {
  job.value = savedJob
  loadJob()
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
    if (localPdf.value) URL.revokeObjectURL(localPdf.value)
    localPdf.value = URL.createObjectURL(file)
    submit(file)
  }
}
async function submit(file) {
  if (busy.value || (!file && !query.value.trim())) return
  error.value = ''
  busy.value = true
  message.value = '正在提交'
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
    job.value = (
      file ? await sendFile(body) : await api('', { method: 'POST', body })
    ).id
    message.value = '正在读取论文'
    percent.value = null
    history.replaceState(null, '', '?job=' + job.value)
    await loadJob()
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
async function openGraph(sample = false) {
  try {
    dataset.value = sample ? undefined : await api('/' + job.value + '/graph')
    view.value = true
    window.scrollTo(0, 0)
  } catch (e) {
    error.value = e.message
  }
}
</script>

<template>
  <Graph v-if="view" :dataset="dataset" @back="back" />
  <div v-else class="reader">
    <header v-if="paper || results">
      <button class="brand" @click="clearReport"><Layers />PaperThread</button>
      <button class="return" @click="clearReport">返回首页</button>
      <button v-if="paper" class="primary" @click="openGraph()">
        <Network :size="20" />3D 分层知识图谱
      </button>
    </header>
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
    <div v-else-if="!paper" class="home">
      <button
        class="options"
        aria-label="更多选项"
        title="更多选项"
        :disabled="busy"
        @click="settings.showModal()"
      >
        <SlidersHorizontal :size="20" />
      </button>
      <dialog ref="settings">
        <h2>更多选项</h2>
        <label
          >论文或代码链接<input
            v-model="links"
            placeholder="多个链接用空格分隔"
        /></label>
        <label class="check"
          ><input
            type="checkbox"
            v-model="online"
          />上传后联网补全书目和开放全文</label
        >
        <p>
          联网检索会发送标题或标识符。若配置了大模型，还会发送贡献摘录与重点卡片。
        </p>
        <nav>
          <button @click="openGraph(true)">样本图谱</button
          ><button class="primary" @click="settings.close()">完成</button>
        </nav>
      </dialog>
      <form @submit.prevent="search(query)">
        <h1>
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
          >PaperThread
        </h1>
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
        <input
          ref="picker"
          type="file"
          hidden
          accept="application/pdf"
          @change="upload"
        />
        <button
          type="button"
          class="upload"
          :disabled="busy"
          @click="picker.click()"
        >
          <Upload :size="18" />上传 PDF
        </button>

        <p v-if="error" role="alert">{{ error }}</p>
      </form>
    </div>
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
        <a
          :href="localPdf || referenceUrl(paper)"
          target="_blank"
          rel="noopener"
          ><ExternalLink :size="16" />查看原文</a
        >
        <a
          v-if="localPdf || paper.pdf"
          :href="localPdf || '/api/pdf/' + job"
          target="_blank"
          download="paper.pdf"
          ><Download :size="16" />下载 PDF</a
        >
        <a
          v-else-if="paper.oa?.some((u) => u?.startsWith('https://'))"
          :href="paper.oa.find((u) => u?.startsWith('https://'))"
          target="_blank"
          >开放 PDF 来源</a
        >
        <span v-else>暂无开放 PDF</span>
      </nav>
      <h2>
        参考文献 <span>{{ paper.refs.length }}</span>
      </h2>
      <ol>
        <li
          v-for="(x, i) in paper.refs.slice(0, expanded ? undefined : 10)"
          :key="i"
        >
          <a :href="referenceUrl(x)" target="_blank" rel="noopener"
            >{{ x.title }} <ExternalLink :size="14"
          /></a>
          <small>{{ x.authors?.slice(0, 3).join('，') }}　{{ x.year }}</small>
        </li>
      </ol>
      <button
        v-if="paper.refs.length > 10"
        class="expand"
        @click="expanded = !expanded"
      >
        {{
          expanded
            ? '收起参考文献'
            : '展开其余 ' + (paper.refs.length - 10) + ' 篇'
        }}
      </button>
    </article>
    <p v-if="(paper || results) && error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.brand {
  margin-right: auto;
}
form,
article,
[role='alert'] {
  max-width: 720px;
  margin: 6vh auto 0;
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
.home {
  --ink: #16343b;
  --muted: #566f77;
  --wash: #e4f4f1;
  --gold: #ad4526;
  color-scheme: light;
  color: var(--ink);
  min-height: 100dvh;
  display: grid;
  place-items: center;
  background:
    radial-gradient(ellipse at 50% 0%, #eaf8f5, transparent 64%), #fafcfb;
}
.options {
  position: absolute;
  right: 24px;
  top: 22px;
  padding: 12px;
  color: #537370;
}
form {
  width: min(100%, 720px);
  margin: 0;
  padding: 24px clamp(16px, 4vw, 30px) 15vh;
  text-align: center;
}
.home h1 {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  font:
    600 clamp(34px, 6vw, 52px) Georgia,
    serif;
  letter-spacing: -0.045em;
  margin: 0 0 36px;
}
h1 svg {
  width: 1.06em;
}
.lookup {
  display: flex;
  align-items: center;
  gap: 14px;
  background: white;
  border: 1px solid #cddeda;
  border-radius: 36px;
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
  border-radius: 50%;
  background: #08776f;
  color: white;
  padding: 11px;
}
.lookup button:hover {
  background: #065e58;
}
.upload {
  margin: 26px auto 0;
  padding: 16px 46px;
  color: #086c64;
  background: #e4f4f0;
  border-radius: 32px;
  font-weight: 600;
  font-size: 18px;
}
.upload:hover {
  background: #d3ede7;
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
  background: #285dd2;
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
  text-align: center;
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
  color: #315d96;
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
.actions {
  padding: 20px 0;
  border-block: 1px solid #dae3e5;
  margin: 32px 0;
  gap: 24px;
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
