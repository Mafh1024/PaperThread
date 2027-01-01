<script setup>
import { computed, nextTick, onUnmounted, ref } from 'vue'
import { motion, useReducedMotion } from 'motion-v'
import { toast } from 'vue-sonner'
import { Globe, ArrowLeft, ArrowRight, RotateCw, House, ChevronDown, ChevronLeft, ChevronRight, Plus, X, Pencil, Trash2, PanelLeft, Copy, ExternalLink, Check } from '@lucide/vue'

const reduce = useReducedMotion()

// 兼容旧版缓存：若平台名曾存为中文译名，则还原为英文原名。
const zhToEn = {
  '谷歌学术': 'Google Scholar',
  '预印本文库': 'arXiv',
  '电气电子工程师学会文库': 'IEEE Xplore',
  '计算机协会数字图书馆': 'ACM Digital Library',
  '语义学术搜索': 'Semantic Scholar',
  '科学引文索引平台': 'Web of Science',
  '爱思唯尔全文库': 'ScienceDirect',
  '施普林格文献库': 'Springer Nature Link',
  '计算机科学文献库': 'DBLP',
  '每日论文': 'Hugging Face Papers',
  '生物医学文献库': 'PubMed',
  '关联论文': 'Connected Papers',
  '研究兔': 'ResearchRabbit',
}
function displayName(name) {
  return Object.hasOwn(zhToEn, name) ? zhToEn[name] : name
}

const groups = ['中文', '英文']
const defaults = [
  ['知网', 'www.cnki.net'],
  ['万方', 'www.wanfangdata.com.cn'],
  ['维普', 'www.cqvip.com'],
  ['百度学术', 'xueshu.baidu.com'],
  ['国家哲学社会科学文献中心', 'www.ncpssd.cn'],
  ['Google Scholar', 'scholar.google.com'],
  ['arXiv', 'arxiv.org'],
  ['IEEE Xplore', 'ieeexplore.ieee.org/Xplore/home.jsp'],
  ['ACM Digital Library', 'dl.acm.org'],
  ['Semantic Scholar', 'www.semanticscholar.org'],
  ['Web of Science', 'www.webofscience.com'],
  ['ScienceDirect', 'www.sciencedirect.com'],
  ['Springer Nature Link', 'link.springer.com'],
  ['DBLP', 'dblp.org'],
  ['Hugging Face Papers', 'huggingface.co/papers'],
  ['PubMed', 'pubmed.ncbi.nlm.nih.gov'],
  ['Connected Papers', 'www.connectedpapers.com'],
  ['ResearchRabbit', 'app.researchrabbit.ai'],
].map(([name, host]) => ({ name, url: new URL('https://' + host).href, group: language(name) }))
function language(name) { return /[一-龥]/.test(name) ? '中文' : '英文' }
const desktop = window.platformTabs
const stored = desktop ? desktop.load() : JSON.parse(localStorage.getItem('platforms') || 'null')
// 旧版清单保留自定义网址和已删除的站点设置，并还原英文平台名。
const rawSites = Array.isArray(stored)
  ? stored.map(s => ({ ...s, name: displayName(s.name), group: language(displayName(s.name)) }))
  : (stored?.sites || defaults).map(s => ({ ...s, name: displayName(s.name) }))
const sites = ref(rawSites)
const folded = ref(stored?.folded || {})
const group = ref('中文')
let dragging
function persist(next) {
  const data = { sites: next.map(s => ({ ...s })), folded: { ...folded.value } }
  if (desktop) {
    if (!desktop.save(data)) return false
  } else localStorage.setItem('platforms', JSON.stringify(data))
  sites.value = next
  return true
}
function toggle(key) {
  folded.value[key] = !folded.value[key]
  persist(sites.value)
}
function moveSite(key, target) {
  if (!dragging || dragging === target) return
  const next = [...sites.value]
  const index = target ? next.indexOf(target) : next.length
  next.splice(next.indexOf(dragging), 1)
  next.splice(index, 0, { ...dragging, group: key })
  folded.value[key] = false
  persist(next)
}
const tabs = ref([]), active = ref(), strip = ref(), collapsed = ref(false)
const current = computed(() => tabs.value.find(t => t.id === active.value))
const views = new Map()
const siteQuery = ref(''), copied = ref(false)
const visibleSites = computed(() => sites.value.filter(s=>(s.name+' '+s.url).toLowerCase().includes(siteQuery.value.trim().toLowerCase())))
async function copyLink() {
  try {
    await navigator.clipboard.writeText(current.value.url)
    copied.value=true
    setTimeout(()=>copied.value=false,1500)
  } catch { toast.error('复制链接失败') }
}
let serial = 0

