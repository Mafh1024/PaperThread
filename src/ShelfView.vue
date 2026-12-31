<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  LibraryBig,
  History,
  Search,
  Plus,
  Trash2,
  ChevronDown,
  ChevronRight,
  Languages,
  FileText,
  X,
  Check,
  Upload,
  FolderOpen,
  FolderCog,
  Pin,
  LoaderCircle,
} from '@lucide/vue'

const props = defineProps({ mode: { type: String, required: true } })
const emit = defineEmits(['open', 'upload', 'go-search'])

const isSaved = computed(() => props.mode === '我的文献')
const items = ref([])
const groupList = ref([]),
  activeGroup = ref('')
const loading = ref(false)
const error = ref('')
const toast = ref('')
let toastTimer
function showToast(text, isError = false) {
  toast.value = (isError ? '⚠ ' : '') + text
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => (toast.value = ''), 3200)
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await fetch('/api/reading?saved=' + isSaved.value)
    if (!res.ok) throw Error('加载失败，请检查后端服务')
    items.value = await res.json()
    if (isSaved.value) {
      const gres = await fetch('/api/groups')
      if (gres.ok) {
        groupList.value = (await gres.json()).groups || []
        if (activeGroup.value && !groupList.value.includes(activeGroup.value))
          activeGroup.value = ''
      }
    }
  } catch (e) {
    error.value = e.message || '阅读记录加载失败'
  } finally {
    loading.value = false
  }
}
onMounted(() => {
  load()
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick)
  clearTimeout(toastTimer)
  clearTimeout(impTimer)
  clearTimeout(groupDelTimer)
  clearTimeout(unsaveTimer)
})

const vFocus = {
  mounted(el) {
    el.focus()
    el.select?.()
  },
}

function pad(n) {
  return String(n).padStart(2, '0')
}
function fmtFull(ts) {
  if (!ts) return '-'
  const d = new Date(ts * 1000)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}
function fmtShort(ts) {
  if (!ts) return '-'
  const d = new Date(ts * 1000)
  return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/* ---------------- 筛选与排序 ---------------- */
const filterQ = ref(''),
  filterTag = ref(''),
  filterStatus = ref('')
const sortKey = ref(''),
  sortAsc = ref(false)
const page = ref(1),
  pageSize = ref(20)

const tagOptions = computed(() => {
  const map = new Map()
  for (const it of items.value) for (const t of it.tags || []) map.set(t.name, t.color)
  return [...map.entries()].map(([name, color]) => ({ name, color }))
})

const filtered = computed(() => {
  const q = filterQ.value.trim().toLowerCase()
  let list = items.value.filter((it) => {
    if (isSaved.value && activeGroup.value && (it.group || '') !== activeGroup.value) return false
    if (q && ![it.title, it.title_zh, it.note].some((s) => (s || '').toLowerCase().includes(q))) return false
    if (filterTag.value && !(it.tags || []).some((t) => t.name === filterTag.value)) return false
    if (filterStatus.value && it.status !== filterStatus.value) return false
    return true
  })
  if (sortKey.value) {
    const k = sortKey.value
    list = [...list].sort((a, b) => {
      const va = a[k] ?? '', vb = b[k] ?? ''
      if (typeof va === 'number' && typeof vb === 'number') return sortAsc.value ? va - vb : vb - va
      return sortAsc.value ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va))
    })
  }
  // Pinned papers stay on top both in "所有" and inside their own group view.
  if (isSaved.value)
    list = [...list.filter((it) => it.pinned), ...list.filter((it) => !it.pinned)]
  return list
})

const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))
const paged = computed(() =>
  filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value),
)

function setSort(key) {
  if (sortKey.value === key) sortAsc.value = !sortAsc.value
  else {
    sortKey.value = key
    sortAsc.value = false
  }
  page.value = 1
}
function onFilterChange() {
  page.value = 1
}

/* ---------------- 字段保存 ---------------- */
async function patchItem(item, fields) {
  const res = await fetch('/api/library/' + item.id, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(fields),
  })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw Error(typeof data.detail === 'string' ? data.detail : '保存失败')
  }
  Object.assign(item, fields)
}

const editing = ref(''),
  editDraft = ref('')
function startEdit(item, field) {
  if (field === 'progress') return
  closePopups()
  editing.value = item.id + ':' + field
  editDraft.value = item[field] || ''
}
async function commitEdit(item, field) {
  if (editing.value !== item.id + ':' + field) return
  editing.value = ''
  try {
    await patchItem(item, { [field]: editDraft.value.trim() })
    showToast('已保存')
  } catch (e) {
    showToast(e.message, true)
  }
}

async function changeStatus(item) {
  try {
    const fields = { status: item.status }
    const res = await fetch('/api/library/' + item.id, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(fields),
    })
    if (!res.ok) throw Error('保存失败')
    const data = await res.json().catch(() => ({}))
    if (data.progress !== undefined) item.progress = data.progress
    else item.progress = item.status === '已读' ? 100 : item.status === '未读' ? 0 : item.progress
  } catch (e) {
    showToast(e.message, true)
    load()
  }
}

async function changeCategory(item) {
  try {
    await patchItem(item, { category: item.category })
    showToast('类目已更新')
  } catch (e) {
    showToast(e.message, true)
  }
}

/* ---------------- 重要度 0-5 ---------------- */
const IMP_COLORS = {
  5: '#f05242',
  4: '#f59e0b',
  3: '#3b5bdb',
  2: '#61c465',
  1: '#8b7bb4',
  0: '#9aa5b1',
}
const impLevels = [5, 4, 3, 2, 1, 0]
const openImpId = ref(null),
  impPos = ref({ top: 0, left: 0 })
let impTimer
function positionImpMenu(el) {
  const r = el.getBoundingClientRect()
  const menuW = 60, menuH = impLevels.length * 33 + 18
  let left = r.right + 8
  if (left + menuW > window.innerWidth - 8) left = Math.max(8, r.left - menuW - 8)
  let top = r.top - 5
  if (top + menuH > window.innerHeight - 8) top = Math.max(8, window.innerHeight - menuH - 8)
  impPos.value = { top: Math.round(top), left: Math.round(left) }
}
function enterImp(id, ev) {
  clearTimeout(impTimer)
  if (ev && ev.currentTarget && ev.currentTarget.getBoundingClientRect) {
    positionImpMenu(ev.currentTarget)
  }
  openImpId.value = id
}
function leaveImp(id) {
  clearTimeout(impTimer)
  impTimer = setTimeout(() => {
    if (openImpId.value === id) openImpId.value = null
  }, 180)
}
function closePopups() {
  clearTimeout(impTimer)
  openImpId.value = null
  moveOpenId.value = null
}
function onDocClick() {
  closePopups()
}
async function pickImportance(item, level) {
  closePopups()
  if (item.importance === level) return
  try {
    await patchItem(item, { importance: level })
  } catch (e) {
    showToast(e.message, true)
  }
}

/* ---------------- 阅读进度（自动估算，只读展示） ---------------- */
function progTip(item) {
  if (item.status === '已读') return '已标记为已读（100%）'
  return '自动估算：根据你在软件内阅读本篇的有效时长和论文篇幅实时计算（标记「已读」后为 100%）'
}

/* ---------------- 标签弹窗 ---------------- */
const SYSTEM_TAGS = [
  { name: '经典文献', color: '#e05d5d' },
  { name: '高分精读文献', color: '#f59e0b' },
  { name: '写作参考文献', color: '#3b82f6' },
  { name: '启发研究思路', color: '#10b981' },
  { name: '方法借鉴文献', color: '#8b5cf6' },
]
const PALETTE = [
  '#9aa5b1', '#f05242', '#f59e0b', '#eab308', '#10b981',
  '#3b82f6', '#c084fc', '#14b8a6', '#9f5f7f', '#6366f1',
]
const tagDialog = ref(null),
  tagTarget = ref(null),
  draftTags = ref([]),
  tagInput = ref(''),
  tagColor = ref(PALETTE[1]),
  tagMode = ref('system'),
  tagInputRef = ref(null),
  tagSaving = ref(false),
  showAllTags = ref(false)

