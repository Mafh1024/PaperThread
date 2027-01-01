<script setup>
import { ref } from 'vue'
import { RadioGroupRoot, RadioGroupItem, SwitchRoot, SwitchThumb } from 'reka-ui'
import { Sun, Moon, Monitor, X, RotateCcw, Check } from '@lucide/vue'
import { prefs, defaults, mac, shortcutLabel, shortcutKey } from './preferences'

const dialog = ref(), keysDialog = ref(), editing = ref(''), warning = ref('')
const modes = { light: Sun, dark: Moon, system: Monitor }
function open() {
  cancel()
  dialog.value.showModal()
}
function openKeys() {
  cancel()
  keysDialog.value.showModal()
}
function closeKeys() {
  cancel()
  keysDialog.value.close()
}
defineExpose({ open })
function cancel() {
  editing.value = warning.value = ''
}
function capture(event, name) {
  if (editing.value !== name || event.key === 'Tab') return
  event.preventDefault()
  event.stopPropagation()
  if (event.key === 'Escape') return cancel()
  if (['Control', 'Meta', 'Alt', 'Shift'].includes(event.key)) return
  const key = shortcutKey(event)
  if (!key) {
    warning.value = '请按住修饰键，再按字母、数字或逗号。'
    return
  }
  const conflict = Object.keys(prefs.shortcuts).find(k => k !== name && prefs.shortcuts[k] === key)
  if (conflict) {
    warning.value = '此快捷键已用于「'+conflict+'」'
    return
  }
  if (/^Mod\+[ACFHMNPQRSTUVWXZ]$/.test(key) ||
      ['Mod+Shift+Z', 'Mod+Shift+I', 'Mod+Shift+R', 'Mod+Alt+I'].includes(key)) {
    warning.value = '该组合是常用系统或编辑快捷键，请换一个。'
    return
  }
  prefs.shortcuts[name] = key
  cancel()
}
</script>
<template>
  <dialog class="settings" ref="dialog" aria-labelledby="settings-title" @close="cancel" @click.self="dialog.close()">
    <div class="inner">
      <div class="heading">
        <h2 id="settings-title">设置</h2>
        <button class="icon" aria-label="关闭" @click="dialog.close()"><X :size="18"/></button>
      </div>
      <div class="scroll-body">
        <h3>外观</h3>
        <RadioGroupRoot v-model="prefs.theme" class="themes" aria-label="外观">
          <RadioGroupItem v-for="(icon,key) in modes" :key="key" :value="key">
            <div class="sample" :class="key"><div></div><span></span><span></span><span></span></div>
            <span><component :is="icon" :size="16"/>{{ {light:'浅色',dark:'深色',system:'跟随系统'}[key] }}
            <Check v-if="prefs.theme===key" :size="16"/></span>
          </RadioGroupItem>
        </RadioGroupRoot>
        <div class="option">
          <div><label for="graph-dark">知识图谱使用深色背景</label>
            <p>图谱单独设置，不影响论文阅读和文献库。</p>
          </div>
          <SwitchRoot id="graph-dark" v-model="prefs.graphDark" class="switch"><SwitchThumb/></SwitchRoot>
        </div>
        <div class="option">
          <div><label for="online">导入后联网分析</label>
            <p>补全书目和开放全文，并将正文、书目和摘要发送给 DeepSeek 分析贡献。</p>
          </div>
          <SwitchRoot id="online" v-model="prefs.online" class="switch"><SwitchThumb/></SwitchRoot>
        </div>
        <div class="option">
          <div><span class="opt-label">快捷键</span>
            <p>自定义导航、搜索与界面操作的键盘快捷键。</p>
          </div>
          <button type="button" class="edit-keys-btn" @click="openKeys">编辑</button>
        </div>
      </div>
      <footer>
        <button class="primary" @click="dialog.close()">完成</button>
      </footer>
    </div>
  </dialog>
  <dialog class="keys-dialog" ref="keysDialog" aria-labelledby="keys-title" @close="cancel" @click.self="closeKeys">
    <div class="inner">
      <div class="heading">
        <h2 id="keys-title">快捷键设置</h2>
        <button class="icon" aria-label="关闭快捷键设置" @click="closeKeys"><X :size="18"/></button>
      </div>
      <div class="scroll-body">
        <p>点击下方对应功能右侧的快捷键框，直接在键盘上按下新组合键即可录入（按 {{ mac ? '⌘' : 'Ctrl' }} 搭配字母、数字或逗号，按 Esc 取消录入）。</p>
        <div class="keyrow" v-for="(_, name) in defaults" :key="name">
          <span>{{name}}</span>
          <button :aria-label="name" :class="{recording:editing===name}" @click="cancel();editing=name"
            @blur="cancel" @keydown="capture($event,name)">
            <kbd>{{editing===name?'请按下快捷键…':shortcutLabel(prefs.shortcuts[name])}}</kbd>
          </button>
          <small role="alert" v-if="editing===name && warning">{{warning}}</small>
        </div>
      </div>
      <footer>
        <button class="reset" @click="prefs.shortcuts={...defaults};cancel()"><RotateCcw :size="15"/>恢复默认快捷键</button>
        <button class="primary" @click="closeKeys">完成</button>
      </footer>
    </div>
  </dialog>