function select(id) {
  active.value = id
  nextTick(() => strip.value?.querySelector('.selected')?.scrollIntoView({ block: 'nearest', inline: 'nearest' }))
}
function onTabKey(event, tab) {
  const list = tabs.value
  if (list.length < 2) return
  const idx = list.indexOf(tab)
  let nextIdx = -1
  if (event.key === 'ArrowRight') nextIdx = (idx + 1) % list.length
  else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + list.length) % list.length
  else if (event.key === 'Home') nextIdx = 0
  else if (event.key === 'End') nextIdx = list.length - 1
  if (nextIdx < 0) return
  event.preventDefault()
  select(list[nextIdx].id)
  nextTick(() => strip.value?.querySelectorAll('[role="tab"]')[nextIdx]?.focus())
}
function openSite(site, address) {
  const existing = tabs.value.find(t => t.site === site.url)
  if (existing && !address) return select(existing.id)
  const src = address || site.url
  tabs.value.push({ id: ++serial, site: site.url, src, url: src, title: site.name, loading: true })
  select(serial)
}
function close(tab) {
  const index = tabs.value.indexOf(tab)
  if (views.has(tab.id)) observer.unobserve(views.get(tab.id))
  tabs.value.splice(index, 1)
  if (active.value === tab.id) select((tabs.value[index] || tabs.value.at(-1))?.id)
}
// 固定宽度的站点按实际内容缩放；可响应布局的站点保持原始字号。
const observer = new ResizeObserver(entries => {
  for (const { target } of entries) if (target.clientWidth) fit(target)
})
async function fit(view) {
  const width = view.clientWidth
  if (!width) return
  try {
    // 上次缩小后扩大窗口时，先恢复网页原宽再测量。
    if (width > (view.lastWidth || 0) && view.getZoomFactor() !== 1) {
      view.setZoomFactor(1)
      await new Promise(resolve => requestAnimationFrame(resolve))
    }
    view.lastWidth = width
    const content = await view.executeJavaScript('document.documentElement.scrollWidth')
    if (!view.isConnected || width !== view.clientWidth) return
    const scale = Math.min(1, width / content)
    if (Math.abs(view.getZoomFactor() - scale) > 0.001) view.setZoomFactor(scale)
  } catch { /* 导航时旧页面可能已销毁 */ }
}
function update(tab) {
  const view = views.get(tab.id)
  if (!view) return
  tab.guest = view.getWebContentsId()
  observer.observe(view)
  fit(view)
  // 部分站点在首屏脚本执行后才设置最小宽度。
  clearTimeout(view.fitTimer)
  view.fitTimer = setTimeout(() => fit(view), 850)
  tab.back = view.canGoBack()
  tab.forward = view.canGoForward()
  const url = view.getURL()
  if (/^https?:/i.test(url)) tab.url = url
}
function fail(tab, event) {
  if (event.isMainFrame && event.errorCode !== -3) tab.error = event.errorDescription
}
const unsubscribe = desktop?.listen((id, url) => {
  const parent = tabs.value.find(t => t.guest === id)
  if (parent) openSite({ name:parent.title, url:parent.site }, url)
})
onUnmounted(() => { observer.disconnect(); unsubscribe?.() })

const dialog = ref(), confirmDialog = ref(), pendingRemove = ref(null), editing = ref(), name = ref(''), address = ref(''), warning = ref('')
function edit(site) {
  group.value = site?.group || '中文'
  editing.value = site
  name.value = site?.name || ''
  address.value = site?.url || ''
  warning.value = ''
  dialog.value.showModal()
}
function askRemove() {
  if (!editing.value) return
  pendingRemove.value = editing.value
  nextTick(() => confirmDialog.value?.showModal())
}
function confirmRemove() {
  const target = pendingRemove.value
  pendingRemove.value = null
  confirmDialog.value?.close()
  if (target) save(true, true)
}
function save(remove = false, confirmed = false) {
  let url
  if (!remove) {
    if (!name.value.trim()) return warning.value = '请输入网站名称'
    try {
      const input = address.value.trim()
      const parsed = new URL(input.includes(':') ? input : 'https://' + input)
      if (!['https:', 'http:'].includes(parsed.protocol) || parsed.username || parsed.password) throw Error()
      url = parsed.href
    } catch { return warning.value = '请输入有效的网站地址' }
    if (sites.value.some(s => s !== editing.value && s.url === url)) return warning.value = '该网址已存在'
  }
  const next = [...sites.value]
  const old = editing.value
  const label = name.value.trim()
  const site = { name: label, url, group: group.value }
  if (old) {
    if (remove && !confirmed) return askRemove()
    const index = next.indexOf(old)
    if (remove) next.splice(index, 1)
    else next[index] = site
  } else next.push(site)
  if (!remove) folded.value[group.value] = false
  if (!persist(next)) return warning.value = '无法保存网站列表'
  if (old && old.url !== url) tabs.value.filter(t => t.site === old.url).forEach(close)
  else if (old) tabs.value.filter(t => t.site === old.url).forEach(t => t.title = site.name)
  dialog.value.close()
  if (!remove) openSite(site)
}
if (sites.value.length) openSite(sites.value.find(s => s.name === '知网') || sites.value[0])
</script>

