<script setup>
import { dark, toggleTheme } from './preferences'
import {
  watch,
  watchEffect,
  ref,
  shallowRef,
  computed,
  onMounted,
  onUnmounted,
} from 'vue'
import { Strata } from 'kgstrata'
import {
  ArrowLeft,
  Layers,
  Search,
  Orbit,
  Sun,
  Moon,
  RotateCcw,
  Maximize,
  Minimize,
  ExternalLink,
  ArrowUpRight,
  BookOpen,
  Tags,
  Users,
} from '@lucide/vue'
import { buildGraph, indexPapers, layers, intents } from './graph'

const props = defineProps({ dataset: Object })
defineEmits(['back','read'])
const panel = ref(),
  host = ref(),
  data = shallowRef(),
  graph = shallowRef(),
  query = ref(''),
  error = ref('')
const center = ref(props.dataset?.center || 'W2963341956'),
  selected = ref(''),
  rotating = ref(false),
  panelHover = ref(''),
  canvasHover = ref('')
let viewer,
  ids = [],
  restorePixelRatio,
  invalidateOverlay
const current = computed(() => selected.value || center.value)
const paper = computed(() => data.value?.papers[current.value])
const results = computed(() => {
  const q = query.value.trim().toLowerCase()
  return q && data.value
    ? ids.filter((id) => data.value.papers[id].search.includes(q)).slice(0, 10)
    : []
})
const related = computed(() =>
  graph.value.nodes.filter(
    (n) =>
      n.layer === 'paper' &&
      (paper.value
        ? n.id !== current.value
        : data.value.papers[n.id][current.value.split(':')[0]].includes(
            current.value,
          )),
  ),
)
const theme = computed(() => dark.value
  ? { scheme:'dark', background:'#000000', accent:'#8daaff' }
  : { scheme:'light', background:'#f3f6ff', accent:'#425dde' })
const mode = ref(''), stage = ref(), full = ref(false)
watchEffect(() => {
  const colors = theme.value
  viewer?.setTheme(colors)
})
function reset(duration = 0.45) {
  if (!host.value || !viewer) return
  viewer.shot(mode.value ? 'top' : 'overview', {
    duration: matchMedia('(prefers-reduced-motion: reduce)').matches
      ? 0
      : duration,
  })
}
function show(id) {
  mode.value = id
  viewer.select(null)
  viewer.setLabels({ mode:id?'always':'auto', maxWidth:188, max:id?56:30 })
  // Reveal the destination before hiding the previous last visible layer.
  for (const l of layers)
    if (!id || id === l.id) viewer.setLayerVisible(l.id, true)
  for (const l of layers)
    if (id && id !== l.id) viewer.setLayerVisible(l.id, false)
  reset()
}
function syncFull() {
  full.value = document.fullscreenElement === stage.value
  requestAnimationFrame(() => reset(0))
}
function toggleFull() {
  return full.value
    ? document.exitFullscreen()
    : stage.value.requestFullscreen()
}
function toggleRotation() {
  rotating.value = !rotating.value
  viewer.setIdleRotate(rotating.value)
}
const path = ref([])
function open(id, remember = true) {
  if (!id) return
  if (center.value !== id) {
    if (remember) path.value.push(center.value)
  }
  query.value = ''
  panel.value?.scrollTo(0, 0)
  center.value = id
  selected.value = ''
  panelHover.value = ''
  graph.value = buildGraph(data.value, id, null)
  const issues = viewer.setData(graph.value)
  if (issues.length) console.warn(issues)
  reset(0)
}
function pick(id) {
  const layer = id.includes(':') ? id.split(':')[0] : 'paper'
  if (mode.value && mode.value !== layer) show(layer)
  if (graph.value.nodes.some((n) => n.id === id)) viewer.select(id)
  else {
    graph.value = buildGraph(data.value, center.value, id)
    viewer.setData(graph.value)
    reset(0)
    viewer.select(id)
  }
}
onMounted(async () => {
  try {
    const sample =
      props.dataset || (await (await fetch('./papers.json')).json())
    if (!host.value) return
    ids = indexPapers(sample)
    data.value = sample
    if (navigator.userAgent.includes('Windows') && window.devicePixelRatio > 1) {
      const descriptor = Object.getOwnPropertyDescriptor(window, 'devicePixelRatio')
      Object.defineProperty(window, 'devicePixelRatio', { get: () => 1, configurable: true })
      restorePixelRatio = () =>
        descriptor
          ? Object.defineProperty(window, 'devicePixelRatio', descriptor)
          : delete window.devicePixelRatio
    }
    viewer = new Strata(host.value, {
      theme: theme.value,
      locale:'zh-CN',
      heroMix: { paper: 1, author: 0.55, keyword: 0.55 },
      anchor: 'paper',
      secondaryScale: 0.85,
      idleRotate: false,
      labels: { mode:'auto', maxWidth:188, max:30 },
    })
    // kgstrata 每帧重建样式，按原始引用边的用途覆盖线色，并支持右栏悬停聚光联动。
    viewer.use({
      name: 'citation-intent',
      install(ctx) {
        invalidateOverlay = () => ctx.invalidate?.()
        ctx.overlay({
          needsFrame: () => false,
          spotlight() {
            if (!ctx.model || !panelHover.value) return null
            const hi = ctx.model.index.get(panelHover.value)
            if (hi === undefined) return null
            const rank = new Uint8Array(ctx.model.base.nodes.length)
            const ci = ctx.model.index.get(current.value)
            if (ci !== undefined) rank[ci] = 1
            rank[hi] = 2
            return { rank }
          },
          paint(looks) {
            if (!ctx.model) return
            ctx.model.edgeTag.forEach((tag, i) => {
              if (!intents[tag]) return
              const edge = looks.edges[i]
              edge.colorA = edge.colorB = intents[tag]
              edge.width = Math.max(edge.width, 2)
              edge.alpha = Math.max(edge.alpha, 0.8)
            })
            if (panelHover.value) {
              const ci = ctx.model.index.get(current.value)
              const hi = ctx.model.index.get(panelHover.value)
              if (ci !== undefined && hi !== undefined) {
                const edgeIdx = ctx.model.edgeAt.get(`${ci},${hi}`)
                if (edgeIdx !== undefined && looks.edges[edgeIdx]) {
                  looks.edges[edgeIdx].width = Math.max(looks.edges[edgeIdx].width, 3.2)
                  looks.edges[edgeIdx].alpha = 1
                }
              }
            }
          },
        })
      },
    })
    viewer.on('select', ({ node }) => {
      selected.value = node?.id || ''
      panelHover.value = ''
      panel.value?.scrollTo(0, 0)
    })
    viewer.on('hover', (info) => {
      canvasHover.value = info?.node?.id || ''
    })
    watch(panelHover, () => invalidateOverlay?.())
    viewer.setSpread(1.22)
    viewer.setInset({ top: 80, bottom: 18, left: 0, right: 0 })
    document.addEventListener('fullscreenchange', syncFull)
    open(center.value)
  } catch (e) {
    console.error(e)
    error.value = true
  }
})
onUnmounted(() => {
  document.removeEventListener('fullscreenchange', syncFull)
  viewer?.dispose()
  restorePixelRatio?.()
})
</script>

