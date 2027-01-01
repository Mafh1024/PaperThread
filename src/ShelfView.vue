<script setup>
import { notice } from './labels'
import { computePosition, flip, shift, offset } from '@floating-ui/dom'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { motion, useReducedMotion } from 'motion-v'
import NumberFlow from '@number-flow/vue'
import { toast } from 'vue-sonner'
import { init, use, graphic } from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { dark, prefs } from './preferences'
import { ToggleGroupRoot, ToggleGroupItem } from 'reka-ui'
import { LayoutGrid, List, FileText, Pin, Search, Plus, ChevronDown, ChevronRight, ChevronLeft, ChevronsLeft, ChevronsRight, Inbox, RefreshCw, Rows3, Rows2, ChartColumn, ArrowUpDown, ArrowUp, ArrowDown } from '@lucide/vue'

use([BarChart, GridComponent, SVGRenderer])

const props = defineProps({ mode: { type: String, required: true } })
const emit = defineEmits(['open','upload'])

const reduce = useReducedMotion()
const isSaved = computed(() => props.mode === '我的文献')
const grid = computed(() => isSaved.value && prefs.libraryView === 'grid')
const unavailable = ref(new Set())
function hasCover(item) {
  return (item.has_local_pdf || item.has_cached_pdf || item.has_pdf) && !unavailable.value.has(item.id)
}
function coverUrl(item) {
  // 补传或持久化本地原文后，立即刷新为最新首页截图。
  return '/api/pdf/'+item.id+'/preview'+(item.has_local_pdf ? '?local' : '')
}
const items = ref([])
const loading = ref(false)
const error = ref('')
function showToast(text, isError = false) {
  if (isError) toast.error(notice(text))
  else toast.success(text)
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await fetch('/api/reading?saved=' + isSaved.value)
    if (!res.ok) throw Error('加载失败，请检查后端服务')
    items.value = await res.json()
    unavailable.value.clear()
    selected.value = selected.value.filter(id=>items.value.some(x=>x.id===id))
  } catch (e) {
    error.value = notice(e.message)
  } finally {
    loading.value = false
  }
}
defineExpose({ load })
onMounted(() => {
  load()
  document.addEventListener('click', closePopups)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', closePopups)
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

const filterQ = ref(''),
  quickFilter = ref('all'),
  yearFilter = ref(''),
  statsOpen = ref(false),
  scrolled = ref(false),
  selected = ref([]),
  menu = ref(),
  sort = ref(''),
  ascending = ref(false)
const columns = { read_seconds:'阅读时长', read_at:'最近阅读时间', created_at:'导入时间' }
/* 快速筛选胶囊及其数量统计 */
const filterTabs = computed(() => [
  { id: 'all', label: '全部', count: items.value.length, hue: 'violet' },
  { id: 'pinned', label: '置顶', count: items.value.filter(x => x.pinned).length, hue: 'amber' },
  { id: 'read', label: '已读', count: items.value.filter(x => x.status === '已读').length, hue: 'teal' },
  { id: 'unread', label: '未读', count: items.value.filter(x => x.status !== '已读').length, hue: 'indigo' },
])
const hasActiveFilter = computed(() => Boolean(filterQ.value.trim() || (isSaved.value && (quickFilter.value !== 'all' || yearFilter.value))))
function clearFilters() {
  filterQ.value = ''
  quickFilter.value = 'all'
  yearFilter.value = ''
}
const filtered = computed(() => {
  const q = filterQ.value.trim().toLowerCase()
  const list = items.value.filter((x) => {
    if (isSaved.value) {
      if (quickFilter.value === 'pinned' && !x.pinned) return false
      if (quickFilter.value === 'read' && x.status !== '已读') return false
      if (quickFilter.value === 'unread' && x.status === '已读') return false
      if (yearFilter.value && String(x.year || '') !== yearFilter.value) return false
    }
    return [x.title, x.doi, x.venue, ...x.authors, isSaved.value ? x.note : ''].join(' ').toLowerCase().includes(q)
  })
  if (isSaved.value)
    list.sort((a, b) => {
      const pinDiff = Number(b.pinned) - Number(a.pinned)
      if (pinDiff) return pinDiff
      if (!sort.value) {
        return Math.max(Number(b.read_at || 0), Number(b.created_at || 0))
          - Math.max(Number(a.read_at || 0), Number(a.created_at || 0))
      }
      return (ascending.value ? 1 : -1) * (
        sort.value === 'title'
          ? a.title.localeCompare(b.title)
          : Number(a[sort.value] || 0) - Number(b[sort.value] || 0)
      )
    })
  return list
})
/* 文献微看板：统计已读率、置顶数与按发表年份分布 */
const shelfStats = computed(() => {
  const total = items.value.length
  const readCount = items.value.filter(x => x.status === '已读').length
  const pinnedCount = items.value.filter(x => x.pinned).length
  const totalSec = items.value.reduce((n, x) => n + Number(x.read_seconds || 0), 0)
  const map = new Map()
  for (const x of items.value) {
    const y = String(x.year || '').match(/\d{4}/)?.[0]
    if (y) map.set(y, (map.get(y) || 0) + 1)
  }
  const years = [...map.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(-10)
  return {
    total,
    readCount,
    pinnedCount,
    readRate: total ? Math.round((readCount / total) * 100) : 0,
    totalSec,
    years,
  }
})
const statsChartHost = ref(), hoverYear = ref(null)
let statsChart, statsObserver
function disposeStatsChart() {
  statsObserver?.disconnect()
  statsObserver = null
  statsChart?.dispose()
  statsChart = null
}
function drawStatsChart() {
  if (!statsOpen.value || !isSaved.value || !statsChartHost.value || !shelfStats.value.years.length) {
    disposeStatsChart()
    return
  }
  if (!statsChart) {
    statsChart = init(statsChartHost.value, null, { renderer: 'svg' })
    statsChart.on('mouseover', e => { hoverYear.value = shelfStats.value.years[e.dataIndex] || null })
    statsChart.on('mouseout', () => { hoverYear.value = null })
    statsChart.on('click', e => {
      const picked = shelfStats.value.years[e.dataIndex]?.[0] || ''
      yearFilter.value = yearFilter.value === picked ? '' : picked
    })
    statsObserver = new ResizeObserver(() => statsChart?.resize())
    statsObserver.observe(statsChartHost.value)
  }
  const css = getComputedStyle(statsChartHost.value)
  const c9 = css.getPropertyValue('--cyan-9').trim() || '#00a2c7'
  const i8 = css.getPropertyValue('--indigo-8').trim() || '#8da4ef'
  const p9 = css.getPropertyValue('--pink-9').trim() || '#d6409f'
  const v9 = css.getPropertyValue('--violet-9').trim() || '#6e56cf'
  const labelColor = css.getPropertyValue('--text').trim() || '#334155'
  const inkColor = css.getPropertyValue('--ink').trim() || '#0f172a'
  const normalGrad = new graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: c9 }, { offset: 1, color: i8 }])
  const activeGrad = new graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: p9 }, { offset: 1, color: v9 }])
  const pairs = shelfStats.value.years
  statsChart.setOption({
    animationDuration: 240,
    animation: !matchMedia('(prefers-reduced-motion: reduce)').matches,
    grid: { top: 22, left: 8, right: 8, bottom: 20 },
    xAxis: {
      type: 'category',
      data: pairs.map(([y]) => y),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { fontSize: 11, fontWeight: 500, color: labelColor, margin: 6 },
    },
    yAxis: { type: 'value', show: false, max: v => Math.max(1, v.max) },
    series: [{
      type: 'bar',
      barMaxWidth: 34,
      itemStyle: { borderRadius: [6, 6, 1, 1] },
      label: { show: true, position: 'top', distance: 4, fontSize: 11, fontWeight: 600, color: inkColor },
      emphasis: { itemStyle: { color: activeGrad } },
      data: pairs.map(([y, count]) => ({
        value: count,
        itemStyle: { color: yearFilter.value === y ? activeGrad : normalGrad },
      })),
    }],
  })
}
watch([statsOpen, shelfStats, yearFilter, dark, isSaved], () => nextTick(drawStatsChart))
onBeforeUnmount(disposeStatsChart)
function onTableScroll() {
  closePopups()
  scrolled.value = (table.value?.scrollTop || 0) > 2
}
function formatAuthor(authors) {
  const first = (authors || []).map(a => String(a || '').trim()).find(Boolean)
  return first || '—'
}
// 阅读历史保留日期分组。
const collapsed = ref({})
const sections = computed(() => {
  if (isSaved.value) return [{ label: '', rows: rows.value }]
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const buckets = { 今天: [], 昨天: [], 近7天: [], 更早: [] }
  for (const item of rows.value) {
    const days = Math.ceil((today.getTime() - item.read_at * 1000) / 86400000)
    const label = days <= 0 ? '今天' : days === 1 ? '昨天' : days < 7 ? '近7天' : '更早'
    buckets[label].push(item)
  }
  return Object.entries(buckets)
    .filter(([, rows]) => rows.length)
    .map(([label, rows]) => ({ label, rows }))
})
function order(key) {
  page.value = 1
  ascending.value = sort.value === key ? !ascending.value : key === 'title'
  sort.value = key
}
watch([filterQ, quickFilter, yearFilter], () => {
  page.value = 1
  selected.value = []
})
function closePopups(restoreFocus = false) {
  sizeMenuOpen.value = false
  if (!menu.value) return
  menu.value = null
  const target = menuTrigger
  menuTrigger = null
  if (restoreFocus) nextTick(() => target?.focus?.())
}
const sizeMenuOpen = ref(false), sizeBtn = ref(), sizePopup = ref()
async function toggleSizeMenu() {
  sizeMenuOpen.value = !sizeMenuOpen.value
  if (!sizeMenuOpen.value) return
  await nextTick()
  if (!sizeBtn.value || !sizePopup.value) return
  const { x, y } = await computePosition(sizeBtn.value, sizePopup.value, {
    strategy: 'fixed',
    placement: 'top-start',
    middleware: [offset(4), flip(), shift({ padding: 8 })],
  })
  Object.assign(sizePopup.value.style, { left: x + 'px', top: y + 'px', minWidth: sizeBtn.value.offsetWidth + 'px' })
}
function pickPageSize(n) {
  pageSize.value = n
  sizeMenuOpen.value = false
}
function context(event, item) {
  if (!selected.value.includes(item.id)) selected.value = [item.id]
  showMenu(event, { item })
}
const popup = ref(), menuIndex = ref(0)
let menuTrigger = null
async function showMenu(event, content) {
  menuTrigger = event.currentTarget || document.activeElement
  menuIndex.value = 0
  // 右键以指针为锚点，键盘触发时跟随按钮。
  const point = new DOMRect(event.clientX, event.clientY, 0, 0)
  const anchor = event.clientX || event.clientY ? { getBoundingClientRect: () => point } : event.currentTarget
  menu.value = content
  await nextTick()
  const element = popup.value
  if (!element) return
  const { x, y } = await computePosition(anchor, element, {
    strategy: 'fixed', placement: 'bottom-start', middleware: [flip(), shift({ padding: 8 })],
  })
  Object.assign(element.style, { left: x + 'px', top: y + 'px' })
  element.querySelector('[role="menuitem"]')?.focus()
}
function onMenuKey(event) {
  const buttons = [...(popup.value?.querySelectorAll('[role="menuitem"]') || [])]
  if (!buttons.length) return
  const current = buttons.indexOf(document.activeElement)
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    menuIndex.value = (current + 1 + buttons.length) % buttons.length
    buttons[menuIndex.value]?.focus()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    menuIndex.value = (current - 1 + buttons.length) % buttons.length
    buttons[menuIndex.value]?.focus()
  } else if (event.key === 'Home') {
    event.preventDefault()
    menuIndex.value = 0
    buttons[0]?.focus()
  } else if (event.key === 'End') {
    event.preventDefault()
    menuIndex.value = buttons.length - 1
    buttons[menuIndex.value]?.focus()
  } else if (event.key === 'Escape') {
    event.preventDefault()
    closePopups(true)
  }
}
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
  closePopups()
  editing.value = item.id + ':' + field
  editDraft.value = item[field] || ''
}
async function commitEdit(item, field) {
  if (editing.value !== item.id + ':' + field) return
  editing.value = ''
  const nextVal = editDraft.value.trim()
  const prevVal = item[field]
  if (nextVal === (prevVal || '')) return
  // 乐观更新备注，失败时回滚原值。
  item[field] = nextVal
  try {
    await patchItem(item, { [field]: nextVal })
    showToast('已保存')
  } catch (e) {
    item[field] = prevVal
    showToast(e.message, true)
  }
}
const working = ref(false)
async function request(url, method, body) {
  const res = await fetch(url, {method, headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  const data = await res.json()
  if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '操作未完成，请刷新后重试')
  return data
}
async function perform(fn) {
  if (working.value) return
  working.value = true
  try {
    const message = await fn()
    await load()
    showToast(message)
  } catch(e) {
    await load()
    showToast(e.message,true)
  } finally { working.value = false }
}
// 阅读时长小于 1 小时显示分钟，大于等于 1 小时显示小时。
function duration(seconds) {
  if (!seconds || seconds <= 0) return '0 分钟'
  if (seconds < 3600) {
    return Math.min(59, Math.max(1, Math.round(seconds / 60))) + ' 分钟'
  }
  return (seconds / 3600).toFixed(1).replace(/\.0$/, '') + ' 小时'
}
const page = ref(1), sizeKey = 'pt-size-'+props.mode
const pageSize = ref(Number(localStorage.getItem(sizeKey)) || 20)
const pages = computed(()=>Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))
const rows = computed(()=>filtered.value.slice((page.value-1)*pageSize.value, page.value*pageSize.value))
const table = ref()
const marked = computed(()=>rows.value.filter(x=>selected.value.includes(x.id)).length)
function markPage(on) {
  const set = new Set(selected.value)
  for(const item of rows.value) on ? set.add(item.id) : set.delete(item.id)
  selected.value = [...set]
}
function jump(n) {
  page.value = Math.max(1,Math.min(pages.value,Math.floor(Number(n)) || 1))
}
watch(pageSize,n=>{localStorage.setItem(sizeKey,n);page.value=1})
watch(pages,()=>jump(page.value))
watch([page,sort,ascending,pageSize,filterQ],()=>table.value?.scrollTo(0,0))
const confirmDialog = ref(), confirmState = ref(null)
let confirmTrigger = null
function askConfirm(title, message, action, ids, confirmLabel = '确认') {
  confirmTrigger = menuTrigger || document.activeElement
  confirmState.value = { title, message, action, ids, confirmLabel }
  nextTick(() => confirmDialog.value?.showModal())
}
function closeConfirm() {
  confirmState.value = null
  const target = confirmTrigger
  confirmTrigger = null
  nextTick(() => target?.focus?.())
}
function acceptConfirm() {
  const state = confirmState.value
  confirmDialog.value?.close()
  if (state) executeBatch(state.action, state.ids)
}
async function executeBatch(action, ids) {
  const snapshot = items.value.map(x => ({ ...x }))
  const prevSelected = [...selected.value]
  // 乐观更新：先立即在本地反映变化，接口失败时整体回滚。
  if (action === 'delete') {
    const idSet = new Set(ids)
    items.value = items.value.filter(x => !idSet.has(x.id))
  } else {
    const fields = ['read', 'unread'].includes(action)
      ? { status: action === 'read' ? '已读' : '未读', progress: action === 'read' ? 100 : 0, ...(action === 'unread' ? { read_seconds: 0 } : {}) }
      : { pinned: action === 'pin' }
    for (const item of items.value) {
      if (ids.includes(item.id)) Object.assign(item, fields)
    }
  }
  selected.value = []
  try {
    for (const id of ids) {
      if (action === 'delete') {
        await request(isSaved.value ? '/api/collection/' + id + '?saved=false' : '/api/reading/' + id,
          isSaved.value ? 'PUT' : 'DELETE')
      } else {
        const fields = ['read', 'unread'].includes(action) ? { status: action === 'read' ? '已读' : '未读' } : { pinned: action === 'pin' }
        await request('/api/library/' + id, 'PATCH', fields)
      }
    }
    showToast('已' + ({ delete: isSaved.value ? '移除' : '清除', pin: '置顶', unpin: '取消置顶', read: '标为已读', unread: '标为未读' })[action] + ' ' + ids.length + ' 篇')
  } catch (e) {
    items.value = snapshot
    selected.value = prevSelected
    showToast(e.message, true)
  }
}
async function changeSelected(action) {
  const ids = [...selected.value]
  if (!ids.length) return
  closePopups()
  if (action === 'unread') {
    askConfirm('重置阅读状态', '将选中的 ' + ids.length + ' 篇标为未读并清零进度与阅读时长？', action, ids, '确认重置')
    return
  }
  if (action === 'delete') {
    askConfirm(
      isSaved.value ? '移出我的文献' : '删除阅读历史',
      isSaved.value
        ? '从我的文献移除 ' + ids.length + ' 篇？保留阅读历史和批注。'
        : '清除选中的 ' + ids.length + ' 条阅读历史？我的文献不受影响。',
      action, ids, isSaved.value ? '确认移出' : '确认清除',
    )
    return
  }
  executeBatch(action, ids)
}
function exportReferences() {
  const records = items.value.filter(x=>selected.value.includes(x.id)).map(x=>[
    'TY  - GEN','TI  - '+x.title,...x.authors.map(a=>'AU  - '+a),x.year && 'PY  - '+x.year,
    x.venue && 'T2  - '+x.venue,x.doi && 'DO  - '+x.doi,x.note && 'N1  - '+x.note.replaceAll('\n',' '),'ER  - '
  ].filter(Boolean).join('\r\n'))
  const link=document.createElement('a')
  link.href=URL.createObjectURL(new Blob([records.join('\r\n\r\n')],{type:'application/x-research-info-systems'}))
  link.download='我的文献.ris'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),1000)
}

