// 学术平台、数据源与常见英文专有名词统一保留英文原名。
export function sourceName(name) {
  return name
}

// 只做友好错误兜底，保留 DOI、PDF、arXiv、OpenAlex、DeepSeek、MB、HTTP/HTTPS、WebGL 2 等通用英文术语。
export function notice(message) {
  if (!message || !/[一-龥]/.test(message)) return '服务暂时不可用，请稍后重试'
  return message
}
