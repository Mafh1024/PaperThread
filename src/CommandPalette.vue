<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  Search, FileText, BookOpen, Network, Copy, LibraryBig,
  Plus, History, Globe, Sun, Moon, PanelLeftClose, PanelLeftOpen, Settings as SettingsIcon,
} from '@lucide/vue'
import { dark, prefs, shortcutLabel } from './preferences'

const props = defineProps({
  hasPaper: Boolean,
  hasPdf: Boolean,
  paperSaved: Boolean,
  ready: Boolean,
})
const emit = defineEmits([
  'navigate', 'openPaper', 'search', 'upload', 'openGraph',
  'openPdf', 'copyCitation', 'toggleCollect', 'toggleTheme',
  'toggleRail', 'openSettings',
])

const dialog = ref(), input = ref(), listEl = ref()
const query = ref(''), activeIndex = ref(0), localItems = ref([])
let triggerEl = null

async function loadLocal() {
  try {
    const [savedRes, histRes] = await Promise.all([
      fetch('/api/reading?saved=true').catch(() => null),
      fetch('/api/reading').catch(() => null),
    ])
    const merged = new Map()
    for (const res of [savedRes, histRes]) {
      if (res && res.ok) {
        const list = await res.json().catch(() => [])
        for (const item of list) {
          if (item?.id && !merged.has(item.id)) merged.set(item.id, item)
        }
      }
    }
    localItems.value = [...merged.values()]
  } catch {
    localItems.value = []
  }
}

function isOpen() {
  return !!dialog.value?.open
}

function open() {
  if (isOpen()) {
    close()
    return
  }
  triggerEl = document.activeElement
  query.value = ''
  activeIndex.value = 0
  dialog.value.showModal()
  nextTick(() => input.value?.focus())
  loadLocal()
}

function close() {
  if (dialog.value?.open) dialog.value.close()
}

function onClose() {
  query.value = ''
  activeIndex.value = 0
  const target = triggerEl
  triggerEl = null
  nextTick(() => target?.focus?.())
}

defineExpose({ open, close, isOpen })

const commands = computed(() => {
  const list = []
  if (props.hasPaper) {
    if (props.hasPdf) {
      list.push({
        id: 'cmd-pdf', group: '快捷命令', label: '阅读当前论文 PDF', icon: BookOpen,
        run: () => emit('openPdf'),
      })
    }
    if (props.ready) {
      list.push({
        id: 'cmd-paper-graph', group: '快捷命令', label: '打开当前论文知识图谱', icon: Network,
        run: () => emit('openGraph'),
      })
    }
    list.push({
      id: 'cmd-copy', group: '快捷命令', label: '复制当前论文引用', icon: Copy,
      run: () => emit('copyCitation'),
    })
    list.push({
      id: 'cmd-collect', group: '快捷命令',
      label: props.paperSaved ? '移出我的文献' : '加入我的文献',
      icon: LibraryBig, run: () => emit('toggleCollect'),
    })
  }
  list.push(
    { id: 'cmd-upload', group: '快捷命令', label: '导入本地 PDF 论文', icon: Plus, shortcut: prefs.shortcuts['上传论文'], run: () => emit('upload') },
    { id: 'cmd-search-nav', group: '快捷命令', label: '前往 文献搜索', icon: Search, run: () => emit('navigate', '文献搜索') },
    { id: 'cmd-library', group: '快捷命令', label: '前往 我的文献', icon: LibraryBig, shortcut: prefs.shortcuts['我的文献'], run: () => emit('navigate', '我的文献') },
    { id: 'cmd-history', group: '快捷命令', label: '前往 阅读历史', icon: History, shortcut: prefs.shortcuts['阅读历史'], run: () => emit('navigate', '阅读历史') },
    { id: 'cmd-graph', group: '快捷命令', label: '前往 知识图谱', icon: Network, shortcut: prefs.shortcuts['知识图谱'], run: () => emit('navigate', '知识图谱') },
    { id: 'cmd-platforms', group: '快捷命令', label: '前往 平台聚合', icon: Globe, shortcut: prefs.shortcuts['平台聚合'], run: () => emit('navigate', '平台聚合') },
    { id: 'cmd-theme', group: '快捷命令', label: dark.value ? '切换到浅色模式' : '切换到深色模式', icon: dark.value ? Sun : Moon, shortcut: prefs.shortcuts['切换明暗'], run: () => emit('toggleTheme') },
    { id: 'cmd-rail', group: '快捷命令', label: prefs.collapsed ? '展开侧栏' : '收起侧栏', icon: prefs.collapsed ? PanelLeftOpen : PanelLeftClose, shortcut: prefs.shortcuts['收放侧栏'], run: () => emit('toggleRail') },
    { id: 'cmd-settings', group: '快捷命令', label: '打开设置', icon: SettingsIcon, shortcut: prefs.shortcuts['设置'], run: () => emit('openSettings') },
  )
  return list
})

