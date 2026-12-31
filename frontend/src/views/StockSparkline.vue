<script setup lang="ts">
import { computed, useId } from 'vue'
import { auctionPlot, percent, type AuctionSample } from './market'
import type { LivePrice } from './useSectorQuotes'

const props = defineProps<{ prices?: (number | null)[], live?: LivePrice, auction?: AuctionSample[], tone: string }>()
const fillId = useId()
const plot = computed(() => {
  if (props.auction) {
    const { line, area, tail, time } = auctionPlot(props.auction, 30)
    if (tail) return { line: props.auction.length > 1 ? line : '', area, dot: tail.dot, label: '竞价涨幅 ' + percent(tail.price) + ' · ' + time }
    return
  }
  const live = props.live
  const prices = props.prices?.slice(0, live ? Math.floor(live.minute) + 1 : 241) ?? []
  if (live?.open && prices[0] == null) prices[0] = live.open
  const points: { minute: number, price: number, start: boolean }[] = []
  for (const [minute, price] of prices.entries()) {
    if (price == null || !Number.isFinite(price) || price <= 0) continue
    const previous = points[points.length - 1]
    points.push({ minute, price, start: !previous || previous.minute !== minute - 1 })
  }
  if (live) {
    const previous = points[points.length - 1]
    const connected = previous && previous.minute === Math.floor(live.minute) && live.minute > previous.minute
    points.push({ minute: live.minute, price: live.price, start: !connected })
  }
  const last = points[points.length - 1]
  if (!last) return
  // 首次启动可能只有今开和较晚的一段快照。横轴从第一段连续数据起算，保留中间的真实缺口。
  const first = points.findIndex(p => !p.start) - 1
  if (first < 0) return { label: '等待分时 · ' + last.price }
  const visible = points.slice(first)
  const values = visible.map(p => p.price)
  const low = Math.min(...values), high = Math.max(...values)
  const begin = visible[0].minute
  const x = (minute: number) => 2 + (minute - begin) * 236 / (last.minute - begin)
  const level = props.tone === 'up' ? 2 : props.tone === 'down' ? 28 : 15
  const y = (price: number) => high === low ? level : 2 + (high - price) / (high - low) * 26
  let line = '', area = '', dot = ''
  for (const [i, { minute, price, start }] of visible.entries()) {
    const left = x(minute).toFixed(2)
    const point = left + ' ' + y(price).toFixed(2)
    line += (start ? 'M' : 'L') + point
    area += (start ? 'M' + left + ' 30' : '') + 'L' + point
    if (i === visible.length - 1 || visible[i + 1].start) {
      if (start) line += 'l0 0'
      area += 'V30Z'
    }
    if (live && i === visible.length - 1) dot = 'M' + point + 'l0 0'
  }
  return { line, area, dot, label: '通达信分时简图' }
})
</script>

<template>
  <div class="spark" :class="tone" :title="auction && plot?.label">
    <svg v-if="plot?.line" viewBox="0 0 240 30" preserveAspectRatio="none" role="img" :aria-label="plot.label">
      <defs>
        <linearGradient :id="fillId" gradientUnits="userSpaceOnUse" x2="0" y2="30">
          <stop stop-color="currentColor" stop-opacity=".32" />
          <stop offset="1" stop-color="currentColor" stop-opacity=".025" />
        </linearGradient>
      </defs>
      <path :d="plot.area" :fill="'url(#' + fillId + ')'" />
      <path :d="plot.line" stroke="currentColor" fill="none" stroke-width="1.5"
        stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />
      <path v-if="plot.dot" :d="plot.dot" stroke="currentColor" stroke-width="3.5"
        stroke-linecap="round" vector-effect="non-scaling-stroke" />
    </svg>
    <span v-else :aria-label="plot?.label || '暂无分时数据'">{{ plot?.label || '—' }}</span>
  </div>
</template>

<style scoped>
.spark { min-width: 0; padding-left: 6px; text-align: center; }
.spark.up { color: #ff545f; }
.spark.down { color: #17d891; }
svg { display: block; width: 100%; height: 58px; }
span { color: var(--muted); font-size: 13px; }
</style>