function openTags(item) {
  closePopups()
  tagTarget.value = item
  draftTags.value = (item.tags || []).map((t) => ({ ...t }))
  tagInput.value = ''
  tagColor.value = PALETTE[1]
  tagMode.value = 'system'
  tagDialog.value?.showModal()
}
function hasDraft(name) {
  return draftTags.value.some((t) => t.name === name)
}
function togglePreset(t, isSystem = false) {
  if (isSystem) tagMode.value = 'system'
  const fixed = SYSTEM_TAGS.find((s) => s.name === t.name)
  const color = fixed ? fixed.color : t.color
  if (hasDraft(t.name)) draftTags.value = draftTags.value.filter((x) => x.name !== t.name)
  else if (draftTags.value.length < 30) draftTags.value.push({ name: t.name, color })
}
function addCustomTag() {
  tagMode.value = 'custom'
  const name = tagInput.value.trim().slice(0, 24)
  if (!name) return false
  const preset = SYSTEM_TAGS.find((s) => s.name === name)
  const color = preset ? preset.color : tagColor.value
  const existing = draftTags.value.find((x) => x.name === name)
  if (existing) {
    existing.color = color
  } else if (draftTags.value.length < 30) {
    draftTags.value.push({ name, color })
  }
  tagInput.value = ''
  return true
}
function selectCustomMode(focusInput = true) {
  tagMode.value = 'custom'
  if (focusInput) nextTick(() => tagInputRef.value?.focus())
}
function pickTagColor(c) {
  tagColor.value = c
  tagMode.value = 'custom'
  nextTick(() => tagInputRef.value?.focus())
}
const existingCustomTags = computed(() => {
  const sysNames = new Set(SYSTEM_TAGS.map((t) => t.name))
  return tagOptions.value.filter((t) => !sysNames.has(t.name))
})
async function saveTags() {
  if (!tagTarget.value || tagSaving.value) return
  // 输入框里已输入但未回车的自建标签，点「添加」时自动并入并保存
  if (tagInput.value.trim()) addCustomTag()
  tagSaving.value = true
  try {
    await patchItem(tagTarget.value, { tags: draftTags.value })
    tagDialog.value?.close()
    showToast('标签已保存')
  } catch (e) {
    showToast(e.message, true)
  } finally {
    tagSaving.value = false
  }
}

/* ---------------- 译文翻译 ---------------- */
const translating = ref(false)
async function translateTitles(ids) {
  if (translating.value || !ids.length) return
  translating.value = true
  try {
    const res = await fetch('/api/library/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids: ids.slice(0, 30) }),
    })
    const data = await res.json()
    if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '翻译失败')
    let count = 0
    for (const it of items.value) {
      if (data.items?.[it.id]) {
        it.title_zh = data.items[it.id]
        count++
      }
    }
    showToast(count ? `已生成 ${count} 条译文标题` : '未获取到新译文')
  } catch (e) {
    showToast(e.message, true)
  } finally {
    translating.value = false
  }
}
const untranslatedIds = computed(() =>
  filtered.value.filter((it) => !it.title_zh).map((it) => it.id),
)

/* ---------------- 移出收藏（删除） ---------------- */
const confirmUnsave = ref('')
let unsaveTimer
async function unsave(item) {
  if (confirmUnsave.value !== item.id) {
    confirmUnsave.value = item.id
    clearTimeout(unsaveTimer)
    unsaveTimer = setTimeout(() => (confirmUnsave.value = ''), 3000)
    return
  }
  clearTimeout(unsaveTimer)
  confirmUnsave.value = ''
  closePopups()
  try {
    const res = await fetch('/api/collection/' + item.id + '?saved=false', { method: 'PUT' })
    if (!res.ok) throw Error('删除失败')
    items.value = items.value.filter((x) => x.id !== item.id)
    showToast('已从我的文献删除（阅读历史仍保留）')
  } catch (e) {
    showToast(e.message, true)
  }
}

/* ---------------- 分组管理 / 移动到 / 置顶 ---------------- */
const moveOpenId = ref(null),
  movePos = ref({ top: 0, left: 0 }),
  groupDialog = ref(null),
  newGroupName = ref(''),
  groupBusy = ref(false),
  groupErr = ref(''),
  renamingGroup = ref(''),
  renameDraft = ref(''),
  confirmDelGroup = ref('')
let groupDelTimer

function toggleMoveMenu(item, ev) {
  if (moveOpenId.value === item.id) {
    moveOpenId.value = null
    return
  }
  closePopups()
  const btn = ev?.currentTarget || ev?.target
  const rect = btn?.getBoundingClientRect?.()
  if (rect) {
    const estH = Math.min(340, 96 + groupList.value.length * 34 + (item.group ? 34 : 0))
    const below = rect.bottom + 6 + estH <= window.innerHeight - 12
    movePos.value = {
      top: Math.round(below ? rect.bottom + 6 : Math.max(8, rect.top - estH - 6)),
      left: Math.round(Math.min(rect.left, Math.max(8, window.innerWidth - 210))),
    }
  } else {
    movePos.value = { top: 200, left: Math.max(16, window.innerWidth - 300) }
  }
  moveOpenId.value = item.id
}

async function moveTo(item, target) {
  closePopups()
  try {
    await patchItem(item, { group: target })
    showToast(target ? `已移动到「${target}」` : '已移出分组')
  } catch (e) {
    showToast(e.message, true)
  }
}

async function togglePin(item) {
  closePopups()
  const next = !item.pinned
  try {
    await patchItem(item, { pinned: next })
    showToast(next ? '已置顶（所有与所在分组中均生效）' : '已取消置顶')
  } catch (e) {
    showToast(e.message, true)
    load()
  }
}

function openGroupManager() {
  closePopups()
  newGroupName.value = ''
  groupErr.value = ''
  renamingGroup.value = ''
  confirmDelGroup.value = ''
  clearTimeout(groupDelTimer)
  groupDialog.value?.showModal()
}

async function addGroup() {
  const name = newGroupName.value.trim()
  if (!name || groupBusy.value) return
  groupBusy.value = true
  groupErr.value = ''
  try {
    const res = await fetch('/api/groups', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '新增分组失败')
    groupList.value = data.groups || []
    newGroupName.value = ''
  } catch (e) {
    groupErr.value = e.message
  } finally {
    groupBusy.value = false
  }
}

function startRenameGroup(g) {
  confirmDelGroup.value = ''
  groupErr.value = ''
  renamingGroup.value = g
  renameDraft.value = g
}

async function saveRenameGroup(old) {
  const name = renameDraft.value.trim()
  if (!name || groupBusy.value) {
    groupErr.value = '分组名不能为空'
    return
  }
  groupBusy.value = true
  groupErr.value = ''
  try {
    const res = await fetch('/api/groups', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old, name }),
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '重命名失败')
    groupList.value = data.groups || []
    if (activeGroup.value === old) activeGroup.value = name
    renamingGroup.value = ''
    await load()
    showToast('分组已重命名')
  } catch (e) {
    groupErr.value = e.message
  } finally {
    groupBusy.value = false
  }
}