<template>
  <div class="graph">
  <header>
    <button class="back icon" title="返回" @click="$emit('back')">
      <ArrowLeft :size="19"/>
    </button>
    <strong>知识图谱</strong>
    <div class="search">
      <Search :size="17" /><input
        v-model="query"
        aria-label="图谱内搜索"
        placeholder="搜索论文、关键词或作者"
        @keydown.esc="query = ''"
        @keydown.enter="open(results[0])"
      />
      <div v-if="query.trim()" class="results">
        <button v-for="id in results" :key="id" @click="open(id)">
          {{ data.papers[id].title }} · {{ data.papers[id].year }}
        </button>
        <p v-if="!results.length">
          未找到匹配论文
        </p>
      </div>
    </div>
    <button
      class="icon theme"
      :title="dark ? '浅色模式' : '深色模式'"
      @click="toggleTheme"
    >
      <component :is="dark ? Sun : Moon" :size="19" />
    </button>
  </header>
  <main @click="query = ''">
    <section ref="stage">
      <div ref="host" class="canvas"></div>
      <p v-if="!graph" class="status">
        {{
          error
            ? '无法绘制图谱，请检查数据和三维图形支持'
            : '正在载入文献网络…'
        }}
      </p>
      <template v-else>
        <div class="legend">
          <button :aria-pressed="!mode" @click="show('')">
            <Layers :size="16" />全部
          </button>
          <button
            v-for="l in layers"
            :key="l.id"
            :aria-pressed="mode === l.id"
            :style="{ '--tone': l.color }"
            @click="show(l.id)"
          >
            <i />{{ l.name['zh-CN'] }}
            <b>{{ graph.nodes.filter((n) => n.layer === l.id).length }}</b>
          </button>
        </div>
        <div class="directions" v-if="!mode || mode === 'paper'">
          <button v-if="path.length" @click="open(path.pop(),false)">← 上一步</button>
        </div>
        <div class="tools">
          <button title="重置视角" @click="reset()">
            <RotateCcw :size="18" />
          </button>
          <button
            title="自动旋转"
            :aria-pressed="rotating"
            @click="toggleRotation"
          >
            <Orbit :size="19" />
          </button>
          <button
            :title="full ? '退出全屏' : '全屏'"
            @click="toggleFull"
          >
            <component :is="full ? Minimize : Maximize" :size="18" />
          </button>
        </div>
      </template>
    </section>
    <aside ref="panel" v-if="graph">
      <div class="caption">
        <BookOpen :size="17" />{{
          paper
            ? current === center
              ? '中心论文'
              : '论文详情'
            : current.startsWith('author:')
              ? '作者'
              : '关键词'
        }}
        <button v-if="selected" @click="viewer.select(null)">
          返回中心
        </button>
      </div>
      <template v-if="paper">
        <h2>{{ paper.title }}</h2>
        <small
          >{{ paper.year || '年份缺失' }} ·
          {{ [paper.author.length ? paper.author.length + " 位作者" : "", paper.evidence_level?.split("，")[0]].filter(Boolean).join(" · ") }}
          <a
            v-if="!dataset || /^W\d+$/.test(current)"
            :href="'https://openalex.org/' + current"
            target="_blank"
            >来源页面 <ExternalLink :size="13" /></a
        ></small>
        <button class="change" @click="$emit('read',current)"><BookOpen :size="15"/>打开论文详情</button>
        <button class="change" v-if="current !== center" @click="open(current)">
          以此论文为中心
          <ArrowUpRight :size="15" />
        </button>
        <div v-for="key in ['keyword', 'refs', 'author']" :key="key" :class="key">
          <h3>
            <component :is="key === 'keyword' ? Tags : key === 'refs' ? BookOpen : Users" :size="16" />{{
              key === 'keyword' ? '关键词' : key === 'refs' ? '参考文献' : '作者'
            }}
            · {{ paper[key].length }}
          </h3>
          <div v-if="key === 'refs'" class="ref-list">
            <button
              class="row"
              :class="{ linked: canvasHover === id || panelHover === id }"
              v-for="(id,i) in paper.refs"
              :key="id"
              @mouseenter="panelHover = id"
              @mouseleave="panelHover = ''"
              @focus="panelHover = id"
              @blur="panelHover = ''"
              @click="current === center ? pick(id) : open(id)"
            >
              <span>[{{ i+1 }}]</span>{{ data.papers[id].title }}
            </button>
            <small v-if="!paper.refs.length">暂无数据</small>
          </div>
          <div v-else class="chips">
            <button
              v-for="id in paper[key]"
              :key="id"
              :class="{ linked: canvasHover === id || panelHover === id }"
              @mouseenter="panelHover = id"
              @mouseleave="panelHover = ''"
              @focus="panelHover = id"
              @blur="panelHover = ''"
              @click.stop="pick(id)"
            >
              {{ data.names[id] }}</button><small v-if="!paper[key].length">暂无数据</small>
          </div>
        </div>
      </template>
      <h2 v-else>{{ data.names[current] }}</h2>
      <div v-if="paper?.uses?.length" class="usage">
        <span v-for="u in paper.uses" :key="u.name" :style="{color:dark?'var(--blue)':intents[u.name]}">{{u.name}} × {{ u.count }}　</span>
      </div>
      <details v-if="paper?.contexts?.length">
        <summary>查看正文引用</summary>
        <p v-for="(h,i) in paper.contexts" :key="i">
          {{h.intent}} · {{ h.page ? '第 '+h.page+' 页' : h.section }}　{{ h.text }}
        </p>
      </details>
      <template v-if="!paper">
        <h3>关联论文 · {{ related.length }}</h3>
        <button
          class="row"
          :class="{ linked: canvasHover === n.id || panelHover === n.id }"
          v-for="n in related"
          :key="n.id"
          @mouseenter="panelHover = n.id"
          @mouseleave="panelHover = ''"
          @click="pick(n.id)"
        >{{ data.papers[n.id].title }}</button>
      </template>
    </aside>
  </main>
  </div>
