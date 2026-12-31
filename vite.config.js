import vue from '@vitejs/plugin-vue'
export default {
  plugins: [vue({ template: { compilerOptions: { isCustomElement: tag => tag === 'webview' } } })],
  server: { proxy: { '/api': 'http://127.0.0.1:8196' } },
}