async function deleteGroup(g) {
  if (confirmDelGroup.value !== g) {
    confirmDelGroup.value = g
    clearTimeout(groupDelTimer)
    groupDelTimer = setTimeout(() => (confirmDelGroup.value = ''), 3500)
    return
  }
  clearTimeout(groupDelTimer)
  confirmDelGroup.value = ''
  groupBusy.value = true
  groupErr.value = ''
  try {
    const res = await fetch('/api/groups?name=' + encodeURIComponent(g), { method: 'DELETE' })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '删除分组失败')
    groupList.value = data.groups || []
    if (activeGroup.value === g) activeGroup.value = ''
    await load()
    showToast('分组已删除，组内文献仍保留在「所有」中')
  } catch (e) {
    groupErr.value = e.message
  } finally {
    groupBusy.value = false
  }
}

/* ---------------- 阅读历史分组与清除 ---------------- */
const collapsed = ref({}),
  confirmClearAll = ref(false),
  clearing = ref(false)

const groups = computed(() => {
  const q = filterQ.value.trim().toLowerCase()
  const list = items.value.filter(
    (it) => !q || (it.title || '').toLowerCase().includes(q) || (it.title_zh || '').toLowerCase().includes(q),
  )
  const now = new Date()
  const t0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000
  const d1 = 86400
  const defs = [
    { key: 'today', label: '今天', test: (t) => t >= t0 },
    { key: 'yesterday', label: '昨天', test: (t) => t >= t0 - d1 && t < t0 },
    { key: 'week', label: '近7天', test: (t) => t >= t0 - 6 * d1 && t < t0 - d1 },
    { key: 'earlier', label: '更早', test: (t) => t < t0 - 6 * d1 },
  ]
  return defs.map((d) => ({
    ...d,
    items: list.filter((it) => d.test(it.read_at || 0)),
  }))
})

function isCollapsed(g) {
  return collapsed.value[g.key] ?? g.items.length === 0
}
function toggleGroup(g) {
  collapsed.value = { ...collapsed.value, [g.key]: !isCollapsed(g) }
}
async function deleteHistory(item) {
  try {
    const res = await fetch('/api/reading/' + item.id, { method: 'DELETE' })
    if (!res.ok) throw Error('清除失败')
    items.value = items.value.filter((x) => x.id !== item.id)
    showToast('已清除该条阅读记录')
  } catch (e) {
    showToast(e.message, true)
  }
}
async function clearAllHistory() {
  if (!confirmClearAll.value) {
    confirmClearAll.value = true
    setTimeout(() => (confirmClearAll.value = false), 4000)
    return
  }
  clearing.value = true
  confirmClearAll.value = false
  try {
    const res = await fetch('/api/reading', { method: 'DELETE' })
    if (!res.ok) throw Error('清空失败')
    items.value = []
    showToast('已清空阅读历史（我的文献不受影响）')
  } catch (e) {
    showToast(e.message, true)
  } finally {
    clearing.value = false
  }
}

const CATEGORIES = ['期刊文章', '会议论文', '预印本', '学位论文', '综述', '其他']
</script>

