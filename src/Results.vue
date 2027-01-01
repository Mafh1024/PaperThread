<script setup>
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { sourceName } from './labels'
import NumberFlow from '@number-flow/vue'
import { Search, LockOpen } from '@lucide/vue'
const YearFilter = defineAsyncComponent(() => import('./YearFilter.vue'))
const props = defineProps({ data: Object })
defineEmits(['search','open'])
const q = ref(props.data.query),
  source = ref(''),
  year = ref(''),
  oa = ref(false),
  sort = ref('综合推荐'),
  page = ref(1)
const sources = [...new Set(props.data.items.flatMap((x) => x.sources))]
const years = [
  ...new Set(props.data.items.map((x) => x.year).filter(Boolean)),
].sort((a, b) => b - a)
const bySource = computed(() => props.data.items.filter(x =>
  (!source.value || x.sources.includes(source.value)) && (!oa.value || x.oa),
))
const items = computed(() => {
  const rows = bySource.value.filter(x => !year.value || year.value === x.year)
  if (sort.value === '被引量')
    rows.sort((a, b) => (b.cited ?? -1) - (a.cited ?? -1))
  if (sort.value === '发表时间') rows.sort((a, b) => b.year - a.year)
  return rows
})
watch(items, () => {
  page.value = 1
  window.scrollTo(0,0)
})
function reset() {
  source.value = year.value = ''
  oa.value = false
}
function turn(n) {
  page.value += n
  window.scrollTo(0, 0)
}
</script>
<template>
  <div class="catalog">
    <form @submit.prevent="$emit('search', q)">
      <Search :size="20" /><input
        v-model="q"
        required
        maxlength="500"
        aria-label="搜索论文"
      /><button class="primary" :disabled="!q.trim()">检索</button>
    </form>
    <div class="columns">
      <div class="filters">
        <strong>筛选文献</strong>
        <button v-if="source || year || oa" class="reset" @click="reset">清空筛选</button>
        <label
          >数据来源<select v-model="source">
            <option value="">全部平台</option>
            <option v-for="x in sources" :key="x" :value="x">{{ sourceName(x) }}</option>
          </select></label
        >
        <label
          >发表年份<select v-model="year">
            <option value="">全部年份</option>
            <option v-for="x in years" :value="x" :key="x">{{ x }}</option>
          </select></label
        >
        <YearFilter v-if="years.length >= 3" v-model="year" :rows="bySource" :years="years"/>
        <label><input type="checkbox" v-model="oa" /> 有开放原文</label>
        <p v-if="data.errors.length">
          以下来源暂不可用<br />{{data.errors.map(error => sourceName(error.match(/^Semantic Scholar|^[^ ]+/)?.[0])).join('、')}}
        </p>
      </div>
      <div>
        <div class="bar">
          <b>{{ data.query }} <span><NumberFlow :value="items.length"/> 篇</span></b
          ><select aria-label="排序" v-model="sort">
            <option value="综合推荐">综合推荐</option>
            <option value="被引量">被引量</option>
            <option value="发表时间">发表时间</option>
          </select>
        </div>
        <p v-if="!items.length">没有匹配的文献，请更换检索词或放宽筛选条件。</p>
        <div
          class="entry pt-stagger"
          v-for="(x,i) in items.slice((page - 1) * 10, page * 10)"
          :key="x.id"
          :style="{ '--i': i }"
        >
          <div>
            <a @click.prevent="$emit('open',x.id)" :href="'?paper=' + encodeURIComponent(x.id)">{{ x.title }}</a>
            <div class="by">{{ x.authors.join('，') || '作者缺失' }}</div>
            <p v-if="x.abstract">{{ x.abstract }}</p>
            <small>
              {{ x.year || '年份未知' }} · {{ x.sources.map(sourceName).join(' / ') }}
              <span v-if="x.oa"><LockOpen :size="13"/>开放原文</span>
            </small>
          </div>
          <div class="count">
            {{ x.cited?.toLocaleString() ?? '—' }}<small>被引</small>
          </div>
        </div>
        <div class="pages" v-if="items.length > 10">
          <button :disabled="page === 1" @click="turn(-1)">上一页</button
          >{{ page }} / {{ Math.ceil(items.length / 10)
          }}<button :disabled="page * 10 >= items.length" @click="turn(1)">
            下一页
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.reset { margin-top:12px; color:var(--blue) }
.catalog {
  max-width: 1180px;
  margin: auto;
  padding: 28px var(--page-pad);
  line-height: 1.65;
}
form,
.bar,
.pages {
  display: flex;
  align-items: center;
  gap: 16px;
  justify-content: space-between;
}
form {
  max-width: 100%;
  box-shadow:var(--shadow4);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 6px 6px 6px 18px;
  margin: 0 auto 28px;
  color:var(--muted);
}
form:focus-within {
  border-color:transparent;
  background:linear-gradient(var(--base),var(--base)) padding-box,var(--grad-brand) border-box;
  box-shadow:0 0 0 4px color-mix(in srgb,var(--violet-9) 14%,transparent),var(--glow);
}
form input {
  flex: 1;
  min-width: 0;
  font-size: 16px; outline:none; color:var(--ink);
}
form button { padding:10px 24px }
.bar b span { color:var(--muted); font-size:13px; margin-left:10px; white-space:nowrap }
.entry small span {
  display:flex; align-items:center; gap:4px; font-weight:550;
  background:var(--teal-3); color:var(--teal-11); border-radius:999px; padding:1px 9px
}
.pages button {
  padding:8px 16px; background:var(--grad-brand); background-size:160% 100%;
  color:#fff; font-weight:600; box-shadow:0 2px 8px color-mix(in srgb,var(--violet-9) 28%,transparent)
}
.pages button:not(:disabled):hover { background-position:100% 0; color:#fff; transform:translateY(-1px); box-shadow:var(--glow) }
.columns,
.entry {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap:clamp(18px,3vw,40px);
}
.filters {
  background:linear-gradient(160deg,var(--violet-2),var(--cyan-2));
  padding:20px; border:1px solid var(--line); position:sticky; top:calc(var(--topbar) + 18px);
  align-self: start;
  border-radius: 14px;
}
.filters strong,.bar b { font:600 16px/1.5 system-ui; color:var(--ink); margin:0 }
.entry a:hover { color:var(--blue); text-decoration:underline; text-underline-offset:4px }
.entry small { color:var(--muted); font-size:13px; flex-wrap:wrap }
label {
  display: block;
  margin-top: 20px;
}
select {
  background:var(--base);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 8px;
  color: var(--ink);
  font: inherit;
}
label select {
  width: 100%;
  margin-top: 6px;
}
input[type='checkbox'] {
  width: 16px;
  height: 16px;
  vertical-align: middle;
  accent-color: var(--blue);
}
.bar {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
  overflow-wrap:anywhere;
  font-size: 16px;
}
.entry {
  grid-template-columns: minmax(0, 1fr) auto;
  padding: 22px 14px;
  border-bottom: 1px solid var(--line);
  border-radius: 10px;
  overflow-wrap: anywhere;
  transition: background-color var(--dur-2) var(--ease-out), box-shadow var(--dur-2) var(--ease-out);
}
.entry:hover {
  background: linear-gradient(90deg, var(--indigo-2), transparent 65%);
  box-shadow: inset 3px 0 0 var(--violet-9);
}
.entry a {
  display: block;
  color: var(--ink);
  font-size:19px; letter-spacing:-.25px;
  font-weight: 650;
  line-height: 1.4;
  transition: transform var(--dur-2) var(--ease-out), color var(--dur-1) var(--ease-out);
}
.entry:hover a { transform: translateX(3px); }
.by {
  margin-top:8px; color:var(--text);
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden;
}
p,
small {
  color: var(--muted);
}
.entry p {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 6px 0;
}
.count {
  background: var(--grad-text);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  font-weight: 700;
  text-align: right;
  font-size: 20px;
  font-variant-numeric: tabular-nums;
}
.count small {
  display: block;
  font-size: 13px;
  color: var(--muted);
  -webkit-text-fill-color: var(--muted);
  font-weight: 400;
}
.pages {
  justify-content: center;
  padding: 24px;
}
button:disabled {
  opacity: 0.4;
}
@media (max-width: 720px) {
  form button { padding:8px 12px; flex:none }
  .columns {
    display: block;
  }
  .filters {
    position:static;
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: center;
    padding: 12px;
    margin-bottom: 16px;
  }
  .bar { font-size:13px; gap:8px }
  .bar b { font-size:14px }
  .bar b span { display:block; margin-left:0 }
  .filters strong {
    display: none;
  }
  label {
    margin: 0;
  }
  label select {
    display: block;
    max-width: 130px;
  }
  .entry {
    gap: 10px;
  }
  .entry a {
    font-size: 16px;
  }
  .count {
    font-size: 16px;
  }
  form {
    margin-bottom: 18px;
  }
}
</style>
