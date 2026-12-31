import { createApp, watchEffect } from 'vue'
import App from './Reader.vue'
import './style.css'
import { webLightTheme, webDarkTheme } from '@fluentui/tokens'
import { dark } from './preferences'

// 根据当前明暗模式动态注入 Fluent 设计令牌，保证深浅色阴影与海拔层次一致。
const tokenKeys = [
  'spacingHorizontalM', 'spacingHorizontalL', 'spacingHorizontalXXL',
  'borderRadiusLarge', 'borderRadiusXLarge', 'shadow4', 'shadow16',
  'durationFast', 'curveEasyEase', 'fontSizeBase300', 'fontWeightSemibold',
]
watchEffect(() => {
  const theme = dark.value ? webDarkTheme : webLightTheme
  for (const key of tokenKeys) {
    document.documentElement.style.setProperty('--' + key, theme[key])
  }
})
createApp(App).mount('#app')
