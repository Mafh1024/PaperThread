<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { FolderOpen, Pin, X, Search, Trash2 } from '@lucide/vue'

const props = defineProps({ mode: { type: String, required: true } })
const emit = defineEmits(['open'])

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
        if (activeGroup.value && !groupList.value.includes(activeGroup.value)) activeGroup.value = ''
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
  document.addEventListener('click', closePopups)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', closePopups)
  clearTimeout(toastTimer)

  clearTimeout(groupDelTimer)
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
  selected = ref([]),
  menu = ref(),
  sort = ref(''),
  ascending = ref(false)
const filtered = computed(() => {
  const q = filterQ.value.trim().toLowerCase()
  const list = items.value.filter(
    (x) =>
      (!activeGroup.value || x.group === activeGroup.value) &&
      (x.title.toLowerCase().includes(q) || (isSaved.value && x.note.toLowerCase().includes(q))),
  )
  if (isSaved.value)
    list.sort(
      (a, b) =>
        Number(b.pinned) - Number(a.pinned) ||
        (ascending.value ? 1 : -1) *
          (sort.value === 'title'
            ? a.title.localeCompare(b.title)
            : a[sort.value || 'created_at'] - b[sort.value || 'created_at']),
    )
  return list
})
// 阅读历史保留日期分组，文献列表按原有分组筛选。
const collapsed = ref({})
const sections = computed(() => {
  if (isSaved.value) return [{ label: '', rows: filtered.value }]
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const buckets = { 今天: [], 昨天: [], 近7天: [], 更早: [] }
  for (const item of filtered.value) {
    const days = Math.ceil((today.getTime() - item.read_at * 1000) / 86400000)
    const label = days <= 0 ? '今天' : days === 1 ? '昨天' : days < 7 ? '近7天' : '更早'
    buckets[label].push(item)
  }
  return Object.entries(buckets)
    .filter(([, rows]) => rows.length)
    .map(([label, rows]) => ({ label, rows }))
})
function order(key) {
  ascending.value = sort.value === key ? !ascending.value : key === 'title'
  sort.value = key
}
watch([filterQ, activeGroup], () => {
  selected.value = []
})
function closePopups() {
  menu.value = null
}
function context(event, item) {
  if (!selected.value.includes(item.id)) selected.value = [item.id]
  menu.value = {
    item,
    left: Math.min(event.clientX, innerWidth - 200),
    top: Math.min(event.clientY, innerHeight - 220),
  }
}
async function batch(group) {
  const ids = selected.value.slice()
  const remove = group === undefined
  if (
    !ids.length ||
    (remove &&
      !confirm(
        isSaved.value
          ? `从我的文献移除 ${ids.length} 篇论文？阅读历史和批注会保留。`
          : `清除 ${ids.length} 条阅读历史？`,
      ))
  )
    return
  closePopups()
  try {
    for (const id of ids) {
      if (remove) {
        const res = isSaved.value
          ? await fetch('/api/collection/' + id + '?saved=false', { method: 'PUT' })
          : await fetch('/api/reading/' + id, { method: 'DELETE' })
        if (!res.ok) throw Error('删除失败')
      } else
        await patchItem(
          items.value.find((x) => x.id === id),
          { group },
        )
    }
    showToast(remove ? '已删除选中记录' : '已更新分组')
  } catch (e) {
    showToast(e.message, true)
  } finally {
    selected.value = []
    await load()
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
  try {
    await patchItem(item, { [field]: editDraft.value.trim() })
    showToast('已保存')
  } catch (e) {
    showToast(e.message, true)
  }
}
const groupDialog = ref(null),
  newGroupName = ref(''),
  groupBusy = ref(false),
  groupErr = ref(''),
  renamingGroup = ref(''),
  renameDraft = ref(''),
  confirmDelGroup = ref('')
let groupDelTimer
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
  <div class="shelf" @keydown.esc="closePopups">
    <div class="toolshelf">
      <select
        v-if="isSaved"
        aria-label="文献分组"
        :value="activeGroup"
        @change="
          (e) => {
            if (e.target.selectedIndex === groupList.length + 1) {
              e.target.value = activeGroup
              openGroupManager()
            } else activeGroup = e.target.value
          }
        "
      >
        <option value="">所有分组</option>
        <option v-for="g in groupList" :key="g">{{ g }}</option>
        <option>管理分组…</option>
      </select>
      <label
        ><Search :size="16" /><input
          v-model="filterQ"
          type="search"
          :placeholder="isSaved ? '搜索标题或备注' : '搜索标题'"
      /></label>
      <span>{{ filtered.length }} 篇</span>
      <button v-if="selected.length" @click="batch()">
        <Trash2 :size="15" />删除所选（{{ selected.length }}）
      </button>
      <button v-if="!isSaved" :disabled="clearing || !items.length" @click="clearAllHistory">
        {{ confirmClearAll ? '确认清除全部记录？' : '一键清除阅读历史' }}
      </button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label="全选"
                :checked="!!filtered.length && selected.length === filtered.length"
                :indeterminate="selected.length > 0 && selected.length < filtered.length"
                @change="selected = $event.target.checked ? filtered.map((x) => x.id) : []"
              />
            </th>
            <th>
              <button v-if="isSaved" @click="order('title')">
                原文标题 {{ sort === 'title' ? (ascending ? '↑' : '↓') : '' }}</button
              ><template v-else>原文标题</template>
            </th>
            <template v-if="isSaved">
              <th
                v-for="(label, key) in {
                  progress: '阅读进度',
                  read_at: '最近阅读时间',
                  created_at: '加入时间',
                }"
                :key="key"
              >
                <button @click="order(key)">
                  {{ label }} {{ sort === key ? (ascending ? '↑' : '↓') : '' }}
                </button>
              </th>
              <th>备注</th>
            </template>
            <th v-else>最近打开时间</th>
          </tr>
        </thead>
        <tbody v-for="block in sections" :key="block.label">
          <tr v-if="block.label">
            <th colspan="3" class="period">
              <button @click="collapsed[block.label] = !collapsed[block.label]">
                {{ collapsed[block.label] ? '▸' : '▾' }} {{ block.label }} · {{ block.rows.length }}
              </button>
            </th>
          </tr>
          <tr
            v-for="item in block.rows"
            v-show="!collapsed[block.label]"
            :key="item.id"
            :class="{ chosen: selected.includes(item.id) }"
            @contextmenu.prevent="context($event, item)"
          >
            <td>
              <input type="checkbox" :aria-label="'选择 ' + item.title" v-model="selected" :value="item.id" />
            </td>
            <td>
              <button class="title" @click="emit('open', item.id)">
                <Pin v-if="isSaved && item.pinned" :size="14" />{{ item.title }}
              </button>
            </td>
            <template v-if="isSaved">
              <td>
                <span :class="{ read: item.progress }">{{
                  item.progress ? item.progress + '%' : '未读'
                }}</span>
              </td>
              <td>{{ item.status === '未读' ? '—' : fmtFull(item.read_at) }}</td>
              <td>{{ fmtFull(item.created_at) }}</td>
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
                <button v-else class="note" @click="startEdit(item, 'note')" :title="item.note">
                  {{ item.note || '添加备注' }}
                </button>
              </td>
            </template>
            <td v-else>{{ fmtFull(item.read_at) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="!loading && !filtered.length">
      {{
        filterQ || activeGroup
          ? '没有符合条件的文献'
          : isSaved
            ? '上传 PDF 或在论文详情页加入我的文献'
            : '暂无阅读历史'
      }}
    </p>
    <div v-if="menu" class="menu" :style="{ left: menu.left + 'px', top: menu.top + 'px' }">
      <button @click="emit('open', menu.item.id)">打开论文</button>
      <template v-if="isSaved">
        <button v-if="selected.length === 1" @click="togglePin(menu.item)">
          {{ menu.item.pinned ? '取消置顶' : '置顶' }}
        </button>
        <button v-for="g in groupList" :key="g" @click="batch(g)">移动到 {{ g }}</button>
        <button @click="batch('')">移出分组</button>
        <button @click="openGroupManager">管理分组</button>
      </template>
      <button class="danger" @click="batch()">删除所选（{{ selected.length }}）</button>
    </div>
    <dialog ref="groupDialog" class="tag-dialog group-dialog">
      <div class="dlg-head">
        <h3>管理分组</h3>
        <button class="icon-btn" aria-label="关闭管理分组" @click="groupDialog.close()">
          <X :size="20" />
        </button>
      </div>
      <p class="dlg-paper group-desc">
        分组用于整理「我的文献」。删除分组不会删除文献，组内文献仍保留在「所有」中。
      </p>

      <div class="group-add-row">
        <input
          v-model="newGroupName"
          class="group-input"
          placeholder="输入新分组名称，如：大模型推理"
          maxlength="30"
          @keydown.enter.prevent="addGroup"
        />
        <button class="btn-primary" :disabled="groupBusy || !newGroupName.trim()" @click="addGroup">
          新增分组
        </button>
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
              <button class="btn-primary btn-sm" :disabled="groupBusy" @click="saveRenameGroup(g)">
                保存
              </button>
              <button class="btn-ghost btn-sm" @click="renamingGroup = ''">取消</button>
            </div>
          </template>
          <template v-else>
            <div class="group-row-info">
              <FolderOpen :size="16" class="grp-ico" />
              <span class="grp-name">{{ g }}</span>
              <span class="grp-count">{{ items.filter((it) => (it.group || '') === g).length }} 篇</span>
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
.shelf {
  padding: 22px 26px;
  color: #526775;
  font-size: 13px;
}
.toolshelf,
.toolshelf label,
.dlg-head,
.group-add-row,
.group-row,
.group-row-info,
.group-row-btns,
.dlg-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.toolshelf {
  margin-bottom: 20px;
}
.toolshelf label,
select,
.group-input {
  border: 1px solid #dce5e8;
  border-radius: 7px;
  padding: 0 12px;
  height: 38px;
  background: white;
  color: inherit;
  font: inherit;
}
.toolshelf label input {
  width: 170px;
}
.toolshelf span {
  margin-right: auto;
}
.table-wrap {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
th,
td {
  border-bottom: 1px solid var(--line);
  padding: 16px 12px;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
th {
  background: #f4f7f9;
  font-weight: 600;
  padding-block: 12px;
}
.period {
  background: white;
  color: #08776f;
}
td:nth-child(2) {
  width: 100%;
  min-width: 200px;
  white-space: normal;
}
.title {
  text-align: left;
  line-height: 1.6;
  font-size: 14px;
  color: #173643;
  overflow-wrap: anywhere;
}
.title:hover,
.read,
.link-btn {
  color: var(--blue);
}
.note {
  display: block;
  width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: left;
}
td input:not([type]) {
  width: 110px;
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
  background: #f0f9f7;
}
.menu,
dialog,
.toast {
  border: 1px solid var(--line);
  border-radius: 10px;
  background: white;
  box-shadow: 0 10px 40px #10344322;
  color: inherit;
}
.menu {
  position: fixed;
  width: 190px;
  padding: 6px;
  max-height: 210px;
  overflow: auto;
  z-index: 10;
}
.menu button {
  padding: 9px 12px;
  width: 100%;
  text-align: left;
  overflow-wrap: anywhere;
}
dialog {
  width: min(500px, 95vw);
  padding: 24px;
}
dialog::backdrop {
  background: #16343b44;
}
.dlg-head,
.group-row {
  justify-content: space-between;
}
.group-row {
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}
.group-input {
  flex: 1;
  min-width: 100px;
}
.dlg-foot {
  justify-content: flex-end;
  margin-top: 18px;
}
.btn-primary,
.btn-dark,
.toast {
  padding: 9px 16px;
  background: #08776f;
  color: white;
}
.group-list {
  margin-top: 16px;
}
.danger,
.group-err {
  color: #b42318;
}
.toast {
  position: fixed;
  bottom: 28px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 12;
}
</style>
