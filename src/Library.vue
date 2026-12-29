<script setup>
import { computed, ref, shallowRef, watch } from 'vue'
import {
  Search,
  Star,
  FileText,
  Network,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  X,
  ArrowDownWideNarrow,
} from '@lucide/vue'
import { indexPapers } from './graph'

const props = defineProps({ shelf: String })
const emit = defineEmits(['graph', 'read'])
const data = shallowRef(),
  ids = shallowRef([]),
  selected = ref(''),
  filter = ref(''),
  page = ref(0)
const sort = ref('默认排序'),
  failed = ref(false),
  showDetail = ref(false)
const starred = ref(JSON.parse(localStorage.ptStars || '[]'))
const list = ref()
fetch('./papers.json')
  .then((r) => r.json())
  .then((sample) => {
    data.value = sample
    ids.value = indexPapers(sample)
  })
  .catch(() => {
    failed.value = true
  })

const rows = computed(() => {
  const q = filter.value.trim().toLowerCase()
  const papers = data.value?.papers
  const result = ids.value.filter(
    (id) =>
      (props.shelf !== '星标文献' || starred.value.includes(id)) &&
      (!q || papers[id].search.includes(q)),
  )
  if (sort.value === '年份最新')
    result.sort((a, b) => papers[b].year - papers[a].year)
  if (sort.value === '样本被引')
    result.sort((a, b) => papers[b].incoming.length - papers[a].incoming.length)
  return result
})
const visible = computed(() =>
  rows.value.slice(page.value * 50, page.value * 50 + 50),
)
watch(
  () => props.shelf,
  () => {
    filter.value = ''
    page.value = 0
    showDetail.value = false
  },
)
watch([filter, sort], () => {
  page.value = 0
})
watch(rows, (items) => {
  if (page.value && page.value * 50 >= items.length) page.value--
})
watch(visible, (items) => {
  if (!items.includes(selected.value)) {
    selected.value = items[0]
    list.value?.scrollTo(0, 0)
  }
})
const paper = computed(() => data.value?.papers[selected.value])
const names = (keys) => keys.map((k) => data.value.names[k])
function star(id) {
  starred.value = starred.value.includes(id)
    ? starred.value.filter((i) => i !== id)
    : [...starred.value, id]
  localStorage.ptStars = JSON.stringify(starred.value)
}
function graph(id) {
  emit('graph', { ...data.value, center: id, sample: true })
}
</script>