<template>
  <div class="shelf-page">
    <!-- 顶部工具栏 -->
    <div class="toolbar">
      <div class="toolbar-left">
        <button class="btn-primary" @click="emit('upload')">
          <Plus :size="16" />导入 PDF
        </button>
        <template v-if="isSaved">
          <button class="btn-ghost manage-group-btn" title="新增、重命名或删除分组" @click="openGroupManager">
            <FolderCog :size="15" />管理分组
          </button>
          <button
            class="btn-ghost"
            :disabled="translating || !untranslatedIds.length"
            title="用 DeepSeek 为尚未填写译文的文献生成中文标题"
            @click="translateTitles(untranslatedIds)"
          >
            <LoaderCircle v-if="translating" :size="15" class="spin" />
            <Languages v-else :size="15" />
            {{ translating ? '翻译中…' : '翻译未译标题' }}
          </button>
        </template>
        <button v-else class="btn-ghost" :disabled="!items.length || clearing" @click="confirmClearAll ? clearAllHistory() : (confirmClearAll = true)">
          <Trash2 :size="15" />{{ confirmClearAll ? '确认清空全部？' : '清除' }}
        </button>
      </div>
      <div class="toolbar-right">
        <label class="search-box">
          <Search :size="15" />
          <input
            v-model="filterQ"
            :placeholder="isSaved ? '搜索原文、译文、备注' : '搜索历史文献'"
            @input="onFilterChange"
          />
          <button v-if="filterQ" class="clear-x" title="清空搜索" @click="filterQ = ''"><X :size="13" /></button>
        </label>
        <template v-if="isSaved">
          <select v-model="filterTag" class="filter-select" title="按标签筛选" @change="onFilterChange">
            <option value="">全部标签</option>
            <option v-for="t in tagOptions" :key="t.name" :value="t.name">{{ t.name }}</option>
          </select>
          <select v-model="filterStatus" class="filter-select" title="按阅读状态筛选" @change="onFilterChange">
            <option value="">全部状态</option>
            <option value="未读">未读</option>
            <option value="在读">在读</option>
            <option value="已读">已读</option>
          </select>
        </template>
      </div>
    </div>
    <p v-if="confirmClearAll && !isSaved" class="hint-line">
      再次点击上方「确认清空全部？」将删除全部阅读历史，已加入「我的文献」的论文不受影响。
    </p>

    <div class="section-title">
      <template v-if="isSaved">
        <div class="group-select-wrap" title="点击切换分组查看">
          <FolderOpen :size="18" class="group-select-icon" />
          <select
            v-model="activeGroup"
            class="group-select"
            aria-label="选择文献分组"
            @change="onFilterChange"
          >
            <option value="">所有</option>
            <option v-for="g in groupList" :key="g" :value="g">{{ g }}</option>
          </select>
          <ChevronDown :size="16" class="group-select-caret" />
        </div>
      </template>
      <h2 v-else>{{ mode }}</h2>
      <span class="count-pill">共 {{ filtered.length }} 篇</span>
    </div>

    <p v-if="error" class="err-line" role="alert">{{ error }}</p>

    <!-- ================= 我的文献 ================= -->
    <div v-if="isSaved" class="table-card">
      <div v-if="loading" class="loading-block"><LoaderCircle :size="24" class="spin" />正在加载我的文献…</div>
      <div v-else class="table-scroll">
        <table class="lib-table">
          <thead>
            <tr>
              <th class="col-title sticky-l">
                <button class="th-btn" @click="setSort('title')">
                  原文标题<span class="sort-mark">{{ sortKey === 'title' ? (sortAsc ? '↑' : '↓') : '↕' }}</span>
                </button>
              </th>
              <th class="col-titlezh">译文标题</th>
              <th class="col-cat">类目</th>
              <th class="col-tags">标签</th>
              <th class="col-status">阅读状态</th>
              <th class="col-imp">
                <button class="th-btn" @click="setSort('importance')">
                  重要度<span class="sort-mark">{{ sortKey === 'importance' ? (sortAsc ? '↑' : '↓') : '↕' }}</span>
                </button>
              </th>
              <th class="col-note">备注</th>
              <th class="col-prog">阅读进度</th>
              <th class="col-time">
                <button class="th-btn" @click="setSort('read_at')">
                  阅读时间<span class="sort-mark">{{ sortKey === 'read_at' ? (sortAsc ? '↑' : '↓') : '↕' }}</span>
                </button>
              </th>
              <th class="col-time">
                <button class="th-btn" @click="setSort('created_at')">
                  上传时间<span class="sort-mark">{{ sortKey === 'created_at' ? (sortAsc ? '↑' : '↓') : '↕' }}</span>
                </button>
              </th>
              <th class="col-actions sticky-r">操作</th>
            </tr>
          </thead>
          <tbody v-if="paged.length">
            <tr v-for="(item, index) in paged" :key="item.id">
              <td class="col-title sticky-l">
                <div class="title-cell">
                  <Pin v-if="item.pinned" :size="13" class="pin-mark" title="已置顶" />
                  <FileText v-else :size="15" class="pdf-icon" />
                  <button class="title-link" :title="item.title + '（点击打开论文详情）'" @click="emit('open', item.id)">
                    {{ item.title }}
                  </button>
                </div>
              </td>
              <td class="col-titlezh">
                <div v-if="editing !== item.id + ':title_zh'" class="inline-cell" title="点击编辑译文标题" @click="startEdit(item, 'title_zh')">
                  <span class="ellipsis" :class="{ placeholder: !item.title_zh }" :title="item.title_zh || '点击填写译文标题'">
                    {{ item.title_zh || '填写译文标题' }}
                  </span>
                  <button
                    class="mini-btn"
                    title="用 AI 翻译该标题"
                    :disabled="translating"
                    @click.stop="translateTitles([item.id])"
                  >
                    <Languages :size="13" />
                  </button>
                </div>
                <input
                  v-else
                  v-model="editDraft"
                  v-focus
                  class="inline-input"
                  placeholder="输入中文译文标题，Enter 保存"
                  maxlength="500"
                  @keyup.enter="commitEdit(item, 'title_zh')"
                  @keyup.esc="editing = ''"
                  @blur="commitEdit(item, 'title_zh')"
                />
              </td>
              <td class="col-cat">
                <select v-model="item.category" class="cell-select" @change="changeCategory(item)">
                  <option v-for="c in CATEGORIES" :key="c" :value="c">{{ c }}</option>
                </select>
              </td>
              <td class="col-tags">
                <div class="tag-cell">
                  <div class="tag-chips">
                    <span
                      v-for="t in item.tags"
                      :key="t.name"
                      class="tag-chip"
                      :style="{ color: t.color, backgroundColor: t.color + '1c' }"
                    >{{ t.name }}</span>
                  </div>
                  <button class="add-tag-btn" title="添加 / 管理标签" @click="openTags(item)">
                    <Plus :size="14" />
                  </button>
                </div>
              </td>
              <td class="col-status">
                <div class="status-wrap">
                  <span class="status-dot" :class="'st-' + item.status"></span>
                  <select v-model="item.status" class="cell-select status-select" @change="changeStatus(item)">
                    <option value="未读">未读</option>
                    <option value="在读">在读</option>
                    <option value="已读">已读</option>
                  </select>
                </div>
              </td>
              <td class="col-imp">
                <div class="imp-wrap" @mouseenter="enterImp(item.id, $event)" @mouseleave="leaveImp(item.id)">
                  <button
                    class="imp-badge"
                    :style="{ backgroundColor: IMP_COLORS[item.importance ?? 0] }"
                    title="鼠标悬停或点击选择重要度（0–5）"
                    @click.stop="openImpId === item.id ? closePopups() : enterImp(item.id, $event)"
                  >
                    {{ item.importance ?? 0 }}
                  </button>
                </div>
                <Teleport to="body">
                  <div
                    v-if="openImpId === item.id"
                    class="imp-menu"
                    :style="{ top: impPos.top + 'px', left: impPos.left + 'px' }"
                    @mouseenter="enterImp(item.id)"
                    @mouseleave="leaveImp(item.id)"
                    @click.stop
                  >
                    <div class="imp-menu-inner">
                      <button
                        v-for="lv in impLevels"
                        :key="lv"
                        class="imp-opt"
                        :title="'重要度 ' + lv"
                        @click="pickImportance(item, lv)"
                      >
                        <span class="imp-badge" :style="{ backgroundColor: IMP_COLORS[lv] }">{{ lv }}</span>
                      </button>
                    </div>
                  </div>
                </Teleport>
              </td>
              <td class="col-note">
                <input
                  v-if="editing === item.id + ':note'"
                  v-model="editDraft"
                  v-focus
                  class="inline-input"
                  placeholder="输入备注，Enter 保存"
                  maxlength="5000"
                  @keyup.enter="commitEdit(item, 'note')"
                  @keyup.esc="editing = ''"
                  @blur="commitEdit(item, 'note')"
                />
                <button v-else class="note-btn ellipsis" :title="item.note || '点击添加备注'" @click="startEdit(item, 'note')">
                  <span :class="{ placeholder: !item.note }">{{ item.note || '添加备注' }}</span>
                </button>
              </td>
              <td class="col-prog">
                <div class="prog-static" :title="progTip(item)">
                  <span>{{ item.progress || 0 }}%</span>
                  <span class="prog-bar"><i :style="{ width: (item.progress || 0) + '%' }"></i></span>
                </div>
              </td>
              <td class="col-time muted">{{ fmtFull(item.read_at) }}</td>
              <td class="col-time muted">{{ fmtFull(item.created_at) }}</td>
              <td class="col-actions sticky-r">
                <div class="action-cell">
                  <div class="move-wrap">
                    <button
                      class="link-btn"
                      :class="{ 'move-active': moveOpenId === item.id }"
                      :aria-expanded="moveOpenId === item.id"
                      title="移动到某个分组"
                      @click.stop="toggleMoveMenu(item, $event)"
                    >移动到</button>
                    <Teleport to="body">
                      <div
                        v-if="moveOpenId === item.id"
                        class="move-menu"
                        :style="{ top: movePos.top + 'px', left: movePos.left + 'px' }"
                        @click.stop
                      >
                        <div class="move-title">移动到分组</div>
                        <div v-if="!groupList.length" class="move-empty">暂无分组，点击下方「管理分组」创建</div>
                        <button
                          v-for="g in groupList"
                          :key="g"
                          class="move-opt"
                          :class="{ chosen: (item.group || '') === g }"
                          @click="moveTo(item, g)"
                        >
                          <FolderOpen :size="13" />
                          <span class="move-name">{{ g }}</span>
                          <Check v-if="(item.group || '') === g" :size="13" />
                        </button>
                        <button v-if="item.group" class="move-opt move-clear" @click="moveTo(item, '')">
                          移出分组
                        </button>
                        <button class="move-new" @click="openGroupManager">管理分组…</button>
                      </div>
                    </Teleport>
                  </div>
                  <button
                    class="link-btn pin-btn"
                    :class="{ pinned: item.pinned }"
                    :title="item.pinned ? '取消置顶' : '在「所有」和该文献所在分组中都置顶'"
                    @click="togglePin(item)"
                  >
                    {{ item.pinned ? '取消置顶' : '置顶' }}
                  </button>
                  <button
                    class="link-btn del-btn"
                    :class="{ danger: confirmUnsave === item.id }"
                    title="从我的文献删除（阅读历史保留）"
                    @click="unsave(item)"
                  >
                    {{ confirmUnsave === item.id ? '确认删除' : '删除' }}
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
          <tbody v-else>
            <tr class="empty-row">
              <td colspan="11" class="empty-td">
                <div class="empty-sticky">
                  <div class="empty-state">
                  <div class="empty-icon"><LibraryBig :size="30" /></div>
                  <h3 v-if="activeGroup">「{{ activeGroup }}」分组里还没有文献</h3>
                  <h3 v-else>{{ items.length ? '没有符合筛选条件的文献' : '我的文献还是空的' }}</h3>
                  <p v-if="activeGroup">点击文献右侧「操作 → 移动到」可将文献移入此分组。</p>
                  <p v-else>{{ items.length ? '试试清空搜索词或切换标签 / 状态筛选。' : '在论文详情页点击「加入我的文献」即可收藏到这里，也可以直接上传 PDF。' }}</p>
                  <div class="empty-actions">
                    <button v-if="activeGroup" class="btn-ghost" @click="activeGroup = ''; onFilterChange()">返回「所有」</button>
                    <button v-if="items.length && !activeGroup" class="btn-ghost" @click="filterQ = ''; filterTag = ''; filterStatus = ''">清空筛选</button>
                    <template v-if="!items.length">
                      <button class="btn-primary" @click="emit('upload')"><Upload :size="15" />上传 PDF</button>
                      <button class="btn-ghost" @click="emit('go-search')">去文献搜索</button>
                    </template>
                  </div>
                  </div>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="filtered.length" class="table-footer">
        <span>共 {{ filtered.length }} 条</span>
        <div class="pager">
          <button class="page-btn" :disabled="page <= 1" @click="page--">‹</button>
          <span class="page-cur">{{ page }} / {{ totalPages }}</span>
          <button class="page-btn" :disabled="page >= totalPages" @click="page++">›</button>
        </div>
        <select v-model.number="pageSize" class="filter-select" @change="onFilterChange">
          <option :value="20">20 条/页</option>
          <option :value="50">50 条/页</option>
          <option :value="100">100 条/页</option>
        </select>
      </div>
    </div>

    <!-- ================= 阅读历史 ================= -->
    <div v-else class="history-wrap">
      <div v-if="loading" class="loading-block"><LoaderCircle :size="24" class="spin" />正在加载阅读历史…</div>
      <template v-else>
        <section v-for="g in groups" :key="g.key" class="hist-group">
          <button class="hist-group-head" @click="toggleGroup(g)">
            <ChevronRight v-if="isCollapsed(g)" :size="16" />
            <ChevronDown v-else :size="16" />
            <span class="hist-group-label">{{ g.label }}</span>
            <span class="hist-group-count">{{ g.items.length }}</span>
            <span class="hist-group-line"></span>
          </button>
          <div v-if="!isCollapsed(g) && g.items.length" class="hist-cards">
            <div v-for="it in g.items" :key="it.id" class="hist-card" @click="emit('open', it.id)">
              <div class="hist-icon"><FileText :size="18" /></div>
              <div class="hist-main">
                <div class="hist-title">{{ it.title }}</div>
                <div class="hist-sub">位置：{{ it.saved ? '我的文献' : '阅读记录' }}<span v-if="it.status !== '未读'"> · {{ it.status }}</span></div>
              </div>
              <span class="hist-time">{{ fmtShort(it.read_at) }}</span>
              <button
                class="hist-clear-btn"
                title="清除这条阅读历史（不影响我的文献）"
                @click.stop="deleteHistory(it)"
              >
                <Trash2 :size="15" /><span>清除</span>
              </button>
            </div>
          </div>
        </section>
        <div v-if="!items.length" class="empty-state history-empty">
          <div class="empty-icon"><History :size="30" /></div>
          <h3>暂无阅读历史</h3>
          <p>检索或上传论文后会自动记录在这里，按今天 / 昨天 / 近7天 / 更早分组。</p>
          <button class="btn-primary" @click="emit('go-search')">去文献搜索</button>
        </div>
      </template>
    </div>

    <!-- 添加文献标签弹窗 -->
    <dialog ref="tagDialog" class="tag-dialog">
      <div class="dlg-head">
        <h3>添加文献标签</h3>
        <button class="icon-btn" aria-label="关闭" @click="tagDialog.close()"><X :size="20" /></button>
      </div>
      <p class="dlg-paper ellipsis" :title="tagTarget?.title">{{ tagTarget?.title }}</p>

      <div v-if="draftTags.length" class="selected-tags">
        <span v-for="t in draftTags" :key="t.name" class="tag-chip sel" :style="{ color: t.color, backgroundColor: t.color + '1c' }">
          {{ t.name }}
          <button class="chip-x" title="移除该标签" @click="draftTags = draftTags.filter(x => x.name !== t.name)"><X :size="11" /></button>
        </span>
      </div>
      <p v-else class="dlg-muted">当前还没有标签，从下方选择或输入新标签。</p>

      <div class="tag-section" :class="{ 'mode-active': tagMode === 'system' }">
        <div class="tag-sec-title">
          <button type="button" class="radio-label" :class="{ on: tagMode === 'system' }" @click="tagMode = 'system'">
            <span class="radio-dot" :class="{ on: tagMode === 'system' }"></span>系统标签
          </button>
        </div>
        <div class="preset-tags">
          <button
            v-for="t in SYSTEM_TAGS"
            :key="t.name"
            class="preset-btn"
            :class="{ chosen: hasDraft(t.name) }"
            :style="hasDraft(t.name) ? { borderColor: t.color, color: t.color, backgroundColor: t.color + '14' } : {}"
            @click="togglePreset(t, true)"
          >
            <Check v-if="hasDraft(t.name)" :size="12" />{{ t.name }}
          </button>
        </div>
      </div>

      <div class="tag-section" :class="{ 'mode-active': tagMode === 'custom' }">
        <div class="tag-sec-title">
          <button type="button" class="radio-label" :class="{ on: tagMode === 'custom' }" @click="selectCustomMode()">
            <span class="radio-dot" :class="{ on: tagMode === 'custom' }"></span>自建标签
          </button>
          <button class="folder-btn" :class="{ open: showAllTags }" @click="showAllTags = !showAllTags">
            <FolderOpen :size="14" />全部标签（{{ existingCustomTags.length }}）
          </button>
        </div>
        <div v-if="showAllTags" class="existing-tags">
          <button
            v-for="t in existingCustomTags"
            :key="t.name"
            class="preset-btn"
            :class="{ chosen: hasDraft(t.name) }"
            :style="{ color: t.color, borderColor: hasDraft(t.name) ? t.color : undefined }"
            @click="tagMode = 'custom'; togglePreset(t)"
          >
            {{ t.name }}
          </button>
          <span v-if="!existingCustomTags.length" class="dlg-muted">还没有自建标签，在下方输入并回车即可创建。</span>
        </div>
        <div class="tag-input-box">
          <input
            ref="tagInputRef"
            v-model="tagInput"
            placeholder="请输入自建标签名，按 Enter 添加；也可直接点右下角「添加」"
            maxlength="24"
            @focus="tagMode = 'custom'"
            @keydown.enter.prevent="addCustomTag"
          />
          <span class="color-preview" :style="{ color: tagColor, backgroundColor: tagColor + '1c' }">{{ tagInput.trim() || '预览' }}</span>
        </div>
        <div class="color-row">
          <span class="color-label">标签颜色（仅自建标签）：</span>
          <button
            v-for="c in PALETTE"
            :key="c"
            class="color-dot"
            :class="{ active: tagColor === c }"
            :style="{
              backgroundColor: c,
              boxShadow: tagColor === c ? '0 0 0 2px #fff, 0 0 0 4px ' + c : 'none',
            }"
            :aria-label="'选择颜色 ' + c"
            @mousedown.prevent
            @click="pickTagColor(c)"
          ></button>
        </div>
      </div>

      <div class="dlg-foot">
        <button class="btn-ghost" @click="tagDialog.close()">取消</button>
        <button class="btn-dark" :disabled="tagSaving" @click="saveTags">{{ tagSaving ? '保存中…' : '添加' }}</button>
      </div>
    </dialog>

    <!-- 管理分组子弹窗 -->
    <dialog ref="groupDialog" class="tag-dialog group-dialog">
      <div class="dlg-head">
        <h3>管理分组</h3>
        <button class="icon-btn" aria-label="关闭管理分组" @click="groupDialog.close()"><X :size="20" /></button>
      </div>
      <p class="dlg-paper group-desc">分组用于整理「我的文献」。删除分组不会删除文献，组内文献仍保留在「所有」中。</p>

      <div class="group-add-row">
        <input
          v-model="newGroupName"
          class="group-input"
          placeholder="输入新分组名称，如：大模型推理"
          maxlength="30"
          @keydown.enter.prevent="addGroup"
        />
        <button class="btn-primary" :disabled="groupBusy || !newGroupName.trim()" @click="addGroup">新增分组</button>
      </div>
      <p v-if="groupErr" class="group-err" role="alert">{{ groupErr }}</p>

      <div class="group-list">
        <div v-if="!groupList.length" class="group-none">还没有分组，在上方输入名称即可创建。</div>
        <div v-for="g in groupList" :key="g" class="group-row">
          <template v-if="renamingGroup === g">
            <input
              v-model="renameDraft"
              v-focus
              class="group-input"
              maxlength="30"
              aria-label="重命名分组"
              @keydown.enter.prevent="saveRenameGroup(g)"
              @keydown.esc="renamingGroup = ''"
            />
            <div class="group-row-btns">
              <button class="btn-primary btn-sm" :disabled="groupBusy" @click="saveRenameGroup(g)">保存</button>
              <button class="btn-ghost btn-sm" @click="renamingGroup = ''">取消</button>
            </div>
          </template>
          <template v-else>
            <div class="group-row-info">
              <FolderOpen :size="16" class="grp-ico" />
              <span class="grp-name">{{ g }}</span>
              <span class="grp-count">{{ items.filter(it => (it.group || '') === g).length }} 篇</span>
            </div>
            <div class="group-row-btns">
              <button class="link-btn rename-btn" @click="startRenameGroup(g)">重命名</button>
              <button
                class="link-btn del-group-btn"
                :class="{ danger: confirmDelGroup === g }"
                @click="deleteGroup(g)"
              >
                {{ confirmDelGroup === g ? '确认删除' : '删除' }}
              </button>
            </div>
          </template>
        </div>
      </div>

      <div class="dlg-foot">
        <button class="btn-dark" @click="groupDialog.close()">完成</button>
      </div>
    </dialog>

    <Transition name="fade">
      <div v-if="toast" class="toast" role="status">{{ toast }}</div>
    </Transition>
  </div>
