<script setup>
import { notice } from './labels'
import { ref, nextTick, onBeforeUnmount, onMounted } from 'vue'
import { marked } from 'marked'
import katex from 'katex'
import { Plus, Mic, Square, ArrowUp, X, Sparkles, ArrowUpRight, Copy, Lightbulb, Cpu, FlaskConical, Quote } from '@lucide/vue'

const starterPrompts = [
  { icon: Lightbulb, tag: '核心问题', text: '这篇论文解决了什么问题？', hue: 'indigo' },
  { icon: Cpu, tag: '方法直觉', text: '用一个例子解释核心方法', hue: 'violet' },
  { icon: FlaskConical, tag: '实验验证', text: '作者如何验证实验结果？', hue: 'cyan' },
]

const props = defineProps({ job: String })
const messages = ref([]),
  question = ref(''),
  files = ref([]),
  pendingQuotes = ref([]),
  error = ref('')
const waiting = ref(false),
  recording = ref(false),
  transcribing = ref(false)
const picker = ref(),
  input = ref(),
  log = ref()
const emit = defineEmits(['page', 'close'])
const copied = ref(-1), restoring = ref(true), autoScroll = ref(true)
const endpoint = '/api/chat/'+props.job
let recorder, timer, request
onMounted(async () => {
  try {
    const response = await fetch(endpoint)
    if (!response.ok) throw Error()
    messages.value = await response.json()
    scroll(true)
  } catch { error.value = '加载历史对话失败，请重新打开阅读器' }
  finally { restoring.value = false }
})
async function persist(list) {
  const res = await fetch(endpoint, {method:'PUT', headers:{'Content-Type':'application/json'},body:JSON.stringify(list)})
  if (!res.ok) throw Error('保存对话失败')
}
async function copy(i) {
  try {
    await navigator.clipboard.writeText(messages.value[i].content)
    copied.value = i
    setTimeout(()=>copied.value=-1,1500)
  } catch { error.value = '复制失败，请手动选择文字' }
}
/* 将多段引用合并为紧凑摘要（如「引用 2 段原文 · 第 3、5 页」），避免大段原文堆积在对话中 */
function quoteBadge(list) {
  if (!list.length) return ''
  const nums = [...new Set(list.map(q => q.page).filter(Boolean))].sort((a, b) => a - b)
  const count = list.length === 1 ? '引用原文' : `引用 ${list.length} 段原文`
  return nums.length ? `${count} · 第 ${nums.join('、')} 页` : count
}
function parseUserMessage(content) {
  const m = String(content || '').match(/^\[\[QUOTE:([^\]]+)\]\]\n?([\s\S]*)$/)
  return m ? { quote: m[1], body: m[2] } : { quote: '', body: content }
}
// 标准 Markdown（marked）+ 标准 LaTeX 数学公式（KaTeX）+ 代码块一键复制 + 行内可点击页码徽章渲染器。
const mdRenderer = new marked.Renderer()
mdRenderer.html = ({ text }) => escapeHtml(text)
mdRenderer.code = ({ text, lang }) => {
  const label = escapeHtml((lang || '').trim().split(/\s+/)[0] || 'code')
  return `<div class="code-block"><div class="code-head"><span>${label}</span><button type="button" class="code-copy">复制</button></div><pre><code>${escapeHtml(text)}</code></pre></div>`
}
marked.setOptions({ gfm: true, breaks: true, renderer: mdRenderer })

function escapeHtml(str) {
  return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}