<template>
  <div class="library">
    <div class="collection">
      <div class="filter">
        <label
          ><Search :size="17" /><input
            v-model="filter"
            aria-label="筛选样本"
            placeholder="搜索标题、作者、关键词或 OpenAlex ID"
          />
          <button v-if="filter" aria-label="清空" @click="filter = ''">
            <X :size="15" />
          </button>
        </label>
        <label class="order"
          ><ArrowDownWideNarrow :size="16" /><select
            v-model="sort"
            aria-label="文献排序"
          >
            <option>默认排序</option>
            <option>年份最新</option>
            <option>样本被引</option>
          </select></label
        >
      </div>
      <div class="columns head">
        <span>文献标题与作者</span><span>年份</span><span>样本被引</span>
      </div>
      <div ref="list" class="records">
        <div
          v-for="id in visible"
          :key="id"
          class="record"
          :class="{ active: id === selected }"
        >
          <button
            class="columns"
            @click="selected = id; showDetail = true"
            @dblclick="emit('read', id)"
          >
            <span class="identity"
              ><FileText :size="19" /><span>
                <b>{{ data.papers[id].title }}</b>
                <small>{{
                  names(data.papers[id].author).join(', ') || '作者未提供'
                }}</small>
              </span></span
            >
            <span>{{ data.papers[id].year || '—' }}</span>
            <span>{{ data.papers[id].incoming.length.toLocaleString() }}</span>
          </button>
          <button
            class="star"
            :aria-label="starred.includes(id) ? '取消星标' : '添加星标'"
            @click="star(id)"
          >
            <Star :size="16" :class="{ marked: starred.includes(id) }" />
          </button>
        </div>
        <p v-if="!visible.length">
          {{
            failed
              ? '样本加载失败，请重新打开应用'
              : !data
                ? '正在载入文献…'
                : filter
                  ? '未找到匹配的样本，请尝试其他关键词或使用联网检索。'
                  : '点击文献右侧的星标，即可收藏到这里。'
          }}
        </p>
      </div>
      <div class="pager">
        <span>共 {{ rows.length.toLocaleString() }} 篇</span>
        <button :disabled="!page" aria-label="上一页" @click="page--">
          <ChevronLeft :size="16" />
        </button>
        {{ page + 1 }} / {{ Math.ceil(rows.length / 50) || 1 }}
        <button
          :disabled="(page + 1) * 50 >= rows.length"
          aria-label="下一页"
          @click="page++"
        >
          <ChevronRight :size="16" />
        </button>
      </div>
    </div>
    <div
      v-if="paper"
      class="inspector"
      :class="{ shown: showDetail }"
      :key="selected"
    >
      <div class="label">
        文献详情
        <button class="close" aria-label="关闭详情" @click="showDetail = false">
          <X :size="18" />
        </button>
        <a
          :href="'https://openalex.org/' + selected"
          target="_blank"
          rel="noopener"
          >OpenAlex <ArrowUpRight :size="14"
        /></a>
      </div>
      <h2>{{ paper.title }}</h2>
      <div class="authors">
        {{ names(paper.author).join(', ') || '作者未提供' }}
      </div>
      <dl>
        <dt>发表年份</dt>
        <dd>{{ paper.year || '未知' }}</dd>
        <dt>文献 ID</dt>
        <dd>{{ selected }}</dd>
      </dl>
      <button class="read" @click="emit('read', selected)">
        联网查看论文 <ArrowUpRight :size="16" />
      </button>
      <h4>关键词</h4>
      <div class="tags">
        <button
          v-for="k in names(paper.keyword)"
          :key="k"
          @click="filter = k; showDetail = false"
        >
          {{ k }}
        </button>
        <span v-if="!paper.keyword.length">暂无关键词</span>
      </div>
      <h4>引用关系 <small>仅统计样本内关系</small></h4>
      <button class="network" @click="graph(selected)">
        <svg viewBox="0 0 280 98" aria-hidden="true">
          <g v-for="(group, i) in [paper.refs, paper.incoming]" :key="i">
            <g v-for="(id, n) in group.slice(0, 7)" :key="id">
              <path
                :d="
                  'M140 49 Q' +
                  (i ? 187 : 93) +
                  ' 49 ' +
                  (i ? 212 + (n % 3) * 21 : 68 - (n % 3) * 21) +
                  ' ' +
                  (11 + (76 * (n + 0.5)) / Math.min(group.length, 7))
                "
                fill="none"
                :stroke="i ? '#91b2e2' : '#65c0b4'"
              />
              <circle
                :cx="i ? 212 + (n % 3) * 21 : 68 - (n % 3) * 21"
                :cy="11 + (76 * (n + 0.5)) / Math.min(group.length, 7)"
                :r="(n % 3) + 3"
                :fill="i ? '#658dcc' : '#20a695'"
              />
            </g>
          </g>
          <circle cx="140" cy="49" r="15" fill="#bee7df" />
          <circle cx="140" cy="49" r="9" fill="#087e74" />
        </svg>
        <span>引用 {{ paper.refs.length }} 篇</span
        ><span>被引 {{ paper.incoming.length.toLocaleString() }} 次</span>
        <strong><Network :size="16" />打开知识图谱</strong>
      </button>
    </div>
  </div>
