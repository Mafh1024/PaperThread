<script setup>
import { computed, ref, watch } from 'vue'
import { Search } from '@lucide/vue'
const props = defineProps({ data: Object })
defineEmits(['search'])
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
const items = computed(() => {
  const rows = props.data.items.filter(
    (x) =>
      (!source.value || x.sources.includes(source.value)) &&
      (!year.value || year.value === x.year) &&
      (!oa.value || x.oa),
  )
  if (sort.value === '被引量')
    rows.sort((a, b) => (b.cited ?? -1) - (a.cited ?? -1))
  if (sort.value === '发表时间') rows.sort((a, b) => b.year - a.year)
  return rows
})
watch(items, () => (page.value = 1))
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
      /><button>检索</button>
    </form>
    <div class="columns">
      <div class="filters">
        <strong>筛选文献</strong>
        <label
          >数据来源<select v-model="source">
            <option value="">全部平台</option>
            <option v-for="x in sources" :key="x">{{ x }}</option>
          </select></label
        >
        <label
          >发表年份<select v-model="year">
            <option value="">全部年份</option>
            <option v-for="x in years" :value="x" :key="x">{{ x }}</option>
          </select></label
        >
        <label><input type="checkbox" v-model="oa" /> 有开放 PDF</label>
        <p v-if="data.errors.length">
          暂未返回结果<br />{{ data.errors.join('、') }}
        </p>
      </div>
      <div>
        <div class="bar">
          <b>{{ data.query }}　{{ items.length }} 篇</b
          ><select aria-label="排序" v-model="sort">
            <option>综合推荐</option>
            <option>被引量</option>
            <option>发表时间</option>
          </select>
        </div>
        <p v-if="!items.length">没有匹配的文献，请更换检索词或放宽筛选条件。</p>
        <div
          class="entry"
          v-for="x in items.slice((page - 1) * 10, page * 10)"
          :key="x.id"
        >
          <div>
            <a :href="'?paper=' + encodeURIComponent(x.id)">{{ x.title }}</a>
            <div class="by">{{ x.authors.join('，') || '作者缺失' }}</div>
            <p v-if="x.abstract">{{ x.abstract }}</p>
            <small
              >{{ x.year || '年份未知' }}　{{ x.sources.join(' / ') }}　{{
                x.oa ? '开放 PDF' : ''
              }}</small
            >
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
.catalog {
  max-width: 1180px;
  margin: auto;
  padding: 32px 5%;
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
  max-width: 720px;
  border: 1px solid #a3c9c3;
  border-radius: 12px;
  padding: 6px 6px 6px 18px;
  margin: 0 auto 40px;
  color: #08776f;
}
form:focus-within {
  outline: 2px solid #08776f;
}
form input {
  flex: 1;
  min-width: 0;
  font-size: 17px;
}
form button {
  padding: 10px 24px;
  background: #08776f;
  color: white;
}
.columns,
.entry {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap: 40px;
}
.filters {
  background: #f5f8fa;
  padding: 22px;
  align-self: start;
  border-radius: 12px;
}
label {
  display: block;
  margin-top: 20px;
}
select {
  background: white;
  border: 1px solid #cedbdc;
  border-radius: 7px;
  padding: 8px;
  color: #16343b;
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
  accent-color: #08776f;
}
.bar {
  padding-bottom: 14px;
  border-bottom: 2px solid #08776f;
  font-size: 16px;
}
.entry {
  grid-template-columns: minmax(0, 1fr) auto;
  padding: 24px 0;
  border-bottom: 1px solid #dae3e5;
  overflow-wrap: anywhere;
}
.entry a {
  display: block;
  color: #255789;
  font-size: 19px;
  font-weight: 650;
  line-height: 1.4;
}
.by {
  margin-top: 8px;
}
p,
small {
  color: #546774;
}
.entry p {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin: 6px 0;
}
.count {
  color: #08776f;
  text-align: right;
  font-size: 20px;
  font-variant-numeric: tabular-nums;
}
.count small {
  display: block;
  font-size: 13px;
}
.pages {
  justify-content: center;
  padding: 24px;
}
button:disabled {
  opacity: 0.4;
}
@media (max-width: 720px) {
  .columns {
    display: block;
  }
  .filters {
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: center;
    padding: 12px;
    margin-bottom: 16px;
  }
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