const confirmClearAll = ref(false),
  clearing = ref(false)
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
    selected.value = []
    showToast('已清空阅读历史（我的文献不受影响）')
  } catch (e) {
    showToast(e.message, true)
  } finally {
    clearing.value = false
  }
}
</script>

<template>
  <div class="shelf" @keydown.esc="closePopups(true)">
    <div class="collection" :class="{ grid, compact: prefs.density === 'compact' }">
    <div class="toolshelf">
      <ToggleGroupRoot v-if="isSaved" type="single" class="views" aria-label="文献视图"
        :model-value="prefs.libraryView" @update:model-value="value => { if (value) prefs.libraryView = value }">
        <ToggleGroupItem value="grid" title="图标视图" aria-label="图标视图">
          <motion.i v-if="prefs.libraryView === 'grid'" class="view-pill" aria-hidden="true"
            :layout-id="reduce ? undefined : 'shelf-view-pill'" :transition="{ type:'spring', stiffness:450, damping:34 }"/>
          <LayoutGrid :size="16"/><span>图标视图</span>
        </ToggleGroupItem>
        <ToggleGroupItem value="list" title="列表" aria-label="列表">
          <motion.i v-if="prefs.libraryView === 'list'" class="view-pill" aria-hidden="true"
            :layout-id="reduce ? undefined : 'shelf-view-pill'" :transition="{ type:'spring', stiffness:450, damping:34 }"/>
          <List :size="17"/><span>列表</span>
        </ToggleGroupItem>
      </ToggleGroupRoot>
      <button v-if="!grid" class="density-btn" :aria-pressed="prefs.density === 'compact'"
        :title="prefs.density === 'compact' ? '切换为舒适行距' : '切换为紧凑行距'"
        @click="prefs.density = prefs.density === 'compact' ? 'comfortable' : 'compact'">
        <component :is="prefs.density === 'compact' ? Rows3 : Rows2" :size="16"/>
      </button>
      <button v-if="isSaved" class="stats-toggle" :aria-pressed="statsOpen"
        :title="statsOpen ? '收起文献统计看板' : '展开文献统计看板'" @click="statsOpen = !statsOpen">
        <ChartColumn :size="15"/><span>统计</span>
      </button>
      <button title="刷新列表" @click="load"><RefreshCw :size="15"/></button>
      <button v-if="!isSaved" class="btn-outline" :class="{danger:confirmClearAll}" :disabled="clearing||!items.length" @click="clearAllHistory">{{confirmClearAll?'确认清除全部记录？':'一键清除阅读历史'}}</button>
      <label class="shelf-search"><Search :size="16"/><input aria-label="筛选文献" v-model="filterQ" type="search" :placeholder="isSaved?'标题、作者、DOI 或备注':'搜索阅读历史'"/></label>
    </div>
    <div v-if="isSaved && statsOpen" class="stats-panel pt-stagger" style="--i:0">
      <div class="stats-kpi">
        <div class="kpi-head">
          <strong>馆藏概览</strong>
          <button v-if="yearFilter" type="button" class="year-clear" @click="yearFilter = ''">年份：{{ yearFilter }} ×</button>
        </div>
        <div class="kpi-nums">
          <div><b class="kpi-val"><NumberFlow :value="shelfStats.total"/></b><small>总馆藏</small></div>
          <div><b class="kpi-val teal"><NumberFlow :value="shelfStats.readCount"/></b><small>已读</small></div>
          <div><b class="kpi-val amber"><NumberFlow :value="shelfStats.pinnedCount"/></b><small>已置顶</small></div>
        </div>
        <div class="read-meter">
          <div class="read-meter-head"><span>已读进度</span><b><NumberFlow :value="shelfStats.readRate"/>%</b></div>
          <div class="read-bar"><span :style="{ width: shelfStats.readRate + '%' }"></span></div>
        </div>
      </div>
      <div class="stats-chart-box">
        <div class="kpi-head">
          <strong>发表年份分布</strong>
          <small v-if="hoverYear">{{ hoverYear[0] }} 年 · {{ hoverYear[1] }} 篇（点击筛选）</small>
          <small v-else-if="shelfStats.years.length">点击柱体按年份筛选</small>
        </div>
        <div v-if="shelfStats.years.length" ref="statsChartHost" class="stats-chart" aria-label="馆藏发表年份分布"></div>
        <p v-else class="stats-empty">暂无可统计的发表年份</p>
      </div>
    </div>
    <div v-if="selected.length" class="batch">
      <input v-if="grid" type="checkbox" aria-label="全选本页" :checked="!!rows.length && marked===rows.length"
        :indeterminate="marked>0 && marked<rows.length" @change="markPage($event.target.checked)"/>
      <b>{{'已选 '+selected.length+' 篇'}}</b>
      <button @click="selected=[]">取消选择</button>
      <button v-if="marked===rows.length && selected.length<filtered.length && filtered.length<=500" @click="selected=filtered.map(x=>x.id)">{{'全选 '+filtered.length+' 篇'}}</button>
      <button v-if="isSaved" @click="exportReferences">导出题录</button>
      <button class="danger" @click="changeSelected('delete')">{{isSaved?'移出我的文献':'删除所选'}}</button>
    </div>
    <div v-else-if="isSaved" class="summary">
      <input v-if="grid" type="checkbox" aria-label="全选本页" title="全选本页" :disabled="!rows.length"
        :checked="false" @change="markPage($event.target.checked)"/>
      <span><NumberFlow :value="filtered.length"/> 篇</span>
      <span>累计阅读 {{ duration(filtered.reduce((n,x)=>n+x.read_seconds,0)) }}</span>
      <div class="quick-filters" role="group" aria-label="快速状态筛选">
        <button
          v-for="tab in filterTabs"
          :key="tab.id"
          type="button"
          class="qf-chip"
          :class="{ active: quickFilter === tab.id }"
          :aria-pressed="quickFilter === tab.id"
          :style="{ '--c3': `var(--${tab.hue}-3)`, '--c9': `var(--${tab.hue}-9)`, '--c11': `var(--${tab.hue}-11)` }"
          @click="quickFilter = tab.id"
        >
          <motion.i v-if="quickFilter === tab.id" class="qf-pill" aria-hidden="true"
            :layout-id="reduce ? undefined : 'shelf-quick-filter'" :transition="{ type:'spring', stiffness:450, damping:34 }"/>
          <span>{{ tab.label }}</span>
          <small>{{ tab.count }}</small>
        </button>
      </div>
      <div class="compact-sort">
        <select aria-label="排序" :value="sort" @change="order($event.target.value)">
          <option value="">最近打开</option>
          <option value="title">原文标题</option>
          <option v-for="(label,key) in columns" :key="key" :value="key">{{label}}</option>
        </select>
        <button aria-label="切换排序方向" :disabled="!sort" @click="ascending=!ascending">
          <ArrowUp v-if="ascending" :size="15"/><ArrowDown v-else :size="15"/>
        </button>
      </div>
    </div>
    <p v-if="error" role="alert">{{ error }} <button @click="load">重新加载</button></p>
    <div ref="table" class="table-wrap" @scroll="onTableScroll">
      <motion.div v-if="grid" class="tiles" :initial="reduce ? false : {opacity:0, y:4}"
        :animate="{opacity:1, y:0}" :transition="{duration:.17}">
        <template v-if="loading && !items.length">
          <div v-for="n in 6" :key="'sk-'+n" class="tile tile-skeleton" aria-hidden="true">
            <div class="sheet skeleton"></div>
            <span class="skeleton sk-title"></span>
            <span class="skeleton sk-title short"></span>
          </div>
        </template>
        <div v-for="(item,i) in rows" :key="item.id" class="tile pt-stagger" :style="{ '--i': i }" :class="{chosen:selected.includes(item.id)}"
          @contextmenu.prevent="context($event,item)">
          <button class="sheet" :title="'查看 · '+item.title" @click="emit('open',item.id)">
            <img v-if="hasCover(item)" :src="coverUrl(item)" alt="" loading="lazy" draggable="false"
              @error="unavailable.add(item.id)"/>
            <div v-else class="record">
              <FileText :size="16"/><b>{{item.title}}</b><span>{{item.authors.join(', ')}}</span>
              <span>{{[item.venue,item.year].filter(Boolean).join(' · ')}}</span>
            </div>
          </button>
          <label class="pick"><input type="checkbox" :aria-label="'选择 '+item.title" v-model="selected" :value="item.id"/></label>
          <button class="tile-title" :title="item.title" @click="emit('open',item.id)">
            <Pin v-if="item.pinned" :size="14"/><span>{{item.title}}</span>
          </button>
          <div class="byline">
            <span class="author-text" :title="item.authors?.join('、')">{{ formatAuthor(item.authors) }}</span>
            <span>{{ duration(item.read_seconds) }}</span>
          </div>
          <input v-if="editing===item.id+':note'" v-focus v-model="editDraft" aria-label="备注"
            @blur="commitEdit(item,'note')" @keydown.enter="$event.target.blur()" @keydown.esc="editing=''"/>
          <button v-else-if="item.note" class="note" @click="startEdit(item,'note')" :title="item.note">{{item.note}}</button>
        </div>
      </motion.div>
      <motion.table v-else :class="{saved:isSaved}" :initial="reduce ? false : {opacity:0}"
        :animate="{opacity:1}" :transition="{duration:.15}">
        <thead :class="{ stuck: scrolled }">
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label="全选本页" title="全选本页"
                :checked="!!rows.length && marked===rows.length"
                :indeterminate="marked>0 && marked<rows.length"
                @change="markPage($event.target.checked)"
              />
            </th>
            <th>
              <button v-if="isSaved" class="sort-btn" :class="{ active: sort === 'title' }" @click="order('title')">
                原文标题
                <ArrowUp v-if="sort === 'title' && ascending" :size="13"/>
                <ArrowDown v-else-if="sort === 'title'" :size="13"/>
                <ArrowUpDown v-else class="sort-idle" :size="13"/>
              </button><template v-else>原文标题</template>
            </th>
            <th>作者</th>
            <template v-if="isSaved">
              <th
                v-for="(label,key) in columns"
                :key="key"
              >
                <button class="sort-btn" :class="{ active: sort === key }" @click="order(key)">
                  {{ label }}
                  <ArrowUp v-if="sort === key && ascending" :size="13"/>
                  <ArrowDown v-else-if="sort === key" :size="13"/>
                  <ArrowUpDown v-else class="sort-idle" :size="13"/>
                </button>
              </th>
              <th>备注</th>
            </template>
            <th v-else>最近打开时间</th>
          </tr>
        </thead>
        <tbody v-if="loading && !items.length" aria-hidden="true">
          <tr v-for="n in 5" :key="'sk-row-'+n">
            <td><span class="skeleton sk-cell narrow"></span></td>
            <td><span class="skeleton sk-cell"></span></td>
            <td><span class="skeleton sk-cell short"></span></td>
            <template v-if="isSaved">
              <td v-for="m in 4" :key="m"><span class="skeleton sk-cell short"></span></td>
            </template>
            <td v-else><span class="skeleton sk-cell short"></span></td>
          </tr>
        </tbody>
        <tbody v-for="block in sections" :key="block.label">
          <tr v-if="block.label">
            <th colspan="4" class="period">
              <button @click="collapsed[block.label] = !collapsed[block.label]">
                {{ collapsed[block.label] ? '▸' : '▾' }} {{ block.label }} · {{ block.rows.length }}
              </button>
            </th>
          </tr>
          <tr
            v-for="(item,i) in block.rows"
            v-show="!collapsed[block.label]"
            :key="item.id"
            class="pt-stagger"
            :style="{ '--i': i }"
            :class="{ chosen: selected.includes(item.id) }"
            @contextmenu.prevent="context($event, item)"
          >
            <td>
              <input type="checkbox" :aria-label="'选择 ' + item.title" v-model="selected" :value="item.id" />
            </td>
            <td>
              <button class="title" :title="item.title" @click="emit('open', item.id)">
                <FileText :size="16"/>
                <span class="paper">
                  <span class="paper-title"><Pin v-if="isSaved && item.pinned" :size="13"/>{{ item.title }}</span>
                </span>
              </button>
            </td>
            <td class="author-cell" :title="item.authors?.join('、')">{{ formatAuthor(item.authors) }}</td>
            <template v-if="isSaved">
              <td :title="item.read_seconds+' 秒'">{{duration(item.read_seconds)}}</td>
              <td class="date" :data-label="'最近阅读时间'">{{ item.status === '未读' ? '—' : fmtFull(item.read_at) }}</td>
              <td class="date" :data-label="'导入时间'">{{ fmtFull(item.created_at) }}</td>
              <td>
                <input
                  v-if="editing === item.id + ':note'"
                  v-focus
                  v-model="editDraft"
                  aria-label="备注"
                  @blur="commitEdit(item, 'note')"
                  @keydown.enter="$event.target.blur()"
                  @keydown.esc="editing = ''"
                />
                <button v-else class="note" @click="startEdit(item, 'note')" :title="item.note || '点击编辑备注'">
                  {{ item.note || '无' }}
                </button>
              </td>
            </template>
            <td v-else class="last-opened">{{ fmtFull(item.read_at) }}</td>
          </tr>
        </tbody>
      </motion.table>
      <div class="empty" v-if="!loading && !error && !filtered.length">
        <Inbox :size="36" :stroke-width="1.4"/>
        {{
          hasActiveFilter ? '没有符合条件的文献' : !isSaved ? '暂无阅读历史' : '拖入论文，或在详情页加入我的文献'
        }}
        <button class="primary" v-if="isSaved && !hasActiveFilter" @click="emit('upload')"><Plus :size="16"/>选择论文文件</button>
        <button v-if="hasActiveFilter" class="btn-outline" @click="clearFilters">清空筛选</button>
      </div>
      <div class="pager" v-if="filtered.length">
        <span>{{'共 '+filtered.length+' 条'}}</span>
        <button
          ref="sizeBtn"
          type="button"
          class="size-trigger"
          aria-label="每页条数"
          aria-haspopup="listbox"
          :aria-expanded="sizeMenuOpen"
          @click.stop="toggleSizeMenu"
        >
          <span>{{ pageSize }} 条/页</span>
          <ChevronDown :size="14" />
        </button>
        <button title="首页" :disabled="page<=1" @click="jump(1)"><ChevronsLeft :size="16"/></button>
        <button title="上一页" :disabled="page<=1" @click="jump(page-1)"><ChevronLeft :size="16"/></button>
        <input aria-label="跳转页码" type="number" min="1" :max="pages" :value="page" @change="e=>{jump(e.target.value);e.target.value=page}" @keydown.enter="$event.target.blur()"/>
        <span>/ {{pages}}</span>
        <button title="下一页" :disabled="page>=pages" @click="jump(page+1)"><ChevronRight :size="16"/></button>
        <button title="末页" :disabled="page>=pages" @click="jump(pages)"><ChevronsRight :size="16"/></button>
      </div>
    </div>
    </div>
    <Teleport to="body">
      <div v-if="sizeMenuOpen" ref="sizePopup" class="size-popover" role="listbox" aria-label="每页条数" @click.stop>
        <button
          v-for="n in [10,20,50,100]"
          :key="n"
          type="button"
          role="option"
          :aria-selected="pageSize === n"
          :class="{ active: pageSize === n }"
          @click="pickPageSize(n)"
        >{{ n }} 条/页</button>
      </div>
    </Teleport>
    <div v-if="menu" ref="popup" class="menu" role="menu" aria-label="文献操作" @keydown="onMenuKey">
      <button role="menuitem" :tabindex="menuIndex === 0 ? 0 : -1" @click="emit('open',menu.item.id)">查看</button>
      <button v-if="hasCover(menu.item)" role="menuitem" tabindex="-1" @click="emit('open',menu.item.id,true)">阅读原文</button>
      <template v-if="isSaved">
        <button role="menuitem" tabindex="-1" @click="startEdit(menu.item,'note')">{{menu.item.note?'编辑备注':'添加备注'}}</button>
        <button role="menuitem" tabindex="-1" @click="changeSelected('read')">标为已读</button>
        <button role="menuitem" tabindex="-1" @click="changeSelected('unread')">重置为未读</button>
        <button role="menuitem" tabindex="-1" @click="changeSelected(menu.item.pinned?'unpin':'pin')">{{menu.item.pinned?'取消置顶':'置顶'}}</button>
        <button role="menuitem" tabindex="-1" @click="exportReferences">导出题录</button>
      </template>
      <button role="menuitem" tabindex="-1" class="danger" @click="changeSelected('delete')">{{isSaved?'移出我的文献':'删除所选'}}（{{selected.length}}）</button>
    </div>
    <dialog ref="confirmDialog" class="confirm-dialog" aria-labelledby="confirm-title" @close="closeConfirm" @click.self="confirmDialog?.close()">
      <h2 id="confirm-title">{{ confirmState?.title }}</h2>
      <p>{{ confirmState?.message }}</p>
      <div class="confirm-actions">
        <button type="button" class="btn-outline" @click="confirmDialog?.close()">取消</button>
        <button type="button" class="btn-danger" @click="acceptConfirm">{{ confirmState?.confirmLabel }}</button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.shelf {
  display:flex; height:calc(100dvh - var(--topbar)); position:relative;
  color:var(--text);
  font-size: 13px;
}
.toolshelf,
.toolshelf label {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.toolshelf {
  margin-bottom: 12px;
  gap: 10px;
}
.toolshelf label,
select {
  border:1px solid var(--border);
  border-radius: 7px;
  padding: 0 12px;
  height: 38px;
  background:var(--base);
  color: inherit;
  font: inherit;
}
.toolshelf label.shelf-search { margin-left:auto; flex:1; max-width:340px; flex-wrap:nowrap }
.toolshelf label input {
  width: 100%;
  min-width: 95px;
}
.btn-outline {
  border: 1px solid var(--border);
  border-radius: 7px;
  height: 38px;
  padding: 0 14px;
  background: var(--base);
  color: var(--text);
  white-space: nowrap;
}
.btn-outline:hover:not(:disabled) {
  border-color: var(--blue);
  background: var(--wash);
  color: var(--blue);
}
.btn-outline.danger {
  border-color: var(--danger);
  color: var(--danger);
}
.table-wrap {
  overflow: auto;
  min-height: 0;
  flex: 1;
}
table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
th,
td {
  border-bottom: 1px solid var(--line);
  padding: 9px 12px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
th {
  background:linear-gradient(90deg,var(--indigo-2),var(--violet-2));
  color:var(--ink);
  font-weight: 600;
  padding-block: 9px;
}
.period {
  background:var(--surface);
  color:var(--violet-11);
}
.period button {
  background:var(--grad-text); -webkit-background-clip:text; background-clip:text; color:transparent; font-weight:600;
}
td:nth-child(2) {
  width: 44%;
  min-width: 220px;
  white-space: normal;
}
table:not(.saved) td:nth-child(2) {
  width: 54%;
}
table:not(.saved) .author-cell {
  width: 20%;
}
table:not(.saved) .last-opened {
  width: 22%;
}
.title {
  text-align: left;
  line-height: 1.6;
  font-size: 14px;
  font-weight:var(--fontWeightSemibold);
  color: var(--ink);
  overflow-wrap: anywhere;
  align-items:flex-start;
}
.title:hover,
.read {
  color: var(--blue);
}
.note {
  display: block;
  width: 88px;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: left;
}
td input:not([type]) {
  width: 88px;
  border-bottom: 1px solid var(--blue);
}
input[type='checkbox'] {
  width: 15px;
  height: 15px;
  margin: 0;
  accent-color: var(--blue);
  cursor: pointer;
}
tbody tr:hover,
.chosen {
  background:var(--wash);
}
.menu {
  border: 1px solid var(--border);
  border-radius: 10px;
  background:var(--elevated);
  box-shadow: var(--shadow16);
  color: inherit;
  position: fixed;
  width: 206px;
  padding: 6px;
  max-height: min(360px,90vh);
  overflow: auto;
  z-index: 10;
}
.menu button:focus-visible { background:var(--wash); color:var(--blue); outline:none }
.confirm-dialog h2 { margin:0 0 10px; font-size:18px }
.confirm-dialog p { margin:0 0 20px; color:var(--text); line-height:1.65 }
.confirm-actions { display:flex; justify-content:flex-end; gap:10px }
.btn-danger { background:var(--danger); color:#fff; height:38px; padding:0 16px; border-radius:7px; font-weight:600 }
.btn-danger:hover:not(:disabled) { opacity:.9; background:var(--danger); color:#fff }
.compact th,.compact td { padding:7px 8px; font-size:12px }
.compact .paper-title { -webkit-line-clamp:1 }
.density-btn[aria-pressed=true] { background:var(--wash); color:var(--blue) }
.tile-skeleton .sheet { border:0 }
.sk-title { height:13px; width:100%; margin-top:2px }
.sk-title.short { width:68% }
.sk-cell { height:14px; width:80% }
.sk-cell.short { width:56px }
.sk-cell.narrow { width:18px }
.menu button {
  padding: 9px 12px;
  width: 100%;
  text-align: left;
  overflow-wrap: anywhere;
}
.danger { color:var(--danger) }
.collection { min-width:0; flex:1; display:flex; flex-direction:column; padding:var(--spacingHorizontalXXL) var(--spacingHorizontalXXL) 0; container-type:inline-size }
.pager,.batch,.summary { display:flex; align-items:center; gap:6px }
.summary,.batch { flex-wrap:wrap; gap:16px; min-height:40px; margin-bottom:8px; font-size:13px }
.batch { padding:6px 10px; background:linear-gradient(90deg,var(--violet-3),var(--cyan-3)); color:var(--violet-11); border-radius:8px }
@media(prefers-reduced-motion:no-preference) {
  .batch { animation:pt-pop var(--dur-2) var(--ease-out) }
  .menu { animation:pt-pop var(--dur-2) var(--ease-out); transform-origin:top left }
  .empty > svg { animation:pt-float 4s ease-in-out infinite }
}
thead { position:sticky; top:0; z-index:2; transition:box-shadow var(--dur-2) var(--ease-out) }
thead.stuck { box-shadow:0 6px 18px -10px rgba(15,23,42,.24) }
.sort-btn { gap:4px; padding:2px 4px; border-radius:6px; font-weight:600; color:var(--ink) }
.sort-btn.active { color:var(--violet-11) }
.sort-idle { opacity:.68; color:var(--text); transition:opacity var(--dur-1) var(--ease-out) }
.sort-btn:hover .sort-idle { opacity:1 }
.stats-toggle {
  height:36px; padding:0 11px !important; border:1px solid var(--line); border-radius:9px;
  background:var(--surface); color:var(--text); font-size:13px; font-weight:550; gap:6px
}
.stats-toggle:hover,.stats-toggle[aria-pressed=true] {
  border-color:var(--violet-8); background:var(--violet-3); color:var(--violet-11)
}
/* 文献统计微看板（可折叠） */
.stats-panel {
  display:grid; grid-template-columns:minmax(220px,300px) minmax(0,1fr); gap:16px;
  padding:14px 18px; margin-bottom:12px; border-radius:14px;
  background:linear-gradient(135deg,color-mix(in srgb,var(--violet-2) 85%,transparent),color-mix(in srgb,var(--cyan-2) 72%,transparent));
  border:1px solid color-mix(in srgb,var(--violet-6) 55%,var(--line));
}
.kpi-head { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:10px }
.kpi-head strong { font-size:13px; font-weight:650; color:var(--ink) }
.kpi-nums { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px; margin-bottom:12px }
.kpi-nums > div {
  padding:8px 10px; border-radius:10px;
  background:color-mix(in srgb,var(--base) 82%,transparent); border:1px solid var(--line)
}
.kpi-val { display:block; font-size:19px; line-height:1.25; font-weight:700; color:var(--violet-11); font-variant-numeric:tabular-nums }
.kpi-val.teal { color:var(--teal-11) }
.kpi-val.amber { color:var(--amber-11) }
.read-meter-head { display:flex; justify-content:space-between; font-size:12px; color:var(--muted); margin-bottom:5px }
.read-meter-head b { color:var(--violet-11); font-variant-numeric:tabular-nums }
.read-bar { height:6px; border-radius:999px; background:var(--slate-4); overflow:hidden }
.read-bar span { display:block; height:100%; border-radius:inherit; background:var(--grad-brand); transition:width var(--dur-3) var(--ease-out) }
.stats-chart-box { display:flex; flex-direction:column; min-width:0 }
.stats-chart { flex:1; min-height:92px; width:100% }
.stats-empty { margin:auto; font-size:12.5px; color:var(--muted) }
.year-clear {
  padding:2px 8px !important; border-radius:999px; font-size:11.5px; font-weight:600;
  background:var(--pink-3); color:var(--pink-11)
}
/* 快速状态筛选胶囊 */
.quick-filters { display:flex; align-items:center; gap:4px; flex-wrap:wrap }
.qf-chip {
  position:relative; isolation:isolate; padding:4px 10px; border-radius:999px;
  font-size:12.5px; font-weight:550; color:var(--text); gap:5px;
  border:1px solid transparent
}
.qf-chip:hover { color:var(--c11); background:color-mix(in srgb,var(--c3) 55%,transparent) }
.qf-chip.active { color:var(--c11); font-weight:600 }
.qf-chip.active:hover { background:transparent }
.qf-pill {
  position:absolute; inset:0; z-index:-1; border-radius:inherit;
  background:var(--c3); border:1px solid color-mix(in srgb,var(--c9) 35%,transparent)
}
.qf-chip small { font-size:11.5px; color:inherit; opacity:.88; font-variant-numeric:tabular-nums }
.pager { min-height:48px; border-top:1px solid var(--line); justify-content:flex-end; flex-wrap:wrap; padding:10px 4px 18px; margin-top:4px }
.pager > span:first-child { margin-right:auto }
.pager input { width:54px; text-align:center; border:1px solid var(--line); height:30px; border-radius:5px }
.pager button { padding:6px }
.size-trigger {
  height: 30px;
  padding: 0 10px !important;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--base);
  color: var(--ink);
  font-size: 13px;
  gap: 6px;
  white-space: nowrap;
}
.size-trigger:hover { border-color: var(--blue); background: var(--wash); color: var(--blue) }
.saved .title { width:100%; gap:8px }
button:disabled { opacity:.36; cursor:default }
@media(max-width:1160px){.collection{padding-inline:12px}td,th{font-size:12px;padding-inline:5px}}
.toolshelf input:focus-visible { outline:none }
.toolshelf label:focus-within { border-color:var(--blue); box-shadow:0 0 0 3px var(--wash) }
.toolshelf button:not(.btn-primary):not(.btn-outline),td .more { padding:7px }
.read { color:var(--blue); font-weight:600 }
progress { appearance:none; display:block; height:3px; width:52px; border:0; border-radius:4px; overflow:hidden; margin-top:4px }
progress::-webkit-progress-bar { background:var(--line) }
progress::-webkit-progress-value { background:var(--solid) }
.title svg { color:var(--blue); margin-top:3px }
.paper-title { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden }
.title:hover { background:transparent; color:var(--blue) }
.paper { flex:1; min-width:0 }
.paper-title svg { vertical-align:top; margin:3px 5px 0 0 }
.saved .title { width:100%; gap:8px }
.saved td:nth-child(2) { width:40%; max-width:460px }
.author-cell {
  min-width: 104px;
  max-width: 150px;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text);
}
.author-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--muted);
}
.byline { margin-top:0; display:flex; align-items:center; justify-content:space-between; gap:8px; font-size:12px; color:var(--blue) }
.byline span:last-child { white-space:nowrap }
.compact-sort { display:none; margin-left:auto; align-items:center; gap:4px }
.grid .compact-sort { display:flex }
.compact-sort select { height:31px; font-size:13px; padding:2px 6px }
.compact-sort button {
  height:31px; width:31px; padding:0; justify-content:center;
  border:1px solid var(--border); border-radius:7px; background:var(--base); color:var(--text)
}
.compact-sort button:not(:disabled):hover { border-color:var(--violet-8); background:var(--violet-3); color:var(--violet-11) }
.views { display:flex; background:var(--surface); padding:3px; border:1px solid var(--line); border-radius:10px; gap:2px }
.views button {
  position:relative; isolation:isolate; font-size:13px; gap:6px; padding:5px 10px;
  color:var(--muted); border-radius:7px; white-space:nowrap;
  transition:color var(--dur-2) var(--ease-out)
}
.views button:hover { background:transparent; color:var(--ink) }
.views button[data-state=on] { color:var(--violet-11); font-weight:600 }
.view-pill {
  position:absolute; inset:0; z-index:-1; border-radius:inherit;
  background:var(--base); box-shadow:var(--shadow4)
}
.views span { margin:0 }
.tiles { display:grid; grid-template-columns:repeat(auto-fill,minmax(210px,1fr)); gap:26px 18px; padding:4px 5px 22px }
.tile { position:relative; min-width:0; display:flex; flex-direction:column; gap:9px; border-radius:13px }
.tile.chosen { background:transparent }
.sheet {
  width:100%; aspect-ratio:1.42; overflow:hidden; justify-content:center; align-items:stretch;
  background:#fff; padding:0; border:1px solid var(--border); border-radius:11px; position:relative;
  box-shadow:0 2px 10px -6px rgba(15,23,42,.18);
  transition:transform var(--dur-3) var(--ease-out),box-shadow var(--dur-3) var(--ease-out),border-color var(--dur-2) var(--ease-out)
}
.tile:hover .sheet {
  transform:translateY(-4px); border-color:var(--violet-7);
  box-shadow:0 14px 30px -14px color-mix(in srgb,var(--violet-9) 55%,transparent)
}
.sheet img {
  width:100%; height:100%; object-fit:cover; object-position:top center; background:#fff;
  border-radius:0; box-shadow:none; transition:transform .22s var(--curveEasyEase)
}
.record {
  width:100%; height:100%; text-align:left; padding:16px; font:11px/1.4 var(--serif);
  color:#333b51; background:#fff; overflow-wrap:anywhere; overflow:hidden;
  border-top:4px solid transparent;
  background-image:linear-gradient(#fff,#fff),var(--grad-brand);
  background-origin:border-box; background-clip:padding-box,border-box
}
.record b,.record span { display:block; margin-top:8px }
.record span { font-size:9px; color:#697590 }
.chosen .sheet { outline:2px solid var(--violet-9); outline-offset:2px }
.tile .more,.pick {
  position:absolute; top:8px; width:26px; height:26px; background:var(--base); border-radius:7px;
  display:flex; align-items:center; justify-content:center; box-shadow:var(--shadow4); color:var(--text);
  transition:opacity var(--dur-2) var(--ease-out),transform var(--dur-2) var(--ease-spring)
}
.pick { left:8px; cursor:pointer }
.tile .more { right:8px }
.tile .more:hover,.tile-title:hover { color:var(--blue) }
.tile-title { min-height:2.9em; font-size:14px; font-weight:600; line-height:1.45; text-align:left; color:var(--ink); align-items:flex-start }
.tile-title span { text-wrap:pretty; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; overflow-wrap:anywhere }
.tile-title svg { color:var(--blue); margin-top:3px }
.tile-title:hover { background:transparent }
.byline { margin-top:0; display:flex; align-items:center; justify-content:space-between; gap:8px; font-size:12px; color:var(--blue) }
.byline span { white-space:nowrap }
.tile progress { width:100%; margin-top:-4px }
.tile .note,.tile input:not([type]) { width:100%; white-space:nowrap; height:24px; color:var(--muted); font-size:12px }
@media(hover:hover) {
  .tile:not(.chosen) .pick,.tile .more { opacity:0; transform:scale(.9) }
  .tile:hover .more,.tile:focus-within .more,.tile:not(.chosen):hover .pick,.tile:not(.chosen):focus-within .pick,.tiles:has(.chosen) .tile .pick { opacity:1; transform:scale(1) }
}
@media(prefers-reduced-motion:no-preference) {
  .sheet:hover img,.sheet:hover .record { transform:scale(1.02) }
}
@container (width < 740px) {
  .stats-panel { grid-template-columns:1fr }
  table,thead,tbody { display:block }
  thead tr { background:var(--rail); display:flex; align-items:center; border-radius:8px }
  thead th { padding:6px; border:0 }
  thead th:nth-child(n+3) { display:none }
  .compact-sort { display:flex; gap:3px }
  .toolshelf label { max-width:none }
  .compact-sort button { padding:5px; font-size:16px }
  .compact-sort select { height:30px; padding:2px; max-width:120px }
  tbody tr:has(td) {
    display:grid; grid-template-columns:20px minmax(0,1fr) minmax(0,1fr);
    align-items:start; gap:5px 8px; padding:13px 5px; border-bottom:1px solid var(--line)
  }
  tbody td { border:0; padding:0; color:var(--muted); font-size:12px }
  tbody td:first-child { padding:3px 0 0; text-align:center }
  tbody td:nth-child(2),.saved tbody td:nth-child(2) { grid-column:2/4; min-width:0; max-width:none }
  tbody td:nth-child(3) { grid-column:2 }
  tbody td.last-opened { grid-column:3 }
  .saved tbody td:nth-child(4) { grid-column:3 }
  .saved td.date:nth-of-type(5) { grid-column:2 }
  .saved td.date:nth-of-type(6) { grid-column:3 }
  .saved td:nth-child(7) { grid-column:2/4 }
  td.date { min-width:0; max-width:none; width:auto; white-space:normal }
  .date:before { content:attr(data-label); display:block; color:var(--text) }
  td input:not([type]),td button.note { width:100% }
  .period { width:100%; display:block }
  tbody tr:has(.period) { display:block }
  .title { gap:6px }
  .title span { min-width:0 }
  .title svg { margin-top:3px }
  .summary { font-size:12px }
  .batch { gap:8px }
}
@container (width < 520px) {
  .views span,.stats-toggle span { display:none }
  .tiles { grid-template-columns:repeat(2,minmax(0,1fr)); gap:18px 12px }
  .tile-title { font-size:13px }
  .record { font-size:9px; padding:10px }
  .summary span:nth-last-child(2) { display:none }
  .toolshelf .btn-primary { padding-inline:8px }
  .toolshelf .views { margin-left:auto }
  .toolshelf button[title="刷新列表"] { margin-left:auto }
  .toolshelf .views button { padding-inline:7px }
}
@container (width < 400px) {
  .summary { gap:6px }
  .summary span+span { padding-left:6px }
  .pager span:first-child,.pager button:first-of-type,.pager button:last-child { display:none }
  .pager { justify-content:center }
  .grid .summary span:nth-last-child(3) { display:none }
  .toolshelf .btn-primary { font-size:0; gap:0; padding:10px }
}
.date { white-space:normal; min-width:96px; font-size:12px; color:var(--muted) }
.note:not([title]),.note[title=""] { color:var(--muted) }
th:first-child,td:first-child { padding-left:12px }
thead th:first-child { border-top-left-radius:9px }
thead th:last-child { border-top-right-radius:9px }
tbody tr:hover { background:linear-gradient(90deg,var(--violet-2),transparent 70%); box-shadow:inset 3px 0 0 var(--violet-9) }
tbody tr.chosen { background:var(--wash) }
.summary { color:var(--muted) }
.summary span { display:flex; gap:4px }
.summary span:first-of-type { color:var(--violet-11); font-weight:650 }
@media(max-width:1400px) { .date { width:96px; max-width:106px } }
@media(min-width:1401px) { .date { white-space:nowrap } }
.empty { display:grid; justify-items:center; gap:16px; margin:10vh auto; padding:38px 14px; color:var(--muted); text-align:center }
.empty>svg {
  width:64px; height:64px; padding:15px; border-radius:50%;
  background:var(--grad-brand); color:#fff; box-shadow:var(--glow)
}
.summary span+span { padding-left:16px; border-left:1px solid var(--line) }
@media(max-width:700px) {
  .toolshelf label { order:-1; flex-basis:100%; max-width:none }
  .toolshelf { gap:4px }
  .summary { gap:6px }
  .summary span+span { padding-left:6px }
  .pager { gap:2px }
  .pager button { padding:3px }
  .pager select { padding:0 4px }
}
</style>
