<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Search, ArrowUpRight, FileText, Hash, Link2, Tags } from '@lucide/vue'
import { motion, useReducedMotion } from 'motion-v'
import { prefs, shortcutLabel } from './preferences'
import BookArt from './BookArt.vue'

defineProps({ busy:Boolean, error:String })
const emit = defineEmits(['search', 'openPalette'])
const query = defineModel('query')
const mode = defineModel('mode')
const field = ref()
const reduce = useReducedMotion()
// 窄屏下缩短占位文案，避免 375px 视口被硬截断。
const narrow = ref(false)
let mq
const syncNarrow = () => { narrow.value = Boolean(mq?.matches) }
onMounted(() => {
  mq = window.matchMedia('(max-width: 570px)')
  syncNarrow()
  mq.addEventListener?.('change', syncNarrow)
})
onBeforeUnmount(() => mq?.removeEventListener?.('change', syncNarrow))
const examples = [
  [FileText, '论文标题', 'Attention Is All You Need', 'indigo'],
  [Hash, 'arXiv ID', '1706.03762', 'cyan'],
  [Link2, 'DOI', '10.1038/nature14539', 'amber'],
  [Tags, '研究主题', '深度学习', 'pink'],
]
function repeat(text, kind) {
  mode.value = kind
  query.value = text
  emit('search',text)
}
defineExpose({focus: () => { field.value.focus(); field.value.select() }})
</script>
<template>
  <motion.div class="home" :initial="reduce ? false : {opacity:0,y:5}" :animate="{opacity:1,y:0}" :transition="{duration:.23}">
    <form class="discovery" @submit.prevent="emit('search',query)">
      <BookArt class="illustration" />
      <h1>检索<span class="grad-text">学术文献</span></h1>
      <div class="lookup">
        <input ref="field" v-model="query" type="search" aria-label="搜索论文"
          :placeholder="narrow ? '搜索标题、DOI 或 arXiv ID' : '输入论文标题、DOI、arXiv ID 或关键词…'"
          maxlength="500" :disabled="busy"/>
        <button v-if="!query" type="button" class="kbd-btn" title="打开命令面板" @click="emit('openPalette')">
          <kbd>{{shortcutLabel(prefs.shortcuts['文献搜索'])}}</kbd>
        </button>
        <button class="primary" aria-label="搜索" :disabled="busy||!query.trim()"><Search :size="19"/><span>搜索</span></button>
      </div>
    </form>
    <p v-if="error" role="alert">{{error}}</p>
    <h3>检索示例</h3>
    <div class="samples">
      <motion.button type="button" v-for="([icon,kind,text,hue],i) in examples" :key="kind"
        :style="{ '--c3': `var(--${hue}-3)`, '--c9': `var(--${hue}-9)`, '--c11': `var(--${hue}-11)` }"
        :initial="reduce ? false : { opacity:0, y:12 }"
        :animate="{ opacity:1, y:0 }"
        :transition="{ delay: .12 + i * .06, type:'spring', stiffness:260, damping:24 }"
        :while-hover="reduce ? undefined : { y:-3 }"
        :while-press="{ scale:.98 }"
        @click="repeat(text,kind==='研究主题'?'topic':'auto')">
        <component class="kind" :is="icon"/>
        <span><small>{{kind}}</small>{{text}}</span><ArrowUpRight class="arrow" :size="16"/>
      </motion.button>
    </div>
  </motion.div>