</template>

<style scoped>
.shelf-page {
  --accent: #08776f;
  --accent-hover: #076c63;
  --accent-soft: #e6f4f1;
  --border: #e3e9ed;
  --ink: #16343b;
  --muted: #6b808c;
  --bg: #ffffff;
  --sub-bg: #f7fafb;
  padding: 26px 30px 40px;
  color: var(--ink);
  font-family: system-ui, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  min-height: calc(100dvh - 68px);
}

/* Toolbar */
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}
.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.btn-primary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  background: var(--accent);
  color: #fff !important;
  border: 1px solid var(--accent);
  border-radius: 8px;
  padding: 9px 16px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}
.btn-primary:hover {
  background: var(--accent-hover) !important;
  color: #fff !important;
}
.btn-primary:disabled {
  opacity: 0.5;
  cursor: default;
}
.btn-sm {
  padding: 5px 12px;
  font-size: 12px;
}
.btn-ghost {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #fff;
  color: var(--ink);
  border: 1px solid #d5e0e3;
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 13px;
  cursor: pointer;
}
.btn-ghost:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent) !important;
  background: #f4fbf9 !important;
}
.btn-ghost:disabled {
  opacity: 0.5;
  cursor: default;
}
.btn-dark {
  background: #173b3a;
  color: #fff;
  border: 0;
  border-radius: 7px;
  padding: 9px 26px;
  font-size: 14px;
  cursor: pointer;
}
.btn-dark:hover {
  background: #0d4d48 !important;
  color: #fff !important;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 7px;
  height: 37px;
  padding: 0 10px 0 12px;
  border: 1px solid #d8e2e5;
  border-radius: 8px;
  background: #fff;
  color: var(--muted);
  width: 230px;
}
.search-box:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px #08776f12;
}
.search-box input {
  flex: 1;
  min-width: 0;
  height: 34px;
  font-size: 13px;
  color: var(--ink);
}
.clear-x {
  display: flex;
  padding: 3px;
  color: var(--muted);
}
.filter-select {
  height: 37px;
  padding: 0 10px;
  border: 1px solid #d8e2e5;
  border-radius: 8px;
  background: #fff;
  color: #415966;
  font-size: 13px;
  outline: none;
  cursor: pointer;
}
.filter-select:focus {
  border-color: var(--accent);
}
.hint-line {
  margin: 10px 0 0;
  font-size: 12px;
  color: #c05621;
}
.section-title {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 24px 0 14px;
}
.section-title h2 {
  margin: 0;
  font: 650 20px system-ui, 'PingFang SC', sans-serif;
  letter-spacing: 0;
  color: var(--ink);
}
.count-pill {
  font-size: 12px;
  color: var(--accent);
  background: var(--accent-soft);
  border-radius: 99px;
  padding: 2px 10px;
}
.err-line {
  color: #c2410c;
  font-size: 13px;
}