<template>
  <div class="platforms">
    <aside v-show="!collapsed">
      <button class="add" @click="edit()"><Plus :size="17"/>添加搜索引擎</button>
      <input class="site-search" type="search" v-model="siteQuery" placeholder="搜索平台" aria-label="搜索平台"/>
      <p v-if="!visibleSites.length">未找到平台</p>
      <div v-for="key in groups" :key="key" v-show="!siteQuery || visibleSites.some(x=>x.group===key)">
        <button class="group" :aria-expanded="!folded[key]" @click="toggle(key)"
          @dragover.prevent @drop.prevent="moveSite(key)">
          <ChevronDown :size="15" :class="{folded: folded[key]}"/>{{ key }}
        </button>
        <div v-show="siteQuery || !folded[key]">
          <div v-for="site in visibleSites.filter(s => s.group === key)" :key="site.url"
            class="site" :class="{selected: current?.site === site.url}"
            draggable="true" @dragstart="dragging = site" @dragend="dragging = null"
            @dragover.prevent @drop.prevent="moveSite(key, site)">
            <button :title="site.name" @click="openSite(site)"><span>{{ site.name }}</span></button>
            <button class="edit" :title="'编辑' + site.name" @click="edit(site)"><Pencil :size="14"/></button>
          </div>
        </div>
      </div>
    </aside>
    <section>
      <div class="bar">
        <button title="切换平台列表" @click="collapsed = !collapsed"><PanelLeft/></button>
        <button title="后退" :disabled="!current?.back" @click="views.get(active).goBack()"><ArrowLeft/></button>
        <button title="前进" :disabled="!current?.forward" @click="views.get(active).goForward()"><ArrowRight/></button>
        <button title="刷新" :disabled="!current?.guest" @click="views.get(active).reload()"><RotateCw/></button>
        <button title="平台首页" :disabled="!current?.guest" @click="views.get(active).loadURL(current.site)"><House/></button>
        <button title="复制当前链接" :disabled="!current" @click="copyLink"><Check v-if="copied"/><Copy v-else/></button>
        <a v-if="current" :href="current.url" target="_blank" rel="noopener" title="在系统浏览器中打开"><ExternalLink :size="17"/></a>
        <div ref="strip" class="strip" role="tablist" aria-label="已打开的平台标签">
          <div v-for="tab in tabs" :key="tab.id" class="tab" :class="{selected: tab === current}">
            <motion.i
              v-if="tab === current"
              class="tab-pill"
              aria-hidden="true"
              :layout-id="reduce ? undefined : 'platform-active-tab'"
              :transition="{ type: 'spring', stiffness: 420, damping: 34 }"
            />
            <button role="tab" :aria-selected="tab === current" :tabindex="tab === current ? 0 : -1"
              :title="tab.title" @keydown="onTabKey($event, tab)" @click="select(tab.id)"><span>{{ tab.title }}</span></button>
            <button title="关闭标签页" @click="close(tab)"><X :size="14"/></button>
          </div>
        </div>
        <button title="向左滚动" @click="strip.scrollBy(-180,0)"><ChevronLeft/></button>
        <button title="向右滚动" @click="strip.scrollBy(180,0)"><ChevronRight/></button>
      </div>
      <div v-if="!current" class="notice">从左侧选择网站或添加搜索引擎</div>
      <div v-else-if="!desktop" class="notice">
        <Globe :size="30"/>
        <h2>{{ current.title }}</h2>
        <p>桌面端支持在此浏览，网页版可直接打开网站。</p>
        <a :href="current.url" target="_blank" rel="noopener">打开网站 <ExternalLink :size="16"/></a>
      </div>
      <template v-if="desktop">
        <div v-if="current?.loading" class="progress"></div>
        <div v-if="current?.error" class="notice">
          <p>{{current.title}}暂时无法打开，请检查网络或在浏览器中访问。</p>
          <button @click="views.get(active).loadURL(current.url)">重新加载</button>
        </div>
        <webview v-for="tab in tabs" v-show="tab === current && !tab.error" :key="tab.id"
          :ref="el => el ? views.set(tab.id, el) : views.delete(tab.id)"
          allowpopups partition="persist:platforms" :src="tab.src"
          @dom-ready="update(tab)" @did-stop-loading="tab.loading = false; update(tab)"
          @did-start-loading="tab.loading = true; tab.error = ''"
          @did-navigate-in-page="update(tab)" @did-fail-load="fail(tab, $event)"
          @page-title-updated="tab.title = /[一-龥]/.test($event.title) ? $event.title : tab.title" />
      </template>
    </section>
    <dialog ref="dialog">
      <form @submit.prevent="save()">
        <div class="heading">{{ editing ? '编辑搜索引擎' : '添加搜索引擎' }}<button type="button" title="关闭" @click="dialog.close()"><X/></button></div>
        <label>分类<select v-model="group"><option v-for="key in groups" :key="key" :value="key">{{ key }}</option></select></label>
        <label>名称<input v-model="name" autofocus required maxlength="40" placeholder="请输入网站名称"></label>
        <label>网址<input v-model="address" required placeholder="请输入网址"></label>
        <p role="alert">{{ warning }}</p>
        <footer>
          <button v-if="editing" type="button" class="delete" @click="askRemove"><Trash2 :size="15"/>删除</button>
          <button type="button" @click="dialog.close()">取消</button><button class="primary">确定</button>
        </footer>
      </form>
    </dialog>
    <dialog ref="confirmDialog" class="confirm-dialog" aria-labelledby="platform-confirm-title" @close="pendingRemove = null" @click.self="confirmDialog?.close()">
      <h2 id="platform-confirm-title">删除平台入口</h2>
      <p>确认从平台列表中删除「{{ pendingRemove?.name }}」？不会影响外部网站数据。</p>
      <div class="confirm-actions">
        <button type="button" class="btn-outline" @click="confirmDialog?.close()">取消</button>
        <button type="button" class="btn-danger" @click="confirmRemove">确认删除</button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.platforms, .bar, .strip, .tab, .site, footer, .heading, label { display:flex; align-items:center }