const entries = computed(() => {
  const raw = query.value.trim()
  const commandOnly = raw.startsWith('>')
  const q = (commandOnly ? raw.slice(1) : raw).trim().toLowerCase()
  const result = []

  if (!raw) {
    for (const item of localItems.value.slice(0, 5)) {
      result.push({
        id: 'paper-' + item.id, group: '最近文献',
        label: item.title, meta: item.authors?.[0] || item.venue || '',
        icon: FileText, run: () => emit('openPaper', item.id),
      })
    }
    result.push(...commands.value)
    return result
  }

  if (commandOnly) {
    return commands.value.filter(c => !q || c.label.toLowerCase().includes(q))
  }

  result.push({
    id: 'online-search', group: '在线检索',
    label: `在线检索「${raw}」`, icon: Search,
    run: () => emit('search', raw),
  })
  const matchedPapers = localItems.value.filter(x =>
    [x.title, x.doi, x.venue, ...(x.authors || []), x.note || ''].join(' ').toLowerCase().includes(q),
  ).slice(0, 8)
  for (const item of matchedPapers) {
    result.push({
      id: 'paper-' + item.id, group: '本地文献',
      label: item.title, meta: item.authors?.[0] || '',
      icon: FileText, run: () => emit('openPaper', item.id),
    })
  }
  result.push(...commands.value.filter(c => c.label.toLowerCase().includes(q)))
  return result
})

const sections = computed(() => {
  const groups = []
  let idx = 0
  for (const item of entries.value) {
    let last = groups[groups.length - 1]
    if (!last || last.title !== item.group) {
      last = { title: item.group, items: [] }
      groups.push(last)
    }
    last.items.push({ ...item, index: idx++ })
  }
  return groups
})

watch(entries, () => {
  activeIndex.value = 0
})

function execute(item) {
  if (!item) return
  close()
  item.run()
}

function onKey(e) {
  const total = entries.value.length
  if (!total) return
  if (e.key === 'ArrowDown') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value + 1) % total
    scrollActive()
  } else if (e.key === 'ArrowUp') {
    e.preventDefault()
    activeIndex.value = (activeIndex.value - 1 + total) % total
    scrollActive()
  } else if (e.key === 'Enter') {
    e.preventDefault()
    execute(entries.value[activeIndex.value])
  }
}

function scrollActive() {
  nextTick(() => {
    listEl.value?.querySelector(`[data-index="${activeIndex.value}"]`)?.scrollIntoView({ block: 'nearest' })
  })
}
</script>

<template>
  <dialog ref="dialog" class="cmd-palette" aria-label="命令面板" @close="onClose" @click.self="close">
    <div class="cmd-box">
      <div class="cmd-input">
        <Search :size="18" />
        <input
          ref="input"
          v-model="query"
          type="text"
          role="combobox"
          aria-expanded="true"
          aria-controls="cmd-listbox"
          :aria-activedescendant="entries[activeIndex] ? 'cmd-opt-' + activeIndex : undefined"
          placeholder="搜索本地文献、直接在线检索，或输入 > 执行命令…"
          @keydown="onKey"
        />
        <kbd>Esc</kbd>
      </div>
      <div id="cmd-listbox" ref="listEl" class="cmd-list" role="listbox" aria-label="命令与检索结果">
        <p v-if="!entries.length" class="cmd-empty">没有匹配的命令或文献</p>
        <div v-for="section in sections" :key="section.title" class="cmd-group">
          <div class="cmd-group-title">{{ section.title }}</div>
          <button
            v-for="item in section.items"
            :id="'cmd-opt-' + item.index"
            :key="item.id"
            :data-index="item.index"
            type="button"
            role="option"
            :aria-selected="activeIndex === item.index"
            :class="{ active: activeIndex === item.index }"
            @mouseenter="activeIndex = item.index"
            @click="execute(item)"
          >
            <component :is="item.icon" :size="16" />
            <span class="cmd-label">{{ item.label }}</span>
            <small v-if="item.meta" class="cmd-meta">{{ item.meta }}</small>
            <kbd v-if="item.shortcut">{{ shortcutLabel(item.shortcut) }}</kbd>
          </button>
        </div>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.cmd-palette {
  padding: 0;
  width: min(600px, 94vw);
  margin: min(12vh, 96px) auto auto;
  overflow: hidden;
  border-radius: 16px;
}
@media(prefers-reduced-motion:no-preference) {
  .cmd-palette[open] { animation: pt-pop var(--dur-3) var(--ease-spring); transform-origin: top center; }
}
.cmd-box {
  display: flex;
  flex-direction: column;
  max-height: min(68dvh, 520px);
}
.cmd-input {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
}
.cmd-input input {
  flex: 1;
  font-size: 15px;
  color: var(--ink);
  outline: none;
  height: 36px;
}
.cmd-input kbd,
.cmd-list kbd {
  padding: 2px 6px;
  border-radius: 5px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  font-size: 11px;
  white-space: nowrap;
}
.cmd-list {
  overflow-y: auto;
  padding: 8px;
  scrollbar-width: thin;
}
.cmd-group + .cmd-group {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--line);
}
.cmd-group-title {
  padding: 4px 10px 6px;
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  letter-spacing: 0.2px;
}
.cmd-list button {
  width: 100%;
  padding: 9px 10px;
  border-radius: 9px;
  text-align: left;
  color: var(--text);
  gap: 10px;
}
.cmd-list button svg {
  color: var(--muted);
}
.cmd-list button.active {
  background: linear-gradient(90deg, var(--violet-3), transparent);
  box-shadow: inset 3px 0 0 var(--violet-9);
  color: var(--violet-11);
}
.cmd-list button.active svg {
  color: var(--violet-11);
}
.cmd-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
}
.cmd-meta {
  max-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.cmd-empty {
  text-align: center;
  padding: 28px 12px;
  color: var(--muted);
  font-size: 13px;
  margin: 0;
}
</style>