/* Table */
.table-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg);
  box-shadow: 0 6px 24px #1b4d3e08;
  overflow: hidden;
}
.table-scroll {
  overflow-x: auto;
}
.lib-table {
  border-collapse: separate;
  border-spacing: 0;
  width: 100%;
  font-size: 13px;
}
.lib-table th {
  background: #f7faf9;
  color: #3d545e;
  font-weight: 600;
  text-align: left;
  padding: 12px 12px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
.lib-table td {
  padding: 11px 12px;
  border-bottom: 1px solid #eef3f4;
  vertical-align: middle;
  background: #fff;
}
.lib-table tbody tr:hover td {
  background: #f6fbf9;
}
.th-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 600;
  font-size: 13px;
  color: #3d545e;
}
.th-btn:hover {
  background: none !important;
  color: var(--accent) !important;
}
.sort-mark {
  color: #94a3ad;
  font-size: 11px;
}
.col-title {
  min-width: 250px;
  max-width: 300px;
}
.col-titlezh {
  min-width: 195px;
  max-width: 230px;
}
.col-cat { min-width: 106px; }
.col-tags { min-width: 165px; }
.col-status { min-width: 100px; }
.col-imp { min-width: 76px; }
.col-note { min-width: 145px; max-width: 200px; }
.col-prog { min-width: 105px; }
.col-time {
  min-width: 142px;
  white-space: nowrap;
}
.col-actions { min-width: 196px; }
.sticky-l {
  position: sticky;
  left: 0;
  z-index: 2;
  box-shadow: 1px 0 0 var(--border);
}
.lib-table th.sticky-l {
  z-index: 4;
  background: #f7faf9;
}
.sticky-r {
  position: sticky;
  right: 0;
  z-index: 2;
  box-shadow: -1px 0 0 var(--border);
}
.lib-table th.sticky-r {
  z-index: 4;
  background: #f7faf9;
}
.lib-table tbody tr:hover td.sticky-l,
.lib-table tbody tr:hover td.sticky-r {
  background: #f6fbf9;
}

.title-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.pdf-icon {
  color: #d96a4b;
  flex: none;
}
.title-link {
  font-size: 13px;
  color: var(--ink);
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
  line-height: 1.5;
  flex: 1;
  min-width: 0;
}
.title-link:hover {
  color: var(--accent) !important;
  background: none !important;
  text-decoration: underline;
}
.ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
}
.placeholder {
  color: #9aaab4;
}
.inline-cell {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: text;
  padding: 5px 6px;
  border-radius: 6px;
  border: 1px solid transparent;
}
.inline-cell:hover {
  border-color: #cfe4e0;
  background: #fbfefd;
}
.inline-cell .ellipsis {
  flex: 1;
  min-width: 0;
}
.mini-btn {
  display: inline-flex;
  padding: 4px;
  color: var(--accent);
  border-radius: 5px;
  flex: none;
}
.mini-btn:hover {
  background: var(--accent-soft) !important;
  color: var(--accent) !important;
}
.inline-input {
  width: 100%;
  height: 31px;
  border: 1px solid var(--accent);
  border-radius: 6px;
  padding: 0 8px;
  font-size: 13px;
  background: #fff;
  color: var(--ink);
}
.cell-select {
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--ink);
  font-size: 13px;
  padding: 5px 4px;
  height: auto;
  width: auto;
  max-width: 110px;
  cursor: pointer;
}
.cell-select:hover,
.cell-select:focus {
  border-color: #cfe4e0;
  background: #fff;
  outline: none;
}
.status-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}
.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex: none;
}
.status-dot.st-未读 { background: #e06464; }
.status-dot.st-在读 { background: #e69b27; }
.status-dot.st-已读 { background: #1fb464; }
.status-select {
  font-size: 13px;
  color: #2c4550;
}

/* Tags */
.tag-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}
.tag-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  max-width: 135px;
}
.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 11px;
  line-height: 1.4;
  padding: 2px 7px;
  border-radius: 5px;
  white-space: nowrap;
}
.tag-chip.sel {
  font-size: 12px;
  padding: 4px 9px;
}
.chip-x {
  display: inline-flex;
  padding: 1px;
  color: inherit;
  border-radius: 3px;
}
.chip-x:hover {
  background: #0001 !important;
}
.add-tag-btn {
  width: 24px;
  height: 24px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid #dce8e5;
  border-radius: 6px;
  color: var(--accent);
  background: #fff;
  flex: none;
}
.add-tag-btn:hover {
  background: var(--accent-soft) !important;
  border-color: var(--accent);
  color: var(--accent) !important;
}

