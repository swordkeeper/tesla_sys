<script setup lang="ts">
import { computed, useId } from 'vue'

const props = defineProps<{ prices?: (number | null)[], tone: string }>()
const fillId = useId()
const plot = computed(() => {
  const prices = props.prices
  if (!prices) return
  const valid = prices.filter((p): p is number => p != null && Number.isFinite(p))
  if (!valid.length) return

  const low = Math.min(...valid), high = Math.max(...valid)
  const level = props.tone === 'up' ? 2 : props.tone === 'down' ? 28 : 15
  let line = '', area = ''
  // 横轴固定为 240 个交易分钟。缺失处断线，未发生的时段保持空白。
  for (let x = 0; x < prices.length; x++) {
    const price = prices[x]
    if (price == null || !Number.isFinite(price)) continue
    const y = high === low ? level : (2 + (high - price) / (high - low) * 26).toFixed(2)
    const point = x + ' ' + y
    const start = prices[x - 1] == null
    line += (start ? 'M' : 'L') + point
    area += (start ? 'M' + x + ' 30' : '') + 'L' + point
    if (prices[x + 1] == null) {
      if (start) line += 'l0 0'
      area += 'V30Z'
    }
  }
  return { line, area }
})
</script>

<template>
  <div class="spark" :class="tone">
    <svg v-if="plot" viewBox="0 0 240 30" preserveAspectRatio="none" role="img" aria-label="通达信分时简图">
      <defs>
        <linearGradient :id="fillId" gradientUnits="userSpaceOnUse" x2="0" y2="30">
          <stop stop-color="currentColor" stop-opacity=".32" />
          <stop offset="1" stop-color="currentColor" stop-opacity=".025" />
        </linearGradient>
      </defs>
      <path :d="plot.area" :fill="'url(#' + fillId + ')'" />
      <path :d="plot.line" stroke="currentColor" fill="none" stroke-width="1.2"
        stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />
    </svg>
    <span v-else aria-label="暂无分时数据">—</span>
  </div>
</template>

<style scoped>
.spark { min-width: 0; padding-left: 6px; text-align: center; }
.spark.up { color: #ff545f; }
.spark.down { color: #17d891; }
svg { display: block; width: 100%; height: 40px; }
span { color: var(--muted); }
</style>
