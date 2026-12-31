<script setup>
import { ref } from 'vue'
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
const examples = [
  [FileText, '论文标题', 'Attention Is All You Need'],
  [Hash, 'arXiv ID', '1706.03762'],
  [Link2, 'DOI', '10.1038/nature14539'],
  [Tags, '研究主题', '深度学习'],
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
      <h1>检索学术文献</h1>
      <div class="lookup">
        <input ref="field" v-model="query" type="search" aria-label="搜索论文"
          placeholder="输入论文标题、DOI、arXiv ID 或关键词…"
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
      <button type="button" v-for="[icon,kind,text] in examples" :key="kind"
        @click="repeat(text,kind==='研究主题'?'topic':'auto')">
        <component class="kind" :is="icon"/>
        <span><small>{{kind}}</small>{{text}}</span><ArrowUpRight :size="16"/>
      </button>
    </div>
  </motion.div>
</template>
<style scoped>
.home { max-width:1060px; margin:clamp(38px,12vh,148px) auto; padding:0 clamp(18px,4vw,64px) 36px }
.discovery {
  position:relative; isolation:isolate; overflow:hidden;
  padding:clamp(26px,3vw,44px); padding-bottom:38px; border-radius:20px;
  background:linear-gradient(113deg,#f2f6ff 1%,#e5edff 52%,#e8e4ff 100%);
  border:1px solid #dae2f7;
}
:root.dark .discovery { background:linear-gradient(115deg,#202942,#242c4a 60%,#372e58); border-color:var(--border) }
.illustration { right:3%; top:7px; z-index:-1 }
h1 { margin:10px 0 37px; font-size:clamp(26px,2.65vw,37px); line-height:1.4; letter-spacing:-.8px; font-weight:680 }
.lookup {
  display:flex; align-items:center; gap:14px; background:var(--base); border:1px solid var(--line);
  border-radius:13px; padding:8px; box-shadow:0 8px 24px #2d42771a,0 1px 4px #223b7212
}
.lookup:focus-within { border-color:var(--indigo-8); box-shadow:0 0 0 4px var(--indigo-4) }
.lookup input { flex:1; padding-left:10px; font-size:16px; color:var(--ink); outline:none }
.lookup .primary { padding:12px 22px; border-radius:9px }
.lookup .primary:disabled { opacity:1 }
.lookup .kbd-btn { border:1px solid var(--line); padding:3px 7px; color:var(--muted); border-radius:6px; background:var(--surface) }
.lookup .kbd-btn:hover { border-color:var(--indigo-7); color:var(--blue); background:var(--wash) }
.lookup kbd { font-size:12px }
h3 { font-size:17px; margin:32px 2px 16px }
.samples { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px }
.samples button { min-width:0; padding:17px 18px; border:1px solid var(--line); border-radius:12px; gap:12px; text-align:left; font-weight:550 }
.samples button:hover { border-color:var(--indigo-7) }
.samples button span { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.samples svg:last-child { margin-left:auto; color:var(--muted) }
.kind { width:38px; height:38px; padding:9px; background:var(--wash); color:var(--blue); border-radius:10px }
.samples button:nth-child(2) .kind { background:var(--violet-3); color:var(--violet-11) }
.samples button:nth-child(3) .kind { background:var(--amber-3); color:var(--gold) }
.samples button:nth-child(4) .kind { background:var(--red-3); color:var(--red-11) }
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
  .lookup input { font-size:13px }
  .lookup .primary { padding:9px }
}

</style>