/* Importance */
.imp-wrap {
  position: relative;
  display: inline-block;
}
.imp-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 23px;
  border-radius: 4px;
  color: #fff !important;
  font-size: 12px;
  font-weight: 600;
}
.imp-menu {
  position: fixed;
  z-index: 9999;
}
.imp-menu-inner {
  background: #fff;
  border-radius: 8px;
  box-shadow: 0 8px 30px #123d3324;
  border: 1px solid #e6efed;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.imp-opt {
  padding: 2px;
  display: flex;
  justify-content: center;
  border-radius: 5px;
}
.imp-opt:hover {
  background: #eef6f4 !important;
}

/* Note & Progress */
.note-btn {
  width: 100%;
  text-align: left;
  color: var(--ink);
  font-size: 13px;
  padding: 5px 6px;
  border-radius: 6px;
  border: 1px solid transparent;
}
.note-btn:hover {
  background: #f4faf8 !important;
  border-color: #cfe4e0;
  color: var(--ink) !important;
}
.prog-wrap {
  position: relative;
}
.prog-btn {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  font-size: 13px;
  color: #2c4550;
  padding: 3px 6px;
  border-radius: 6px;
}
.prog-static {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  font-size: 13px;
  color: #2c4550;
  padding: 3px 6px;
  cursor: default;
}
.prog-bar {
  width: 46px;
  height: 3px;
  background: #e6efed;
  border-radius: 3px;
  overflow: hidden;
  display: block;
}
.prog-bar i {
  display: block;
  height: 100%;
  background: var(--accent);
}
.prog-pop {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 30;
  width: 216px;
  background: #fff;
  border: 1px solid #dceae7;
  border-radius: 10px;
  box-shadow: 0 10px 32px #123d3320;
  padding: 12px;
}
.prog-pop.up {
  top: auto;
  bottom: calc(100% + 6px);
}
.prog-quick {
  display: flex;
  gap: 4px;
  margin-bottom: 10px;
}
.prog-quick button {
  flex: 1;
  font-size: 11px;
  padding: 5px 0;
  border-radius: 5px;
  background: #f2f7f6;
  color: #3d545e;
}
.prog-quick button.active,
.prog-quick button:hover {
  background: var(--accent-soft) !important;
  color: var(--accent) !important;
}
.prog-pop input[type='range'] {
  width: 100%;
  accent-color: var(--accent);
}
.prog-pop-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 8px;
}
.prog-num {
  width: 68px;
  height: 30px;
  border: 1px solid #d5e2e0;
  border-radius: 6px;
  padding: 0 6px;
  font-size: 13px;
}
.action-cell {
  display: flex;
  align-items: center;
  gap: 13px;
  white-space: nowrap;
}
.link-btn {
  font-size: 13px;
  color: var(--accent);
}
.link-btn:hover {
  background: none !important;
  color: #05554f !important;
  text-decoration: underline;
}
.link-btn.danger {
  color: #dc2626;
  font-weight: 600;
}
.del-btn {
  color: #5b6e78;
}
.del-btn:hover {
  color: #d9483b !important;
}
.pin-btn.pinned {
  color: #0f5e56;
  font-weight: 600;
}
.pin-mark {
  color: var(--accent);
  flex: none;
}
.move-active {
  text-decoration: underline;
}

/* Group dropdown in section title */
.group-select-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
}
.group-select {
  appearance: none;
  -webkit-appearance: none;
  border: 1.5px solid #cde3de;
  border-radius: 10px;
  background: #fff;
  color: var(--ink);
  font: 650 18px system-ui, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  height: 44px;
  padding: 0 36px 0 38px;
  cursor: pointer;
  outline: none;
  min-width: 150px;
  max-width: 320px;
}
.group-select:hover,
.group-select:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px #08776f12;
}
.group-select-icon {
  position: absolute;
  left: 12px;
  color: var(--accent);
  pointer-events: none;
}
.group-select-caret {
  position: absolute;
  right: 11px;
  color: var(--accent);
  pointer-events: none;
}

/* Move-to menu (fixed so table overflow never clips it) */
.move-wrap {
  display: inline-block;
}
.move-menu {
  position: fixed;
  z-index: 200;
  width: 196px;
  max-height: 340px;
  overflow-y: auto;
  background: #fff;
  border: 1px solid #dceae7;
  border-radius: 10px;
  box-shadow: 0 10px 30px #123d3326;
  padding: 6px;
}
.move-title {
  font-size: 12px;
  color: var(--muted);
  padding: 5px 8px 7px;
  border-bottom: 1px solid #eef4f3;
  margin-bottom: 4px;
}
.move-opt {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 8px;
  font-size: 13px;
  color: #2c4550;
  border-radius: 6px;
  text-align: left;
}
.move-opt:hover {
  background: #f0f9f6 !important;
  color: var(--accent) !important;
}
.move-opt.chosen {
  color: var(--accent);
  background: #f2faf8;
  font-weight: 600;
}
.move-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.move-clear {
  color: #6b808c;
  border-top: 1px dashed #e6efed;
  border-radius: 0 0 6px 6px;
  margin-top: 3px;
}
.move-empty {
  font-size: 12px;
  color: #8a9ba5;
  padding: 8px 6px;
  line-height: 1.5;
}
.move-new {
  width: 100%;
  margin-top: 4px;
  padding: 7px 8px;
  font-size: 12px;
  color: var(--accent);
  background: #f4fbf9;
  border-radius: 6px;
  text-align: left;
}
.move-new:hover {
  background: var(--accent-soft) !important;
}

/* Group manager dialog */
.group-desc {
  margin-bottom: 14px;
  line-height: 1.5;
}
.group-add-row {
  display: flex;
  gap: 10px;
  align-items: center;
}
.group-input {
  flex: 1;
  min-width: 0;
  height: 38px;
  border: 1px solid #d8e5e3;
  border-radius: 8px;
  padding: 0 12px;
  font-size: 13px;
  color: var(--ink);
  background: #fff;
}
.group-input:focus {
  border-color: var(--accent);
  outline: none;
  box-shadow: 0 0 0 3px #08776f12;
}
.group-err {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: #c2410c;
}
.group-list {
  margin-top: 16px;
  border-top: 1px solid #edf2f3;
  max-height: 320px;
  overflow-y: auto;
}
.group-none {
  padding: 26px 0;
  text-align: center;
  font-size: 13px;
  color: var(--muted);
}
.group-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 4px;
  border-bottom: 1px solid #f0f5f4;
}
.group-row-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.grp-ico {
  color: var(--accent);
  flex: none;
}
.grp-name {
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.grp-count {
  font-size: 12px;
  color: #8a9aa3;
  flex: none;
}
.group-row-btns {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: none;
}
.del-group-btn {
  color: #6b808c;
}
.del-group-btn:hover {
  color: #d9483b !important;
}
.muted {
  color: #6f848e;
  font-size: 12.5px;
}

.table-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 16px;
  padding: 12px 16px;
  font-size: 12px;
  color: var(--muted);
  border-top: 1px solid var(--border);
}
.pager {
  display: flex;
  align-items: center;
  gap: 8px;
}
.page-btn {
  width: 28px;
  height: 28px;
  border: 1px solid #dce5e8;
  border-radius: 6px;
  font-size: 16px;
  color: var(--ink);
}
.page-btn:disabled {
  opacity: 0.4;
}
.page-cur {
  min-width: 42px;
  text-align: center;
}

