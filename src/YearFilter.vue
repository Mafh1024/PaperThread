<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { init, use } from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import { dark } from './preferences'

use([BarChart, GridComponent, SVGRenderer])
const props = defineProps({ rows:Array, years:Array })
const year = defineModel()
const host = ref()
const hover = ref(0)
const counts = computed(() => {
  // 仅统计本次结果，保留连续年份的空档。较早年份仍可由下拉框选择。
  const end = props.years[0]
  const start = Math.max(props.years.at(-1), end - 11)
  const values = Array.from({length:end-start+1}, () => 0)
  for (const item of props.rows) {
    if (item.year >= start && item.year <= end) values[item.year-start]++
  }
  return {start, end, values}
})
let chart, observer
function draw() {
  const {start, values} = counts.value
  const css = getComputedStyle(host.value)
  const color = css.getPropertyValue('--blue')
  const muted = css.getPropertyValue('--indigo-7')
  chart.setOption({
    animationDuration:240, animationDurationUpdate:150,
    animation:!matchMedia('(prefers-reduced-motion: reduce)').matches,
    grid:{ top:3, left:0, right:0, bottom:0 },
    xAxis:{ type:'category', show:false, data:values.map((_,i)=>start+i) },
    yAxis:{ type:'value', show:false },
    series:[{
      type:'bar', barWidth:'74%', itemStyle:{ borderRadius:[3,3,1,1] },
      emphasis:{ itemStyle:{ color } },
      data:values.map((value,i)=>({ value, itemStyle:{ color:year.value===start+i ? color : muted } })),
    }],
  })
}
onMounted(() => {
  chart = init(host.value, null, {renderer:'svg'})
  chart.on('mouseover', e => hover.value = counts.value.start + e.dataIndex)
  chart.on('mouseout', () => hover.value = 0)
  chart.on('click', e => {
    const next = counts.value.start + e.dataIndex
    year.value = next === year.value ? '' : next
  })
  observer = new ResizeObserver(() => chart.resize())
  observer.observe(host.value)
  draw()
})
watch([counts,year,dark], draw, {flush:'post'})
onUnmounted(() => { observer.disconnect(); chart.dispose() })
</script>
<template>
  <div class="histogram">
    <div ref="host" class="plot" aria-hidden="true"></div>
    <small v-if="hover">{{hover}} · {{counts.values[hover-counts.start]}} 篇</small>
    <small v-else>本次结果 · {{counts.start}}–{{counts.end}}</small>
  </div>
</template>
<style scoped>
.histogram { margin-top:12px }
.plot { height:60px; border-bottom:1px solid var(--line) }
small { margin-top:5px; font-variant-numeric:tabular-nums }
@media(max-width:720px) { .histogram { flex-basis:100% } .plot { height:42px } }
</style>