</template>
<style scoped>
.settings,.keys-dialog { padding:0; width:min(540px,94vw); overflow:hidden }
.inner { padding:24px 28px; display:flex; flex-direction:column; max-height:90dvh }
.scroll-body { flex:1; overflow-y:auto; padding-right:4px; margin-right:-4px }
.heading,.option,.keyrow,footer,.themes button>span { display:flex; align-items:center; justify-content:space-between; gap:12px }
h2 { font:650 22px system-ui; margin:0 }
h3 { margin:18px 0 12px }
.opt-label { font-weight:550 }
.edit-keys-btn {
  flex:none; padding:6px 14px; border:1px solid var(--border); border-radius:8px;
  background:var(--base); color:var(--text); font-size:13px
}
.edit-keys-btn:hover { background:var(--violet-3); border-color:var(--violet-8); color:var(--violet-11) }
.themes { display:grid; grid-template-columns:repeat(3,1fr); gap:12px; margin-bottom:22px }
.themes button {
  display:grid; padding:6px; gap:8px; border:1.5px solid var(--line); border-radius:14px;
  transition:border-color var(--dur-2) var(--ease-out),background-color var(--dur-2) var(--ease-out),box-shadow var(--dur-2) var(--ease-out),transform var(--dur-2) var(--ease-out)
}
.themes button:hover { border-color:var(--violet-7); transform:translateY(-2px) }
.themes button>span { font-size:13px; justify-content:center; padding-bottom:4px; gap:6px }
.themes [data-state=checked] {
  color:var(--violet-11); background:var(--violet-3); border-color:var(--violet-9);
  box-shadow:0 8px 20px -12px color-mix(in srgb,var(--violet-9) 65%,transparent); font-weight:600
}
/* 缩略图同步学术极光配色 */
.sample {
  border-radius:9px; height:74px; padding:14px 12px 10px 35%; position:relative;
  background:radial-gradient(65% 65% at 90% 15%,#fce7f3,transparent 70%),radial-gradient(60% 60% at 30% 90%,#e0f2fe,transparent 70%),#fff;
  border:1px solid #161b341a; overflow:hidden
}
.sample div { position:absolute; inset:0 68% 0 0; background:#f3f1ff }
.sample div:after { content:''; position:absolute; inset:18% 15% 64%; border-radius:4px; background:var(--grad-brand) }
.sample span { display:block; margin:6px; background:#e2e6f5; height:6px; border-radius:4px }
.sample span:first-of-type { width:58%; background:linear-gradient(90deg,#6e56cf,#d6409f) }
.sample.dark {
  background:radial-gradient(65% 65% at 90% 15%,#3b1f3b,transparent 70%),radial-gradient(60% 60% at 30% 90%,#142f40,transparent 70%),#1a1e2e
}
.sample.dark div { background:#131625 }
.sample.dark span { background:#3a4058 }
.sample.dark span:first-of-type { background:linear-gradient(90deg,#9e8cfc,#f379b4) }
.system { background:linear-gradient(112deg,#f7f5ff 50%,#1b1f32 50%) }
.system span { background:linear-gradient(112deg,#cfd5f0,#58607e) }
.option { padding:18px 0; border-top:1px solid var(--line) }
.option label { font-weight:550 }
.switch {
  flex:none; width:42px; height:24px; padding:3px; border-radius:999px; background:var(--slate-7);
  transition:background-color var(--dur-2) var(--ease-out),box-shadow var(--dur-2) var(--ease-out)
}
.switch span {
  display:block; width:18px; height:18px; border-radius:999px; background:#fff;
  box-shadow:0 1px 3px rgba(0,0,0,.22);
  transition:transform var(--dur-3) var(--ease-spring),width var(--dur-1) var(--ease-out)
}
.switch:active span { width:21px }
.switch[data-state=checked] { background:var(--grad-brand); box-shadow:0 4px 12px -4px color-mix(in srgb,var(--violet-9) 65%,transparent) }
.switch[data-state=checked] span { transform:translateX(18px) }
.switch[data-state=checked]:active span { transform:translateX(15px) }
p { margin:12px 0; line-height:1.65; font-size:13px; color:var(--muted) }
.option p { margin:6px 0 0; max-width:355px }
.keyrow { padding:6px 0; flex-wrap:wrap; gap:4px }
.keyrow button { background:var(--surface); border:1.5px solid var(--line); padding:5px 10px; min-width:75px; justify-content:center }
.keyrow button.recording {
  border-color:transparent;
  background:linear-gradient(var(--base),var(--base)) padding-box,var(--grad-brand) border-box;
  color:var(--violet-11); box-shadow:0 0 0 3px color-mix(in srgb,var(--violet-9) 16%,transparent)
}
.keyrow small { width:100%; justify-content:flex-end; color:var(--danger) }
footer { padding-top:16px; border-top:1px solid var(--line); margin-top:10px }
.primary { margin-left:auto; min-width:80px }
.reset { color:var(--violet-11); padding:6px }
@media(max-width:540px) { .inner {padding:16px} .themes {gap:5px} .themes button>span {font-size:12px; gap:3px} }
</style>