/* Loading & Empty */
.loading-block {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 64px 0;
  color: var(--accent);
  font-size: 14px;
}
.empty-state {
  text-align: center;
  padding: 52px 20px 58px;
}
.empty-td {
  padding: 0 !important;
}
.empty-sticky {
  position: sticky;
  left: 0;
  width: calc(100vw - 300px);
  max-width: calc(100vw - 300px);
  margin: 0 auto;
}
.empty-icon {
  width: 62px;
  height: 62px;
  border-radius: 18px;
  background: var(--accent-soft);
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 0 auto 16px;
}
.empty-state h3 {
  font: 600 16px system-ui, 'PingFang SC', sans-serif;
  color: var(--ink);
  margin: 0 0 8px;
  justify-content: center;
}
.empty-state p {
  color: var(--muted);
  font-size: 13px;
  margin: 0 auto 20px;
  max-width: 420px;
}
.empty-actions {
  display: flex;
  justify-content: center;
  gap: 12px;
}

/* History */
.history-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.hist-group-head {
  display: flex;
  align-items: center;
  width: 100%;
  gap: 8px;
  padding: 12px 4px 10px;
  color: #5a707c;
  font-size: 14px;
  border-radius: 6px;
}
.hist-group-head:hover {
  background: #f4faf8 !important;
  color: var(--accent) !important;
}
.hist-group-label {
  color: #4f6672;
  font-weight: 500;
}
.hist-group-count {
  font-size: 12px;
  color: #8a9aa3;
}
.hist-group-line {
  flex: 1;
  height: 1px;
  background: #edf2f3;
  margin-left: 8px;
}
.hist-cards {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 4px 0 10px;
}
.hist-card {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 15px 20px;
  background: #f7faf9;
  border: 1px solid #eef4f2;
  border-radius: 10px;
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s;
}
.hist-card:hover {
  background: #f0f9f6;
  border-color: #cde7e1;
}
.hist-icon {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid #e4efec;
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.hist-main {
  flex: 1;
  min-width: 0;
}
.hist-title {
  font-size: 14px;
  color: #1d3742;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-bottom: 5px;
}
.hist-card:hover .hist-title {
  color: var(--accent);
}
.hist-sub {
  font-size: 12px;
  color: #7a8e99;
}
.hist-time {
  font-size: 13px;
  color: #7d919c;
  white-space: nowrap;
}
.hist-clear-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 10px;
  font-size: 12px;
  color: #7a8e99;
  border-radius: 7px;
  border: 1px solid transparent;
  white-space: nowrap;
}
.hist-clear-btn:hover {
  background: #fff !important;
  color: #d9483b !important;
  border-color: #f3cfcb;
}
.history-empty {
  background: #fbfdfd;
  border: 1px dashed #dcebe7;
  border-radius: 12px;
  margin-top: 10px;
}

/* Dialog */
.tag-dialog {
  width: min(92vw, 560px);
  border: none;
  border-radius: 14px;
  padding: 24px 28px;
  background: #fff;
  color: var(--ink);
  box-shadow: 0 20px 60px #0d2f2926;
}
.tag-dialog::backdrop {
  background: #102b2938;
}
.dlg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.dlg-head h3 {
  margin: 0;
  font: 650 18px system-ui, 'PingFang SC', sans-serif;
  color: var(--ink);
}
.icon-btn {
  padding: 5px;
  color: #6b808c;
  border-radius: 6px;
}
.icon-btn:hover {
  background: #f0f6f5 !important;
}
.dlg-paper {
  font-size: 12px;
  color: var(--muted);
  margin: 8px 0 16px;
}
.selected-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-bottom: 12px;
}
.dlg-muted {
  font-size: 12px;
  color: #8a9ba5;
  margin: 8px 0 12px;
}
.tag-section {
  border-top: 1px solid #edf2f3;
  padding: 16px 0 4px;
  margin-top: 8px;
}
.tag-sec-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 500;
  color: var(--ink);
  margin-bottom: 12px;
}
.radio-dot {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid #9fb3bc;
  display: inline-block;
  flex: none;
}
.radio-dot.on {
  border-color: var(--accent);
  background: radial-gradient(circle, var(--accent) 45%, #fff 50%);
}
.radio-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 0;
  border: none;
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.radio-label:hover,
.radio-label.on {
  color: var(--accent) !important;
  background: transparent !important;
}
.folder-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: 18px;
  padding: 6px 12px;
  font-size: 12px;
  border: 1px solid #e2ebee;
  border-radius: 7px;
  color: #526a75;
  font-weight: 400;
}
.folder-btn.open,
.folder-btn:hover {
  border-color: var(--accent);
  color: var(--accent) !important;
  background: #f4fbf9 !important;
}
.existing-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px;
  margin-bottom: 12px;
  background: #f7fbfa;
  border-radius: 8px;
  max-height: 130px;
  overflow: auto;
}
.preset-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}
.preset-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 7px 13px;
  font-size: 13px;
  border: 1px solid #e4ecee;
  border-radius: 6px;
  background: #fff;
  color: #3c525d;
}
.preset-btn:hover {
  border-color: #b8dcd6;
  background: #f7fcfb !important;
  color: var(--accent) !important;
}
.preset-btn.chosen {
  font-weight: 600;
}
.tag-input-box {
  margin-top: 12px;
  position: relative;
}
.tag-input-box input {
  width: 100%;
  height: 42px;
  border: 1px solid #d8e5e3;
  border-radius: 7px;
  padding: 0 96px 0 14px;
  font-size: 13px;
  color: var(--ink);
  background: #fff;
}
.tag-input-box input::placeholder {
  color: #52b3a3;
}
.tag-input-box input:focus {
  border-color: var(--accent);
  outline: none;
  box-shadow: 0 0 0 3px #08776f12;
}
.color-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 14px 0 12px;
}
.color-label {
  font-size: 13px;
  color: #4b616b;
}
.color-dot {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 11px;
  padding: 0;
  border: 2px solid transparent;
}
.color-dot {
  transition: box-shadow 0.12s ease;
}
.color-preview {
  position: absolute;
  right: 12px;
  top: 50%;
  transform: translateY(-50%);
  max-width: 80px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 5px;
  pointer-events: none;
}
.dlg-foot {
  display: flex;
  justify-content: flex-end;
  gap: 14px;
  margin-top: 20px;
}

/* Toast */
.toast {
  position: fixed;
  bottom: 28px;
  left: 50%;
  transform: translateX(-50%);
  background: #173b3a;
  color: #fff;
  padding: 10px 20px;
  border-radius: 9px;
  font-size: 13px;
  z-index: 100;
  box-shadow: 0 8px 28px #102b2933;
}
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.2s;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
.spin {
  animation: shelf-spin 0.9s linear infinite;
}
@keyframes shelf-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 900px) {
  .shelf-page {
    padding: 18px 14px 30px;
  }
  .search-box {
    width: 170px;
  }
}
</style>
