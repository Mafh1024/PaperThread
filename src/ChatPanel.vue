<script setup>
import { ref, nextTick, onBeforeUnmount } from 'vue'
import { Plus, Mic, Square, ArrowUp, X, Sparkles } from '@lucide/vue'

const props = defineProps({ job: String })
const messages = ref([]),
  question = ref(''),
  files = ref([]),
  error = ref('')
const waiting = ref(false),
  recording = ref(false),
  transcribing = ref(false)
const picker = ref(),
  input = ref(),
  log = ref()
let recorder, timer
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
async function post(url, body) {
  const res = await fetch(url, { method: 'POST', body })
  const data = await res.json()
  if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请检查输入和附件')
  return data
}
async function scroll() {
  await nextTick()
  if (log.value) log.value.scrollTop = log.value.scrollHeight
}
async function send() {
  if (waiting.value || recording.value || transcribing.value) return
  const text = question.value.trim() || (files.value.length ? '请结合论文解读附件里的内容。' : '')
  if (!text || text.length > 4000) return
  const body = new FormData()
  body.append('question', text)
  body.append('history', JSON.stringify(messages.value.slice(-10)))
  for (const file of files.value) body.append('files', file)
  const content = [text, ...files.value.map((f) => '附件 · ' + f.name)].join('\n')
  messages.value.push({ role: 'user', content })
  question.value = error.value = ''
  waiting.value = true
  scroll()
  try {
    const data = await post('/api/chat/' + props.job, body)
    files.value = []
    messages.value.push({ role: 'assistant', content: data.answer })
  } catch (e) {
    messages.value.pop()
    question.value = text
    error.value = e.message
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
        error.value = e.message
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
  clearTimeout(timer)
  if (recorder) {
    recorder.ondataavailable = null
    recorder.stream.getTracks().forEach((t) => t.stop())
  }
})
</script>
<template>
  <div class="chat" @paste="paste" @dragover.prevent @drop.prevent="add($event.dataTransfer.files)">
    <div class="heading"><Sparkles :size="17" />AI 对话</div>
    <div class="log" ref="log" aria-live="polite">
      <div v-if="!messages.length" class="intro">
        <strong>从这篇论文开始</strong>
        <button
          v-for="q in ['这篇论文解决了什么问题？', '用一个例子解释核心方法', '作者如何验证实验结果？']"
          :key="q"
          @click="
            question = q;
            input.focus()
          "
        >
          {{ q }}
        </button>
      </div>
      <div v-for="(m, i) in messages" :key="i" :class="m.role">{{ m.content }}</div>
      <p v-if="waiting">正在阅读论文…</p>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="composer">
      <button v-for="(f, i) in files" :key="i" class="file" :disabled="waiting" @click="files.splice(i, 1)">
        {{ f.name }}<X :size="14" />
      </button>
      <textarea
        ref="input"
        v-model="question"
        rows="3"
        maxlength="4000"
        :disabled="waiting"
        placeholder="询问论文，或粘贴图片和文件"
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
          <Plus :size="20" />
        </button>
        <button
          :title="recording ? '停止录音' : '语音输入'"
          :disabled="waiting || transcribing"
          @click="voice"
        >
          <Square v-if="recording" :size="16" color="#be3740" /><Mic v-else :size="18" />
          {{ recording ? '停止录音' : transcribing ? '识别中…' : '' }}
        </button>
        <button
          title="发送"
          class="send"
          :disabled="waiting || recording || transcribing || (!question.trim() && !files.length)"
          @click="send"
        >
          <ArrowUp :size="18" />
        </button>
      </div>
    </div>
    <small>DeepSeek Flash · 图片仅识别文字</small>
  </div>
</template>
<style scoped>
.chat {
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  background: white;
  color: #203e49;
  font: 14px/1.7 system-ui;
  overflow-wrap: anywhere;
}
.heading,
.controls {
  display: flex;
  align-items: center;
  gap: 6px;
}
.heading {
  height: 42px;
  padding: 0 16px;
  font-weight: 650;
  color: #086e65;
  border-bottom: 1px solid #e3e9ed;
}
.log {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 18px;
}
.intro {
  margin: clamp(20px, 10vh, 130px) 0;
}
.intro strong {
  display: block;
  margin-bottom: 16px;
  font: 600 17px system-ui;
}
.intro button,
.file {
  text-align: left;
  padding: 8px 10px;
  color: #21675f;
  margin: 7px 0;
  border: 1px solid #dae8e5;
  font-size: 13px;
}
.user,
.assistant {
  white-space: pre-wrap;
  margin: 14px 0;
}
.user {
  background: #e3f4f0;
  padding: 10px 14px;
  border-radius: 14px 14px 2px 14px;
  width: fit-content;
  max-width: 95%;
  margin-left: auto;
}
.composer {
  border: 1px solid #c7d8d6;
  box-shadow: 0 3px 12px #133f390a;
  margin: 0 12px;
  padding: 9px;
  border-radius: 14px;
  max-height: 50%;
  overflow: auto;
}
.composer:focus-within {
  border-color: #138276;
}
textarea {
  width: 100%;
  resize: none;
  border: 0;
  outline: 0;
  color: inherit;
  font: inherit;
  background: white;
}
.controls button {
  padding: 7px;
}
.send {
  background: #08776f;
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
  color: #687f88;
}
[role='alert'] {
  color: #a23a32;
  padding: 0 14px;
}
</style>