function renderKatex(tex, displayMode) {
  try {
    return katex.renderToString(tex.trim(), { displayMode, throwOnError: false, strict: 'ignore' })
  } catch {
    return `<code>${escapeHtml(tex)}</code>`
  }
}
function renderMarkdown(source) {
  if (!source) return ''
  const stash = []
  const hold = (html) => `@@PTMATH${stash.push(html) - 1}@@`
  let text = source.replace(/\r\n/g, '\n')
  // 先保护代码块，防止代码里的 $ 被误当成公式。
  text = text.replace(/```[\s\S]*?```|`[^`\n]+`/g, (m) => hold(m))
  // 块级公式：$$...$$ 与 \[...\]
  text = text.replace(/\$\$([\s\S]+?)\$\$/g, (_, tex) => hold(`<div class="math-block">${renderKatex(tex, true)}</div>`))
  text = text.replace(/\\\[([\s\S]+?)\\\]/g, (_, tex) => hold(`<div class="math-block">${renderKatex(tex, true)}</div>`))
  // 行内公式：$...$（避免货币符号如 $100）与 \(...\)
  text = text.replace(/(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (_, tex) => hold(renderKatex(tex, false)))
  text = text.replace(/\\\(([^)\n]+?)\\\)/g, (_, tex) => hold(renderKatex(tex, false)))
  // 还原被保护的代码块再交由 marked 渲染标准 Markdown。
  text = text.replace(/@@PTMATH(\d+)@@/g, (full, idx) => {
    const val = stash[Number(idx)]
    return val.startsWith('`') ? val : full
  })
  let html = marked.parse(text)
  // 将正文中的「第 N 页」转为可点击跳转徽章（跳过公式与标签内部）。
  html = html.replace(/(<[^>]+>)|(\[?\s*第\s*(\d+)\s*页\s*\]?)/g, (m, tag, _whole, num) => {
    if (tag) return tag
    return `<button type="button" class="page-chip" data-page="${num}">第 ${num} 页</button>`
  })
  return html.replace(/@@PTMATH(\d+)@@/g, (_, idx) => stash[Number(idx)] || '')
}
function onLogClick(e) {
  const copyBtn = e.target.closest?.('.code-copy')
  if (copyBtn) {
    const code = copyBtn.closest('.code-block')?.querySelector('pre code')?.textContent || ''
    navigator.clipboard.writeText(code).then(() => {
      copyBtn.textContent = '已复制'
      copyBtn.dataset.copied = 'true'
      setTimeout(() => {
        copyBtn.textContent = '复制'
        delete copyBtn.dataset.copied
      }, 1500)
    }).catch(() => { error.value = '复制代码失败，请手动选择' })
    return
  }
  const chip = e.target.closest?.('.page-chip')
  if (!chip) return
  const page = Number(chip.dataset.page)
  if (page > 0) emit('page', page)
}
function onLogScroll() {
  if (!log.value) return
  const gap = log.value.scrollHeight - log.value.scrollTop - log.value.clientHeight
  autoScroll.value = gap < 48
}
function autoResize() {
  const el = input.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 112) + 'px'
}
// 选区合并存入引用区，不将大段原文直接塞进输入框和对话气泡。
function quote(quotes) {
  if (waiting.value) {
    error.value = '请等当前回答结束后再引用。'
    return
  }
  const incoming = quotes
    .map(({ page, text }) => ({ page: Number(page) || 0, text: String(text || '').trim() }))
    .filter(q => q.text)
  if (!incoming.length) return
  const next = [...pendingQuotes.value]
  for (const item of incoming) {
    if (!next.some(x => x.page === item.page && x.text === item.text)) next.push(item)
  }
  const totalLen = next.reduce((n, q) => n + q.text.length + 12, 0) + question.value.length
  if (totalLen > 3900) {
    error.value = '引用内容过长（超过 4000 字上限），请缩短选区。'
    return
  }
  pendingQuotes.value = next
  error.value = ''
  nextTick(() => input.value?.focus())
}
defineExpose({ quote })
function add(list) {
  if (waiting.value) return
  error.value = ''
  for (const file of list) {
    if (file.size > 10 * 1024 ** 2 || files.value.length >= 5) {
      error.value = '最多 5 个附件，每个不超过 10 MB'
      break
    }
    files.value.push(file)
  }
  input.value.focus()
}
function paste(e) {
  if (e.clipboardData.files.length) {
    e.preventDefault()
    add(e.clipboardData.files)
  }
}
async function post(url, body, signal) {
  const res = await fetch(url, { method: 'POST', body, signal })
  const data = await res.json()
  if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请检查输入和附件')
  return data
}
async function scroll(force = false) {
  await nextTick()
  if (log.value && (force || autoScroll.value)) {
    log.value.scrollTop = log.value.scrollHeight
    autoScroll.value = true
  }
}
async function send() {
  if (restoring.value || waiting.value || recording.value || transcribing.value) return
  const userText = question.value.trim()
    || (pendingQuotes.value.length ? '请结合论文解释引用的内容。' : '')
    || (files.value.length ? '请结合论文解读附件里的内容。' : '')
  if (!userText) return
  const sentQuotes = [...pendingQuotes.value]
  // 合并多段引用内容发给大模型作为上下文，界面气泡只展示紧凑引用标签。
  const quotePayload = sentQuotes.length
    ? '【引用原文】\n' + sentQuotes.map(q => (q.page ? `第 ${q.page} 页：` : '') + q.text).join('\n') + '\n\n【提问】\n' + userText
    : userText
  if (quotePayload.length > 4000) {
    error.value = '提问与引用总长超过 4000 字，请精简后再发送。'
    return
  }
  const body = new FormData()
  body.append('question', quotePayload)
  body.append('history', JSON.stringify(messages.value.slice(-10)))
  body.append('stream', 'true')
  for (const file of files.value) body.append('files', file)
  const badge = quoteBadge(sentQuotes)
  const displayBody = [userText, ...files.value.map((f) => '附件 · ' + f.name)].join('\n')
  const content = badge ? `[[QUOTE:${badge}]]\n${displayBody}` : displayBody
  messages.value.push({ role: 'user', content })
  const assistantIndex = messages.value.push({ role: 'assistant', content: '' }) - 1
  question.value = error.value = ''
  pendingQuotes.value = []
  nextTick(autoResize)
  waiting.value = true
  scroll(true)
  try {
    request = new AbortController()
    const res = await fetch(endpoint, { method: 'POST', body, signal: request.signal })
    const ctype = res.headers.get('content-type') || ''
    if (!res.ok) {
      const data = await res.json().catch(() => ({}))
      throw Error(typeof data.detail === 'string' ? data.detail : '请检查输入和附件')
    }
    if (ctype.includes('text/event-stream') && res.body) {
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const parts = buffer.split('\n\n')
        buffer = parts.pop() || ''
        for (const block of parts) {
          for (const line of block.split('\n')) {
            if (!line.startsWith('data:')) continue
            const raw = line.slice(5).trim()
            if (raw === '[DONE]') continue
            const payload = JSON.parse(raw)
            if (payload.error) throw Error(payload.error)
            if (payload.delta) {
              messages.value[assistantIndex].content += payload.delta
              scroll()
            }
          }
        }
      }
      if (!messages.value[assistantIndex].content) throw Error('未收到回答，请重试')
    } else {
      const data = await res.json()
      messages.value[assistantIndex].content = data.answer
    }
    files.value = []
    scroll()
    request = null
    try { await persist(messages.value) }
    catch { error.value = '本次回答未能保存，请先导出对话' }
  } catch (e) {
    messages.value.splice(assistantIndex, 1)
    messages.value.pop()
    question.value = userText
    pendingQuotes.value = sentQuotes
    error.value = e.name==='AbortError' ? '已停止，问题和引用已保留' : notice(e.message)
  } finally {
    waiting.value = false
    scroll()
    nextTick(() => input.value?.focus())
  }
}
async function voice() {
  if (recording.value) return recorder.stop()
  error.value = ''
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (!input.value) return stream.getTracks().forEach((t) => t.stop())
    recorder = new MediaRecorder(stream, { mimeType: 'audio/webm' })
    recorder.ondataavailable = async (e) => {
      clearTimeout(timer)
      stream.getTracks().forEach((t) => t.stop())
      recording.value = false
      transcribing.value = true
      const body = new FormData()
      body.append('audio', e.data, 'voice.webm')
      try {
        const data = await post('/api/dictate', body)
        if (!data.text) throw Error('未听清，请重新录制')
        question.value += data.text
        input.value?.focus()
      } catch (e) {
        error.value = notice(e.message)
      } finally {
        transcribing.value = false
      }
    }
    recorder.start()
    recording.value = true
    timer = setTimeout(() => recorder.stop(), 120000)
  } catch {
    stream?.getTracks().forEach((t) => t.stop())
    error.value = '无法使用麦克风，请检查录音权限'
  }
}
onBeforeUnmount(() => {
  request?.abort()
  clearTimeout(timer)
  if (recorder) {
    recorder.ondataavailable = null
    recorder.stream.getTracks().forEach((t) => t.stop())
  }
})
</script>
<template>
  <div class="chat" @paste="paste" @dragover.prevent.stop @drop.prevent.stop="add($event.dataTransfer.files)">
    <div class="heading">
      <Sparkles :size="16"/><span>AI 助手</span>
      <div class="heading-tools">
        <button title="收起 AI 助手" @click="emit('close')"><X :size="15"/></button>
      </div>
    </div>
    <div class="log" ref="log" aria-live="polite" @scroll="onLogScroll" @click="onLogClick">
      <div v-if="!messages.length && !restoring" class="intro">
        <div class="intro-badge"><Sparkles :size="15"/><span>论文阅读助手</span></div>
        <strong>从这篇论文开始</strong>
        <button
          v-for="item in starterPrompts"
          :key="item.text"
          class="starter-card"
          :style="{ '--c3': `var(--${item.hue}-3)`, '--c8': `var(--${item.hue}-8)`, '--c11': `var(--${item.hue}-11)` }"
          @click="
            question = item.text;
            input.focus()
          "
        >
          <component :is="item.icon" class="starter-icon" :size="16"/>
          <span class="starter-body"><small>{{ item.tag }}</small>{{ item.text }}</span>
          <ArrowUpRight class="starter-arrow" :size="15"/>
        </button>
      </div>
      <div v-for="(m, i) in messages" :key="i" :class="m.role">
        <template v-if="m.role==='user'">
          <span v-if="parseUserMessage(m.content).quote" class="msg-quote-badge">
            <Quote :size="12"/>{{ parseUserMessage(m.content).quote }}
          </span>
          <span class="msg-user-text">{{ parseUserMessage(m.content).body }}</span>
        </template>
        <template v-else>
          <div v-if="waiting && i === messages.length - 1" class="stream-status" role="status" aria-live="polite">
            <i class="pulse-dot" aria-hidden="true"></i>
            <span>{{ m.content ? '正在结合原文生成…' : '正在结合原文思考…' }}</span>
          </div>
          <div v-if="m.content" class="md-body" v-html="renderMarkdown(m.content)"></div>
          <div v-else-if="waiting" class="typing-dots" aria-label="正在生成回答"><i></i><i></i><i></i></div>
          <div class="answer-actions" v-if="m.content && (!waiting || i < messages.length - 1)">
            <button title="复制回答" @click="copy(i)"><Copy :size="13"/>{{copied===i?'已复制':'复制'}}</button>
            <button @click="question=parseUserMessage(messages[i-1]?.content).body.split(/\n(?:附件|File) · /)[0]||'';input.focus()">再次提问</button>
          </div>
        </template>
      </div>
    </div>
    <button v-if="!autoScroll && messages.length" type="button" class="jump-bottom" @click="scroll(true)">↓ 最新内容</button>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="composer">
      <div v-if="pendingQuotes.length" class="quote-bar">
        <Quote :size="14"/>
        <span>{{ quoteBadge(pendingQuotes) }}</span>
        <button type="button" title="移除引用" aria-label="移除引用" :disabled="waiting" @click="pendingQuotes = []"><X :size="14"/></button>
      </div>
      <button :title="'移除附件'+' '+f.name" v-for="(f, i) in files" :key="i" class="file" :disabled="waiting" @click="files.splice(i, 1)">
        {{ f.name }}<X :size="14" />
      </button>
      <textarea
        ref="input"
        v-model="question"
        rows="1"
        maxlength="4000"
        :disabled="waiting"
        placeholder="询问论文，或粘贴图片和文件…"
        @input="autoResize"
        @keydown.enter="
          (e) => {
            if (!e.shiftKey && !e.isComposing) {
              e.preventDefault()
              send()
            }
          }
        "
      />
      <div class="controls">
        <input
          hidden
          ref="picker"
          type="file"
          multiple
          accept=".png,.jpg,.jpeg,.webp,.pdf,.docx,.txt,.md,.csv,.json,.py"
          @change="
            add(picker.files);
            picker.value = ''
          "
        />
        <button title="添加图片或文件" :disabled="waiting" @click="picker.click()">
          <Plus :size="18" />
        </button>
        <button
          :title="recording ? '停止录音' : '语音输入'"
          :disabled="waiting || transcribing"
          @click="voice"
        >
          <Square v-if="recording" :size="15" color="var(--danger)" /><Mic v-else :size="17" />
          {{ recording ? '停止录音' : transcribing ? '识别中…' : '' }}
        </button>
        <button
          v-if="!waiting" title="发送"
          class="send"
          :disabled="waiting || recording || transcribing || (!question.trim() && !files.length && !pendingQuotes.length)"
          @click="send"
        >
          <ArrowUp :size="16" />
        </button>
        <button v-else class="send" title="停止回答" @click="request?.abort()"><Square :size="15"/></button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.heading button { padding:5px }