.platforms { height:100dvh; min-width:0; align-items:stretch; background:transparent }
aside {
  background:color-mix(in srgb,var(--surface) 78%,transparent);
  backdrop-filter:blur(14px) saturate(150%);
  -webkit-backdrop-filter:blur(14px) saturate(150%);
  width:190px; overflow:auto; padding:16px 10px 28px 16px; border-right:1px solid var(--line); color:var(--text)
}
button { justify-content:center; padding:7px; gap:5px }
button:not(.primary):not(.btn-danger):hover { background:var(--teal-3); color:var(--teal-11) }
button:disabled { opacity:.32; cursor:default }
/* 统一采用 teal-cyan 渐变，与侧栏平台聚合主题色协调 */
.add {
  width:100%; background:linear-gradient(135deg,var(--teal-9),var(--cyan-9)); background-size:160% 100%; color:#fff;
  font-weight:600; margin-bottom:14px; padding:9px 10px;
  box-shadow:0 4px 14px -6px color-mix(in srgb,var(--teal-9) 60%,transparent)
}
.add:hover { background-position:100% 0; color:#fff !important; transform:translateY(-1px) }
.add svg { color:#fff }
.site,.tab { border-radius:9px }
.group { width:100%; justify-content:start; font-weight:600; font-size:13px; color:var(--ink); margin-top:6px }
.group svg { transition:transform var(--dur-2) var(--ease-out); color:var(--teal-11) }
.folded { transform:rotate(-90deg) }
.site {
  margin:2px 0; font-size:13px; height:36px;
  transition:background-color var(--dur-2) var(--ease-out),box-shadow var(--dur-2) var(--ease-out)
}
.site button:first-child { cursor:grab }
.site button:first-child,.tab button:first-child { min-width:0; flex:1; justify-content:start; padding-left:10px }
span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
.edit { opacity:0; pointer-events:none; transition:opacity var(--dur-1) var(--ease-out) }
.site:hover .edit,.site:focus-within .edit { opacity:1; pointer-events:auto }
.site.selected {
  background:linear-gradient(90deg,var(--teal-4),transparent);
  box-shadow:inset 3px 0 0 var(--teal-9);
  color:var(--teal-11); font-weight:600
}
.site.selected button:not(.edit):hover { background:transparent }
section { display:flex; flex:1; min-width:0; flex-direction:column; position:relative }
.bar {
  height:50px; padding:0 8px; border-bottom:1px solid var(--line);
  background:color-mix(in srgb,var(--rail) 78%,transparent);
  backdrop-filter:blur(14px) saturate(160%);
  -webkit-backdrop-filter:blur(14px) saturate(160%);
}
.bar a { padding:7px; color:inherit; border-radius:var(--borderRadiusXLarge) }
.bar a:hover { background:var(--teal-3); color:var(--teal-11) }
.site-search {
  width:100%; background:var(--base); margin-bottom:10px;
  border:1.5px solid var(--line); border-radius:9px; padding:0 10px; height:34px; font-size:13px;
  transition:border-color var(--dur-2) var(--ease-out),box-shadow var(--dur-2) var(--ease-out)
}
.site-search:focus {
  outline:none; border-color:transparent;
  background:linear-gradient(var(--base),var(--base)) padding-box,var(--grad-cool) border-box;
  box-shadow:0 0 0 3px color-mix(in srgb,var(--teal-9) 16%,transparent)
}
.tab { position:relative; isolation:isolate; min-width:0; flex:0 0 164px; font-size:13px }
.tab-pill {
  position:absolute; inset:0; z-index:-1; border-radius:inherit;
  background:var(--base); border:1px solid color-mix(in srgb,var(--teal-8) 45%,var(--line));
  box-shadow:var(--shadow4)
}
.tab.selected { color:var(--teal-11); font-weight:600 }
.tab.selected button:hover { background:transparent }
.platforms section { height:auto }
.notice { line-height:1.8; color:var(--muted) }
.notice a { justify-content:center; padding:10px; font-weight:600 }
.bar>button svg { width:17px; height:17px }
.strip { min-width:0; flex:1; margin:0 10px; gap:5px; overflow:auto; scrollbar-width:none; scroll-behavior:auto }
webview { flex:1; min-height:0; width:100%; min-width:0 }
.progress {
  position:absolute; top:48px; width:100%; height:2.5px;
  background:var(--grad-brand); background-size:200% 100%; animation:flow 1.2s linear infinite
}
@keyframes flow { to { background-position:200% 0 } }
.notice { margin:auto; text-align:center; max-width:85%; overflow-wrap:anywhere }
.notice button { margin:auto; color:var(--violet-11) }
dialog { border:1px solid var(--border); border-radius:16px; padding:22px 26px; width:min(420px,92vw); color:inherit }
.confirm-dialog h2 { margin:0 0 10px; font-size:18px }
.confirm-dialog p { margin:0 0 20px; color:var(--text); line-height:1.65; font-size:14px }
.confirm-actions { display:flex; justify-content:flex-end; gap:10px }
.btn-outline { border:1px solid var(--border); border-radius:8px; height:36px; padding:0 14px; background:var(--base); color:var(--text) }
.btn-danger { background:var(--danger); color:#fff; height:36px; padding:0 16px; border-radius:8px; font-weight:600 }
.btn-danger:hover { opacity:.9; background:var(--danger); color:#fff }

.heading { justify-content:space-between; font-weight:600; font-size:17px }
label { margin-top:18px; gap:15px }
input,select { flex:1; min-width:0; padding:9px; border:1px solid var(--border); border-radius:8px; font-size:14px }
footer { justify-content:flex-end; gap:10px }
.delete,p[role] { color:var(--danger); margin-right:auto }
.notice>svg {
  width:56px; height:56px; padding:14px; border-radius:50%;
  background:linear-gradient(135deg,var(--teal-9),var(--cyan-9)); color:#fff;
  box-shadow:0 8px 20px -6px color-mix(in srgb,var(--teal-9) 55%,transparent)
}
.notice h2 { margin:14px 0 6px; color:var(--ink) }
.notice p { margin:0 auto; max-width:360px }
.notice a {
  width:fit-content; margin:14px auto; padding:8px 16px;
  background:var(--grad-brand); color:#fff; border-radius:10px; box-shadow:var(--glow)
}
.notice a:hover { text-decoration:none; transform:translateY(-1px) }
@media(prefers-reduced-motion:reduce) { .progress {animation:none} }
@media(max-width:680px) { aside {width:134px} .add {padding:8px 0; font-size:12px; gap:3px} .bar {padding:0;flex-wrap:wrap;height:auto} .strip {flex:1 1 55%} .bar a {padding:3px} .bar>button {padding:3px} .strip {margin:0} }
</style>
