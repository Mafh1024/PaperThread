<template>
  <svg viewBox="0 0 52 52" aria-hidden="true">
    <defs>
      <linearGradient id="pt-mark-back" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#6e86ff" />
        <stop offset="100%" stop-color="#9e7bff" />
      </linearGradient>
      <linearGradient id="pt-mark-mid" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#22b8cf" />
        <stop offset="100%" stop-color="#5b6ef5" />
      </linearGradient>
      <linearGradient id="pt-mark-front" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#7c5cff" />
        <stop offset="100%" stop-color="#e64980" />
      </linearGradient>
    </defs>
    <path fill="url(#pt-mark-back)" d="M2 13 31 3v34L2 47z" />
    <path fill="url(#pt-mark-mid)" d="M10 8 40 3v36L10 44z" />
    <path fill="url(#pt-mark-front)" d="M18 5 49 10v36L18 41z" />
    <path stroke="white" stroke-width="2.7" stroke-linecap="round"
      d="m25 16 17 3m-17 5 17 3m-17 5 9 1.6" />
  </svg>
</template>
<style scoped>
svg { width:32px; flex:none; stroke:none; transition:transform var(--dur-3) var(--ease-spring) }
</style>