.answer-actions { display:flex; gap:10px; flex-wrap:wrap; margin-top:8px; font-size:12px; color:var(--blue) }
.chat {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  background:var(--base);
  color: var(--ink);
  font: 14px/1.7 var(--font);
  overflow-wrap: anywhere;
}
.heading,
.controls {
  display: flex;
  align-items: center;
  gap: 6px;
}
.heading {
  min-height: 41px;
  background: var(--surface);
  padding: 0 10px 0 14px;
  font-weight: 600;
  font-size: 13.5px;
  color: var(--ink);
  border-bottom: 1px solid var(--line);
}
.heading-tools {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 2px;
}
.heading-tools button {
  width: 28px;
  height: 28px;
  justify-content: center;
  color: var(--muted);
  border-radius: 7px;
}
.heading-tools button.confirm-danger {
  width: auto;
  padding: 0 8px;
}
.log {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 26px 18px;
  /* 上下边缘柔和渐隐遮罩（shadcn AI Elements 范式），避免顶部露出半截旧按钮 */
  -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 28px, #000 calc(100% - 26px), transparent 100%);
  mask-image: linear-gradient(to bottom, transparent 0, #000 28px, #000 calc(100% - 26px), transparent 100%);
}
.intro {
  margin:clamp(16px,5vh,64px) 0;
}
.intro-badge {
  display:inline-flex; align-items:center; gap:6px; padding:3px 10px; border-radius:999px;
  background:var(--violet-3); color:var(--violet-11); font-size:12px; font-weight:600; margin-bottom:10px;
}
.intro strong {
  display: block;
  margin-bottom: 14px;
  font: 650 18px var(--font);
  letter-spacing: -.2px;
}
.starter-card {
  width: 100%;
  text-align: left;
  padding: 11px 12px;
  border-radius: 12px;
  color: var(--ink);
  margin: 9px 0;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--base) 88%, transparent);
  font-size: 13.5px;
  gap: 11px;
  transition: border-color var(--dur-2) var(--ease-out), background-color var(--dur-2) var(--ease-out), transform var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.starter-card:hover {
  border-color: var(--c8);
  background: linear-gradient(135deg, var(--c3), transparent 78%);
  color: var(--ink);
  transform: translateY(-2px);
  box-shadow: 0 8px 20px -14px color-mix(in srgb, var(--c8) 70%, transparent);
}
.starter-icon {
  width: 32px; height: 32px; padding: 7px; border-radius: 9px;
  background: var(--c3); color: var(--c11); flex: none;
  transition: transform var(--dur-3) var(--ease-spring);
}
.starter-card:hover .starter-icon { transform: scale(1.08) rotate(-5deg); }
.starter-body { flex: 1; min-width: 0; line-height: 1.45; font-weight: 550; }
.starter-body small { display: block; margin: 0 0 2px; font-size: 11px; font-weight: 600; color: var(--c11); }
.starter-arrow { color: var(--muted); transition: transform var(--dur-2) var(--ease-spring), color var(--dur-2) var(--ease-out); }
.starter-card:hover .starter-arrow { transform: translate(2px, -2px); color: var(--c11); }
.file {
  text-align: left;
  padding: 8px 10px;
  border-radius: var(--borderRadiusXLarge);
  color: var(--text);
  margin: 4px 4px 6px 0;
  border: 1px solid var(--line);
  font-size: 12.5px;
}
.user,
.assistant {
  white-space: pre-wrap;
  margin: 14px 0;
}
@media(prefers-reduced-motion:no-preference) {
  .user, .assistant { animation: pt-rise-clean var(--dur-2) var(--ease-out) }
}
.user {
  display: flex;
  flex-direction: column;
  gap: 6px;
  background: var(--grad-brand);
  color: #fff;
  padding: 10px 14px;
  border-radius: 14px 14px 2px 14px;
  width: fit-content;
  max-width: 95%;
  margin-left: auto;
  box-shadow: 0 4px 14px -6px color-mix(in srgb,var(--violet-9) 55%,transparent);
}
.msg-quote-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  width: fit-content;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 550;
  background: rgba(255,255,255,.2);
  color: #fff;
}
.msg-user-text { white-space: pre-wrap }
.quote-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 5px 8px 5px 10px;
  margin-bottom: 6px;
  border-radius: 9px;
  background: var(--violet-3);
  color: var(--violet-11);
  font-size: 12.5px;
  font-weight: 550;
}
.quote-bar span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.quote-bar button { padding: 2px; border-radius: 6px; color: var(--violet-11) }
.quote-bar button:hover { background: var(--violet-4) }
.composer {
  border: 1px solid var(--border);
  box-shadow:var(--shadow4);
  margin: 0 12px 12px;
  padding: 7px 9px 6px;
  border-radius: 13px;
  max-height: 36%;
  overflow: auto;
}
.composer:focus-within {
  border-color: var(--indigo-8);
}
textarea {
  width: 100%;
  resize: none;
  border: 0;
  outline: 0;
  color: inherit;
  font: inherit;
  line-height: 1.5;
  min-height: 24px;
  max-height: 112px;
  padding: 2px 2px 4px;
  background: transparent;
}
.controls button {
  padding: 5px;
}
.send {
  width: 28px;
  height: 28px;
  justify-content: center;
  background: var(--grad-brand);
  background-size: 160% 100%;
  color: white;
  border-radius: 50%;
  margin-left: auto;
}
button:disabled {
  opacity: 0.45;
}
small,
p {
  margin: 10px auto;
  font-size: 12px;
  color: var(--muted);
}
[role='alert'] {
  color: var(--danger);
  padding: 0 14px;
}
.heading>svg { color:var(--pink-9) }
textarea:focus-visible { outline:none }
.composer:focus-within {
  border-color: transparent;
  background: linear-gradient(var(--base), var(--base)) padding-box, var(--grad-brand) border-box;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--violet-9) 14%, transparent);
}
.send:not(:disabled):hover { background-position:100% 0; box-shadow:var(--glow); transform:scale(1.06) }
.assistant { line-height:1.85; white-space:normal }
.stream-status {
  display:inline-flex; align-items:center; gap:7px; margin-bottom:8px; padding:3px 10px;
  border-radius:999px; font-size:12px; font-weight:550; color:var(--violet-11);
  border:1px solid transparent;
  background:linear-gradient(var(--violet-2),var(--violet-2)) padding-box,var(--grad-brand) border-box;
}
.pulse-dot {
  width:7px; height:7px; border-radius:50%; background:var(--violet-9); flex:none;
}
@media(prefers-reduced-motion:no-preference) {
  .pulse-dot { animation:pt-pulse 1.4s ease-in-out infinite }
}
@keyframes pt-pulse { 0%,100% { opacity:.35; transform:scale(.85) } 50% { opacity:1; transform:scale(1.2) } }
.confirm-danger { color:var(--danger); background:var(--red-3); font-size:12px; font-weight:600; padding:4px 8px }
.jump-bottom {
  align-self:center; margin:0 0 8px; padding:4px 12px; font-size:12px;
  border-radius:999px; border:1px solid var(--border); background:var(--elevated);
  color:var(--blue); box-shadow:var(--shadow4)
}
.typing-dots { display:inline-flex; gap:5px; padding:8px 2px }
.typing-dots i { width:7px; height:7px; border-radius:50%; background:var(--blue); opacity:.35 }
@media(prefers-reduced-motion:no-preference) {
  .typing-dots i { animation:pt-dot 1.1s ease-in-out infinite }
  .typing-dots i:nth-child(2) { animation-delay:.18s }
  .typing-dots i:nth-child(3) { animation-delay:.36s }
}
@keyframes pt-dot { 0%,80%,100% { opacity:.3; transform:translateY(0) } 40% { opacity:1; transform:translateY(-3px) } }
.md-body :deep(p) { margin:6px 0; max-width:68ch }
.md-body :deep(h1),.md-body :deep(h2),.md-body :deep(h3),.md-body :deep(h4) {
  font-weight:650; color:var(--ink); margin:12px 0 6px; line-height:1.45
}
.md-body :deep(h1) { font-size:16px }
.md-body :deep(h2) { font-size:15px }
.md-body :deep(h3),.md-body :deep(h4) { font-size:14px }
.md-body :deep(ul),.md-body :deep(ol) { margin:6px 0; padding-left:20px }
.md-body :deep(li) { margin:3px 0 }
.md-body :deep(blockquote) {
  margin:8px 0; padding:6px 12px; border-left:3px solid var(--indigo-7);
  background:var(--surface); border-radius:0 8px 8px 0; color:var(--text)
}
.md-body :deep(.code-block) {
  margin:10px 0; border-radius:10px; border:1px solid var(--line);
  background:var(--surface); overflow:hidden
}
.md-body :deep(.code-head) {
  display:flex; align-items:center; justify-content:space-between;
  padding:5px 10px; font-size:11px; color:var(--muted);
  border-bottom:1px solid var(--line); background:color-mix(in srgb,var(--rail) 70%,transparent)
}
.md-body :deep(.code-copy) {
  padding:2px 8px; border-radius:6px; font-size:11px; font-weight:550;
  color:var(--violet-11); background:var(--violet-3)
}
.md-body :deep(.code-copy:hover) { background:var(--violet-4) }
.md-body :deep(.code-copy[data-copied="true"]) { background:var(--teal-3); color:var(--teal-11) }
.md-body :deep(.code-block pre) { margin:0; border:0; border-radius:0; background:transparent }
.md-body :deep(pre) {
  margin:8px 0; padding:10px 12px; border-radius:8px; background:var(--surface);
  border:1px solid var(--line); overflow:auto; font:12px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace
}
.md-body :deep(code) {
  padding:1px 5px; border-radius:4px; background:var(--surface); font-size:12.5px;
  font-family:ui-monospace,SFMono-Regular,Menlo,monospace
}
.md-body :deep(pre code) { padding:0; background:transparent }
.md-body :deep(table) { width:100%; border-collapse:collapse; font-size:12.5px; margin:8px 0; display:block; overflow-x:auto }
.md-body :deep(th),.md-body :deep(td) { border:1px solid var(--line); padding:5px 8px; text-align:left }
.md-body :deep(th) { background:var(--surface); font-weight:600 }
.md-body :deep(.math-block) {
  display:block; text-align:center; padding:8px 10px; margin:8px 0;
  border-radius:8px; background:var(--surface); overflow-x:auto
}
.md-body :deep(.katex-display) { margin:0 }
.md-body :deep(.katex) { font-size:1.02em }
.md-body :deep(.page-chip) {
  display:inline-flex; align-items:center; padding:0 6px; margin:0 2px;
  border-radius:5px; border:1px solid var(--indigo-7); background:var(--wash);
  color:var(--blue); font-size:12px; font-weight:550; line-height:1.5; cursor:pointer; vertical-align:baseline
}
.md-body :deep(.page-chip:hover) { border-color:var(--blue) }
.answer-actions button { background:var(--wash); padding:5px 9px }
</style>
