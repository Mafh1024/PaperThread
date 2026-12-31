<script setup>
import {
  watchEffect,
  ref,
  shallowRef,
  computed,
  onMounted,
  onUnmounted,
} from 'vue'
import { Strata } from 'kgstrata'
import {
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
defineEmits(['back'])
const panel = ref(),
  host = ref(),
  data = shallowRef(),
  graph = shallowRef(),
  query = ref(''),
  error = ref('')
const center = ref(props.dataset?.center || 'W2963341956'),
  selected = ref(''),
  rotating = ref(false)
let viewer,
  ids = [],
  restorePixelRatio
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
const light = ref(
  localStorage.theme
    ? localStorage.theme === 'light'
    : true,
)
const palette = computed(() => (light.value ? 'light' : 'dark'))
watchEffect(() => {
  document.documentElement.dataset.theme = localStorage.theme = palette.value
  viewer?.setTheme({ scheme: palette.value })
})
const en = ref(localStorage.lang === 'en')
const t = (zh, english) => (en.value ? english : zh)
const mode = ref(''),
  stage = ref(),
  full = ref(false)
watchEffect(() => {
  document.documentElement.lang = localStorage.lang = t('zh-CN', 'en')
  document.title = 'PaperThread · ' + t('知识图谱', 'Knowledge graph')
  viewer?.setLocale(document.documentElement.lang)
})
function reset(duration = 0.45) {
  viewer.shot(mode.value ? 'top' : 'overview', {
    duration: matchMedia('(prefers-reduced-motion: reduce)').matches
      ? 0
      : duration,
  })
}
function show(id) {
  mode.value = id
  viewer.select(null)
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
      theme: { scheme: palette.value },
      locale: document.documentElement.lang,
      heroMix: { paper: 1, author: 0.55, keyword: 0.55 },
      anchor: 'paper',
      secondaryScale: 0.85,
      idleRotate: false,
      labels: { mode: 'always', maxWidth: 145 },
    })
    // kgstrata 每帧重建样式，按原始引用边的用途覆盖线色。
    viewer.use({
      name: 'citation-intent',
      install(ctx) {
        ctx.overlay({
          needsFrame: () => false,
          paint(looks) {
            if (!ctx.model) return
            ctx.model.edgeTag.forEach((tag, i) => {
              if (!intents[tag]) return
              const edge = looks.edges[i]
              edge.colorA = edge.colorB = intents[tag]
              edge.width = Math.max(edge.width, 2)
              edge.alpha = Math.max(edge.alpha, 0.8)
            })
          },
        })
      },
    })
    viewer.on('select', ({ node }) => {
      selected.value = node?.id || ''
      panel.value?.scrollTo(0, 0)
    })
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
  <header>
    <div class="brand"><Layers color="#75aeff" />PaperThread</div>
    <button class="back" @click="$emit('back')">
      ← {{ t('阅读', 'Read') }}
    </button>
    <div class="search">
      <Search :size="17" /><input
        v-model="query"
        :placeholder="
          t('搜索论文、关键词或作者', 'Search papers, keywords or authors')
        "
        @keydown.esc="query = ''"
        @keydown.enter="open(results[0])"
      />
      <div v-if="query.trim()" class="results">
        <button v-for="id in results" :key="id" @click="open(id)">
          {{ data.papers[id].title }} · {{ data.papers[id].year }}
        </button>
        <p v-if="!results.length">
          {{ t('未找到匹配论文', 'No matching papers') }}
        </p>
      </div>
    </div>
    <button
      class="theme"
      :title="light ? t('暗色模式', 'Dark mode') : t('亮色模式', 'Light mode')"
      @click="light = !light"
    >
      <component :is="light ? Moon : Sun" :size="19" />
    </button>
    <button class="lang" @click="en = !en">{{ t('EN', '中文') }}</button>
  </header>
  <main @click="query = ''">
    <section ref="stage">
      <div ref="host" class="canvas"></div>
      <p v-if="!graph" class="status">
        {{
          error
            ? t(
                '请检查数据文件和 WebGL 2 支持',
                'Check the dataset and WebGL 2 support',
              )
            : t('正在载入文献网络…', 'Loading papers…')
        }}
      </p>
      <template v-else>
        <div class="legend">
          <button :aria-pressed="!mode" @click="show('')">
            <Layers :size="16" />{{ t('全部', 'All') }}
          </button>
          <button
            v-for="l in layers"
            :key="l.id"
            :aria-pressed="mode === l.id"
            :style="{ '--tone': l.color }"
            @click="show(l.id)"
          >
            <i />{{ t(l.name['zh-CN'], l.name.en) }}
            <b>{{ graph.nodes.filter((n) => n.layer === l.id).length }}</b>
          </button>
        </div>
        <div class="directions" v-if="!mode || mode === 'paper'">
          <button v-if="path.length" @click="open(path.pop(),false)">← {{ t('上一步','Back') }}</button>
        </div>
        <div class="tools">
          <button :title="t('重置视角', 'Reset view')" @click="reset()">
            <RotateCcw :size="18" />
          </button>
          <button
            :title="t('自动旋转', 'Auto-rotate')"
            :aria-pressed="rotating"
            @click="toggleRotation"
          >
            <Orbit :size="19" />
          </button>
          <button
            :title="
              full ? t('退出全屏', 'Exit fullscreen') : t('全屏', 'Fullscreen')
            "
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
              ? t('中心论文', 'Focus paper')
              : t('论文详情', 'Paper details')
            : current.startsWith('author:')
              ? t('作者', 'Author')
              : t('关键词', 'Keyword')
        }}
        <button v-if="selected" @click="viewer.select(null)">
          {{ t('返回中心', 'Back to focus') }}
        </button>
      </div>
      <template v-if="paper">
        <h2>{{ paper.title }}</h2>
        <small
          >{{ paper.year || t('年份缺失', 'Year unknown') }} ·
          {{ [paper.author.length ? paper.author.length + t(" 位作者", " authors") : "", paper.evidence_level?.split("，")[0]].filter(Boolean).join(" · ") }}
          <a
            v-if="!dataset || /^W\d+$/.test(current)"
            :href="'https://openalex.org/' + current"
            target="_blank"
            >OpenAlex <ExternalLink :size="13" /></a
        ></small>
        <button class="change" v-if="current !== center" @click="open(current)">
          {{ t('以此论文为中心', 'Explore this paper') }}
          <ArrowUpRight :size="15" />
        </button>
        <div v-for="key in ['keyword', 'refs', 'author']" :key="key" :class="key">
          <h3>
            <component :is="key === 'keyword' ? Tags : key === 'refs' ? BookOpen : Users" :size="16" />{{
              key === 'keyword' ? t('关键词', 'Keywords') : key === 'refs' ? t('参考文献', 'References') : t('作者', 'Authors')
            }}
            · {{ paper[key].length }}
          </h3>
          <div v-if="key === 'refs'" class="ref-list">
            <button class="row" v-for="(id,i) in paper.refs" :key="id" @click="current === center ? pick(id) : open(id)">
              <span>[{{ i+1 }}]</span>{{ data.papers[id].title }}
            </button>
            <small v-if="!paper.refs.length">{{ t('暂无数据', 'No data') }}</small>
          </div>
          <div v-else class="chips">
            <button v-for="id in paper[key]" :key="id" @click.stop="pick(id)">
              {{ data.names[id] }}</button><small v-if="!paper[key].length">{{
              t('暂无数据', 'No data')
            }}</small>
          </div>
        </div>
      </template>
      <h2 v-else>{{ data.names[current] }}</h2>
      <div v-if="paper?.uses?.length" class="usage">
        <span v-for="u in paper.uses" :key="u.name" :style="{color:intents[u.name]}">{{ u.name }} × {{ u.count }}　</span>
      </div>
      <details v-if="paper?.contexts?.length">
        <summary>{{ t('查看正文引用','Citation contexts') }}</summary>
        <p v-for="(h,i) in paper.contexts" :key="i">
          {{ h.intent }} · {{ h.page ? 'p. ' + h.page : h.section }}　{{ h.text }}
        </p>
      </details>
      <template v-if="!paper">
        <h3>{{ t('关联论文', 'Related papers') }} · {{ related.length }}</h3>
        <button class="row" v-for="n in related" :key="n.id" @click="pick(n.id)">{{ data.papers[n.id].title }}</button>
      </template>
    </aside>
  </main>
</template>