</template>
<style scoped>
.home { max-width:1060px; margin:clamp(38px,12vh,148px) auto; padding:0 clamp(18px,4vw,64px) 36px }
.discovery {
  position:relative; isolation:isolate; overflow:hidden;
  padding:clamp(26px,3vw,44px); padding-bottom:38px; border-radius:22px;
  background:
    radial-gradient(60% 80% at 8% 12%,color-mix(in srgb,var(--indigo-4) 70%,transparent),transparent 70%),
    radial-gradient(50% 75% at 88% 10%,color-mix(in srgb,var(--pink-3) 72%,transparent),transparent 70%),
    radial-gradient(55% 75% at 72% 96%,color-mix(in srgb,var(--cyan-3) 68%,transparent),transparent 70%),
    radial-gradient(48% 70% at 24% 92%,color-mix(in srgb,var(--violet-4) 62%,transparent),transparent 70%),
    #f7f8ff;
  border:1px solid color-mix(in srgb,var(--violet-6) 70%,transparent);
  box-shadow:0 18px 46px -26px color-mix(in srgb,var(--violet-9) 35%,transparent)
}
.discovery::before {
  content:''; position:absolute; inset:-30%; z-index:-2; pointer-events:none;
  background:
    radial-gradient(35% 35% at 30% 40%,color-mix(in srgb,var(--violet-5) 45%,transparent),transparent 70%),
    radial-gradient(32% 32% at 72% 55%,color-mix(in srgb,var(--cyan-4) 40%,transparent),transparent 70%);
  filter:blur(28px); will-change:transform
}
@media(prefers-reduced-motion:no-preference) {
  .discovery::before { animation:pt-aurora 32s var(--ease-in-out) infinite alternate }
  .illustration { animation:pt-float-t 6s ease-in-out infinite }
}
:root.dark .discovery {
  background:
    radial-gradient(60% 80% at 8% 12%,color-mix(in srgb,var(--indigo-5) 45%,transparent),transparent 70%),
    radial-gradient(50% 75% at 88% 10%,color-mix(in srgb,var(--pink-5) 36%,transparent),transparent 70%),
    radial-gradient(55% 75% at 72% 96%,color-mix(in srgb,var(--cyan-5) 34%,transparent),transparent 70%),
    linear-gradient(125deg,#192038,#211f3f 60%,#2c1d3d);
  border-color:color-mix(in srgb,var(--violet-7) 55%,transparent)
}
.illustration { right:3%; top:7px; z-index:-1 }
h1 { margin:10px 0 37px; font-size:clamp(26px,2.65vw,37px); line-height:1.4; letter-spacing:-.8px; font-weight:680 }
.lookup {
  display:flex; align-items:center; gap:14px; background:var(--base); border:1.5px solid var(--line);
  border-radius:14px; padding:8px; box-shadow:0 8px 24px #2d42771a,0 1px 4px #223b7212;
  transition:box-shadow var(--dur-2) var(--ease-out),border-color var(--dur-2) var(--ease-out)
}
.lookup:focus-within {
  border-color:transparent;
  background:linear-gradient(var(--base),var(--base)) padding-box,var(--grad-brand) border-box;
  box-shadow:0 0 0 5px color-mix(in srgb,var(--violet-9) 14%,transparent),var(--glow)
}
.lookup input { flex:1; padding-left:10px; font-size:16px; color:var(--ink); outline:none }
.lookup .primary { padding:12px 22px; border-radius:10px }
.lookup .primary:disabled { opacity:1 }
.lookup .kbd-btn { border:1px solid var(--line); padding:3px 7px; color:var(--muted); border-radius:6px; background:var(--surface) }
.lookup .kbd-btn:hover { border-color:var(--violet-7); color:var(--violet-11); background:var(--violet-3) }
.lookup kbd { font-size:12px }
h3 { font-size:17px; margin:32px 2px 16px }
.samples { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px }
.samples button {
  min-width:0; padding:17px 18px; border:1px solid var(--line); border-radius:14px; gap:12px;
  text-align:left; font-weight:550; background:color-mix(in srgb,var(--base) 82%,transparent)
}
.samples button:hover {
  border-color:var(--c9);
  background:linear-gradient(135deg,var(--c3),color-mix(in srgb,var(--base) 92%,transparent) 72%);
  color:var(--ink);
  box-shadow:0 10px 24px -12px color-mix(in srgb,var(--c9) 65%,transparent)
}
.samples button span { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.samples .arrow { margin-left:auto; color:var(--muted); transition:transform var(--dur-2) var(--ease-spring),color var(--dur-2) var(--ease-out) }
.samples button:hover .arrow { transform:translate(2px,-2px); color:var(--c11) }
.kind { width:38px; height:38px; padding:9px; background:var(--c3); color:var(--c11); border-radius:11px; transition:transform var(--dur-3) var(--ease-spring) }
.samples button:hover .kind { transform:scale(1.08) rotate(-5deg) }
@media(max-width:1100px) {
  .illustration { transform:scale(.8); transform-origin:right top; right:2% }
}
@media(max-width:760px) {
  .illustration { transform:scale(.6) }
  .samples { grid-template-columns:1fr }
  .lookup .kbd-btn {display:none}
  .home { padding-inline:14px; margin-top:40px }
  h1 { margin:6px 0 24px }
}
@media(max-width:570px) {
  .illustration,.lookup button span { display:none }
  .discovery { padding:18px; border-radius:14px }
  .lookup { gap:6px; padding:5px }
  .lookup input { font-size:13px; padding-left:6px }
  .lookup .primary { padding:9px }
}

</style>