</template>
<style scoped>
.graph { min-width:0; container-type:inline-size }
header strong { font-size:17px; font-weight:630 }
.search,.legend,.tools,.caption { display:flex; align-items:center; gap:8px }
.search {
  position:relative; border-radius:9px; border:1px solid var(--line); background:var(--surface);
  min-width:0; width:min(46%,470px); margin:auto; padding:0 12px; color:var(--muted)
}
.search:focus-within { border-color:var(--indigo-8); box-shadow:0 0 0 3px var(--wash) }
input { outline:none; color:var(--ink) }
.results {
  position:absolute; top:45px; left:0; width:100%; max-height:58vh; overflow:auto;
  background:var(--elevated); border:1px solid var(--border); box-shadow:var(--shadow16); border-radius:10px; padding:8px
}
.results button,.row { width:100%; line-height:1.55; text-align:left; padding:10px 6px; overflow-wrap:anywhere }
main { display:grid; grid-template-columns:1fr clamp(308px,28vw,406px); height:calc(100dvh - var(--topbar)) }
section { position:relative; min-width:0; overflow:hidden; background:var(--surface); container-type:inline-size }
.canvas { position:absolute; inset:0 }
.legend,.tools,.status { position:absolute; top:18px; left:18px }
.legend,.tools,.directions button {
  gap:2px; padding:4px;
  background:color-mix(in srgb,var(--base) 72%,transparent);
  backdrop-filter:blur(14px) saturate(160%);
  -webkit-backdrop-filter:blur(14px) saturate(160%);
  box-shadow:var(--shadow4);
  border:1px solid var(--line); border-radius:12px
}
.tools { left:auto; right:18px }
.legend button,.tools button,.directions button { height:34px; padding:0 10px; gap:7px; font-size:13px; white-space:nowrap }
.legend button[aria-pressed=true],.tools button[aria-pressed=true] { color:var(--blue); background:var(--wash); font-weight:600 }
i { width:9px; height:9px; border-radius:50%; background:var(--tone); box-shadow:inset 0 0 0 1px #0001 }
b { color:var(--muted); font-size:12px; font-weight:500; font-variant-numeric:tabular-nums }
.directions { position:absolute; bottom:16px; left:16px }
aside { overflow:auto; padding:var(--spacingHorizontalXXL); border-left:1px solid var(--line); scrollbar-width:thin }
@media(prefers-reduced-motion:no-preference) {
  aside > * { animation:pt-rise var(--dur-3) var(--ease-out) both }
}
.caption,.row span,.refs svg { color:var(--blue) }
.caption { font-weight:600 }
.caption button { margin-left:auto; font-size:12px }
h2 { font:600 22px/1.32 var(--serif); letter-spacing:-.45px }
small { flex-wrap:wrap; gap:6px }
h3 { font-size:14px; margin:24px 0 12px }
.chips { display:flex; gap:6px; flex-wrap:wrap; max-height:155px; overflow:auto; scrollbar-width:thin }
.keyword { --accent:var(--highlight) }
.author { --accent:var(--gold) }
h3 svg { color:var(--accent) }
.chips button {
  font-size:12px; color:var(--accent); background:color-mix(in srgb,var(--accent) 10%,transparent);
  padding:6px 9px; text-align:left; overflow-wrap:anywhere
}
.chips button:hover { box-shadow:inset 0 0 0 1px currentColor }
.ref-list { max-height:32vh; overflow:auto; scrollbar-width:thin }
.row { border-top:1px solid var(--line); border-radius:0; font-size:13px; align-items:baseline }
.row span { min-width:22px; font-size:11px; font-variant-numeric:tabular-nums }
.row.linked { background:var(--wash); color:var(--blue) }
.chips button.linked { box-shadow:inset 0 0 0 1.5px currentColor; background:color-mix(in srgb,var(--accent) 20%,transparent) }
.change {
  background:var(--grad-brand); background-size:160% 100%; color:#fff;
  padding:8px 14px; margin-top:12px; font-weight:600;
  box-shadow:0 2px 10px color-mix(in srgb,var(--violet-9) 30%,transparent)
}
.change:hover { background-position:100% 0; color:#fff; transform:translateY(-1px); box-shadow:var(--glow) }
.usage,details { margin-top:14px; font-size:13px; line-height:1.75 }
summary { cursor:pointer; color:var(--blue) }
@container (width < 672px) {
  .tools { top:auto; bottom:14px; right:14px }
  .legend { left:50%; transform:translateX(-50%); top:14px; max-width:96%; overflow:auto }
  .legend button { font-size:12px; padding:0 7px; gap:4px }
}
@container (width < 770px) {
  main { display:block; height:auto }
  section { height:60dvh }
  aside { padding:20px; border-left:0 }
  header strong { display:none }
  header { padding:0 10px; gap:6px }
  .search { flex:1; padding:0 7px; font-size:12px }
  .results { width:calc(100cqi - 24px); left:-40px }
}
@container (width < 450px) {
  .legend b { display:none }
  .legend button { padding:0 5px }
}
</style>