</template>
<style scoped>
.library {
  display: flex;
  height: calc(100dvh - 68px);
  position: relative;
}
.collection {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.filter,
.filter label,
.pager,
.label,
h4,
.identity,
.tags,
.record {
  display: flex;
  align-items: center;
}
.filter {
  padding: 18px 24px;
  gap: 16px;
}
.filter label {
  gap: 9px;
  color: #607582;
}
.filter label:first-child {
  flex: 1;
  min-width: 0;
  background: #f4f7f9;
  padding: 0 12px;
  border-radius: 7px;
}
.filter label:focus-within {
  outline: 2px solid #138e83;
}
input {
  min-width: 0;
  font-size: 14px;
}
select {
  border: 0;
  color: inherit;
  background: transparent;
  font: inherit;
  cursor: pointer;
}
.columns {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 48px 69px;
  gap: 12px;
  width: 100%;
  padding: 0 48px 0 24px;
  text-align: left;
  color: #526673;
  font-size: 13px;
}
.columns > span:last-child {
  text-align: right;
}
.head {
  font-size: 12px;
  color: #617581;
  padding-block: 10px;
  background: #fafbfc;
  border-block: 1px solid var(--line);
}
.records {
  overflow: auto;
  flex: 1;
  scrollbar-width: thin;
}
.records p {
  padding: 28px;
  color: var(--muted);
}
.record {
  position: relative;
  border-bottom: 1px solid #edf0f3;
}
.record:hover {
  background: #f6f9fa;
}
.record.active {
  background: #e5f5f1;
  box-shadow: inset 3px 0 #0a9481;
}
.record button.columns {
  padding-block: 17px;
  background: none;
  border-radius: 0;
}
.identity {
  min-width: 0;
  gap: 13px;
}
.identity svg {
  flex: none;
  color: #8097aa;
}
.identity span {
  min-width: 0;
}
.identity b,
.identity small {
  display: block;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.identity b {
  color: #203340;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
}
.active b,
.active svg {
  color: #057568;
}
.identity small {
  margin-top: 5px;
  color: #697d89;
  font-size: 12px;
}
.star {
  position: absolute;
  right: 12px;
  padding: 5px;
  color: #aab7bf;
}
.star .marked,
.star:hover svg {
  color: #de9822;
  fill: #f6bb49;
}
.pager {
  border-top: 1px solid var(--line);
  padding: 10px 22px;
  gap: 12px;
  color: #5f7480;
  font-size: 12px;
}
.pager span,
.label a {
  margin-right: auto;
}
.pager button {
  padding: 5px;
}
.pager button:disabled {
  opacity: 0.3;
}
.inspector {
  width: clamp(300px, 25vw, 380px);
  overflow: auto;
  border-left: 1px solid var(--line);
  padding: 24px;
  background: white;
  scrollbar-width: thin;
  overflow-wrap: anywhere;
}
.label,
h4 {
  font-weight: 650;
  justify-content: space-between;
}
.label a,
h4 small {
  font-weight: 400;
  font-size: 12px;
  margin: 0;
  gap: 3px;
  color: #637984;
  text-decoration: none;
}
h2 {
  font:
    600 21px/1.4 Georgia,
    serif;
  margin: 22px 0 10px;
}
.authors,
dl {
  font-size: 13px;
  line-height: 1.7;
  color: #526976;
}
dl {
  display: grid;
  grid-template-columns: 78px 1fr;
  row-gap: 6px;
  margin: 18px 0;
}
dt {
  color: #748692;
}
dd {
  margin: 0;
}
.read {
  justify-content: center;
  background: #087e74;
  color: white;
  width: 100%;
  padding: 10px;
  font-weight: 550;
}
.read:hover {
  background: #05685e;
}
h4 {
  border-top: 1px solid var(--line);
  padding-top: 20px;
  margin: 22px 0 14px;
}
.tags {
  gap: 6px;
  flex-wrap: wrap;
}
.tags button {
  font-size: 12px;
  padding: 5px 8px;
  color: #436572;
  background: #eff4f6;
  overflow-wrap: anywhere;
  max-width: 100%;
  text-align: left;
}
.tags button:hover {
  color: #087e74;
  background: #e5f5f1;
}
.network {
  display: grid;
  grid-template-columns: 1fr 1fr;
  width: 100%;
  background: #f5f9fa;
  color: #49626d;
  font-size: 12px;
  padding: 4px 12px 0;
}
.network svg,
.network strong {
  grid-column: 1/-1;
}
.network strong {
  display: flex;
  align-items: center;
  gap: 8px;
  justify-content: center;
  font-size: 13px;
  color: #087e74;
  border-top: 1px solid #dfe9ea;
  padding: 12px 0;
}
.close {
  display: none;
}
@media (max-width: 1050px) {
  .inspector {
    display: none;
  }
  .inspector.shown {
    display: block;
    position: absolute;
    inset: 0 0 0 auto;
    width: min(380px, 100%);
    box-shadow: -8px 0 28px #1f3e5014;
  }
  .close {
    display: flex;
    order: -1;
  }
}
@media (max-width: 680px) {
  .columns {
    grid-template-columns: 1fr;
    padding-left: 12px;
  }
  .columns > span:not(:first-child),
  .filter .order,
  .identity svg {
    display: none;
  }
  .filter {
    padding: 12px;
  }
}
</style>
