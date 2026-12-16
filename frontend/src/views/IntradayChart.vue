<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BigOrderMark, IntradayData } from '../api/client'

const props = withDefaults(
  defineProps<{
    data: IntradayData | null
    marks?: BigOrderMark[]
    minMoney?: number
    maxMoney?: number
    mode?: 'both' | 'buy' | 'sell'
  }>(),
  { marks: () => [], minMoney: 0, maxMoney: Number.POSITIVE_INFINITY, mode: 'both' },
)

const W = 1200
const padLeft = 62
const padRight = 62
const priceTop = 18
const priceBottom = 322
const volTop = 348
const volBottom = 424
const axisY = 448

const points = computed(() => props.data?.points ?? [])
const prevClose = computed(() => props.data?.prev_close ?? points.value[0]?.price ?? 0)
const hasVolume = computed(() => points.value.some((p) => (p.volume || 0) > 0))
const inRange = (money: number) => money > props.minMoney && money <= props.maxMoney

const visibleMarks = computed(() => props.marks.filter((m) => inRange(m.money)))

interface DrawMark {
  t: string
  price: number
  side: 'buy' | 'sell'
  size: number
}

// 「都显示」时同一分钟只画占优的一侧，圆圈大小按买卖差额；
// 单侧模式则只画该方向，圆圈大小按该笔金额。
const drawMarks = computed<DrawMark[]>(() => {
  const rows = visibleMarks.value
  if (props.mode !== 'both') {
    return rows
      .filter((row) => row.side === props.mode)
      .map((row) => ({ t: row.t, price: row.price, side: row.side, size: row.money }))
  }

  const buckets = new Map<string, { buy: number; sell: number; buyTop: BigOrderMark; sellTop: BigOrderMark }>()
  for (const row of rows) {
    const bucket = buckets.get(row.t) ?? { buy: 0, sell: 0, buyTop: row, sellTop: row }
    if (row.side === 'buy') {
      bucket.buy += row.money
      if (row.money > bucket.buyTop.money) bucket.buyTop = row
    } else {
      bucket.sell += row.money
      if (row.money > bucket.sellTop.money) bucket.sellTop = row
    }
    buckets.set(row.t, bucket)
  }

  const result: DrawMark[] = []
  for (const [t, bucket] of buckets) {
    const diff = bucket.buy - bucket.sell
    if (diff === 0) continue
    const winner = diff > 0 ? bucket.buyTop : bucket.sellTop
    result.push({
      t,
      price: winner.price,
      side: diff > 0 ? 'buy' : 'sell',
      size: Math.abs(diff),
    })
  }
  return result
})

const scaleMoney = computed(() => Math.max(...drawMarks.value.map((m) => m.size), 1))

function xOf(text: string): number {
  const [h, m] = text.split(':').map(Number)
  const total = h * 60 + m
  const morning = Math.min(Math.max(total - (9 * 60 + 30), 0), 120)
  const afternoon = Math.min(Math.max(total - 13 * 60, 0), 120)
  return padLeft + (Math.min(morning + afternoon, 240) / 240) * (W - padLeft - padRight)
}

const deviation = computed(() => {
  const base = prevClose.value
  if (!base) return 0
  let dev = 0
  for (const p of points.value) {
    dev = Math.max(dev, Math.abs(p.price - base))
    if (p.avg) dev = Math.max(dev, Math.abs(p.avg - base))
  }
  for (const m of drawMarks.value) dev = Math.max(dev, Math.abs(m.price - base))
  return dev || base * 0.01
})

const bounds = computed(() => {
  const base = prevClose.value
  const dev = deviation.value * 1.12
  return { min: base - dev, max: base + dev }
})

function yOf(price: number): number {
  const { min, max } = bounds.value
  const span = max - min || 1
  return priceBottom - ((price - min) / span) * (priceBottom - priceTop)
}

const gridLines = computed(() => {
  const base = prevClose.value
  const dev = deviation.value * 1.12
  return [-1, -0.5, 0, 0.5, 1].map((k) => {
    const price = base + dev * k
    const pct = base ? ((price - base) / base) * 100 : 0
    return {
      y: yOf(price),
      price: price.toFixed(2),
      pct: `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`,
      zero: k === 0,
    }
  })
})

const pricePath = computed(() =>
  points.value
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.t).toFixed(1)} ${yOf(p.price).toFixed(1)}`)
    .join(' '),
)

const avgPath = computed(() => {
  const valid = points.value.filter((p) => p.avg)
  return valid
    .map((p, i) => `${i === 0 ? 'M' : 'L'}${xOf(p.t).toFixed(1)} ${yOf(p.avg as number).toFixed(1)}`)
    .join(' ')
})

const volumeBars = computed(() => {
  if (!hasVolume.value) return []
  const list = points.value
  const maxVolume = Math.max(...list.map((p) => p.volume || 0), 1)
  const slot = (W - padLeft - padRight) / 240
  const width = Math.max(slot * 0.68, 1)
  return list.map((p, i) => {
    const height = Math.max(((p.volume || 0) / maxVolume) * (volBottom - volTop), 0.6)
    const prev = i > 0 ? list[i - 1].price : prevClose.value
    return { x: xOf(p.t) - width / 2, y: volBottom - height, width, height, up: p.price >= prev }
  })
})

const timeTicks = [
  { label: '09:30', at: '09:30' },
  { label: '10:30', at: '10:30' },
  { label: '11:30 / 13:00', at: '11:30' },
  { label: '14:00', at: '14:00' },
  { label: '15:00', at: '15:00' },
]

function radiusOf(money: number): number {
  // 大小差距拉开：最小单只有一个小点，最大单接近 19px 半径
  return 1.4 + Math.sqrt(money / scaleMoney.value) * 17.5
}

// ---- 鼠标悬停：十字线 + 该分钟数据 ----
const chartEl = ref<SVGSVGElement | null>(null)
const hoverIndex = ref(-1)

const hovered = computed(() => (hoverIndex.value >= 0 ? points.value[hoverIndex.value] : null))

const hoverMarks = computed(() => {
  const point = hovered.value
  if (!point) return null
  const rows = visibleMarks.value.filter((m) => m.t === point.t)
  const buy = rows.filter((row) => row.side === 'buy')
  const sell = rows.filter((row) => row.side === 'sell')
  return {
    buyCount: buy.length,
    buyMoney: buy.reduce((sum, row) => sum + row.money, 0),
    sellCount: sell.length,
    sellMoney: sell.reduce((sum, row) => sum + row.money, 0),
  }
})

function formatWan(value: number): string {
  if (value >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`
  return `${(value / 10_000).toFixed(0)}万`
}

function onMove(event: MouseEvent) {
  const svg = chartEl.value
  const list = points.value
  if (!svg || !list.length) return
  const rect = svg.getBoundingClientRect()
  const vx = ((event.clientX - rect.left) / rect.width) * W
  let best = 0
  let bestGap = Number.POSITIVE_INFINITY
  list.forEach((p, i) => {
    const gap = Math.abs(xOf(p.t) - vx)
    if (gap < bestGap) {
      bestGap = gap
      best = i
    }
  })
  hoverIndex.value = bestGap < 40 ? best : -1
}

function onLeave() {
  hoverIndex.value = -1
}

const hoverX = computed(() => (hovered.value ? xOf(hovered.value.t) : 0))
const hoverY = computed(() => (hovered.value ? yOf(hovered.value.price) : 0))
const hoverPct = computed(() => {
  const point = hovered.value
  const base = prevClose.value
  if (!point || !base) return ''
  const pct = ((point.price - base) / base) * 100
  return `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`
})
const tooltipLeft = computed(() => `${(hoverX.value / W) * 100}%`)
</script>

<template>
  <div class="intraday">
    <div class="intraday-head">
      <span class="stamp">{{ data?.date || '—' }}</span>
      <span class="legend"><i class="buy"></i>主买</span>
      <span class="legend"><i class="sell"></i>主卖</span>
      <span class="source">{{ data?.source === 'tq' ? '通达信 TQ' : '同花顺 Level2' }}</span>
    </div>

    <div class="chart-wrap">
      <svg
        ref="chartEl"
        class="chart"
        :viewBox="`0 0 ${W} 470`"
        role="img"
        aria-label="当日分时图"
        @mousemove="onMove"
        @mouseleave="onLeave"
      >
      <line
        v-for="line in gridLines"
        :key="`g-${line.price}`"
        class="grid-line"
        :class="{ zero: line.zero }"
        :x1="padLeft"
        :x2="W - padRight"
        :y1="line.y"
        :y2="line.y"
      />

      <text
        v-for="line in gridLines"
        :key="`pl-${line.price}`"
        class="axis-text"
        :x="padLeft - 10"
        :y="line.y + 4"
        text-anchor="end"
      >{{ line.price }}</text>
      <text
        v-for="line in gridLines"
        :key="`pr-${line.price}`"
        class="axis-text"
        :x="W - padRight + 10"
        :y="line.y + 4"
        text-anchor="start"
      >{{ line.pct }}</text>

      <path v-if="avgPath" class="avg-line" :d="avgPath" />
      <path v-if="pricePath" class="price-line" :d="pricePath" />

      <circle
        v-for="(mark, i) in drawMarks"
        :key="`m-${i}`"
        :class="['mark', mark.side]"
        :cx="xOf(mark.t)"
        :cy="yOf(mark.price)"
        :r="radiusOf(mark.size)"
      >
        <title>{{ mark.side === 'buy' ? '主买占优' : '主卖占优' }} {{ formatWan(mark.size) }} · {{ mark.t }}</title>
      </circle>

      <g v-if="hasVolume">
        <rect
          v-for="(bar, i) in volumeBars"
          :key="`v-${i}`"
          :class="['vol', bar.up ? 'up' : 'down']"
          :x="bar.x"
          :y="bar.y"
          :width="bar.width"
          :height="bar.height"
        />
      </g>

      <g v-if="hovered" class="crosshair">
        <line :x1="hoverX" :x2="hoverX" :y1="priceTop" :y2="volBottom + 6" />
        <line :x1="padLeft" :x2="W - padRight" :y1="hoverY" :y2="hoverY" />
        <circle :cx="hoverX" :cy="hoverY" r="4.2" />
      </g>

      <line class="axis-line" :x1="padLeft" :x2="W - padRight" :y1="volBottom + 6" :y2="volBottom + 6" />
      <text
        v-for="tick in timeTicks"
        :key="tick.label"
        class="axis-text"
        :x="xOf(tick.at)"
        :y="axisY"
        :text-anchor="tick.label === '09:30' ? 'start' : tick.label === '15:00' ? 'end' : 'middle'"
      >{{ tick.label }}</text>
      </svg>

      <div v-if="hovered" class="tooltip" :style="{ left: tooltipLeft }">
        <div class="tt-time">{{ hovered.t }}</div>
        <div class="tt-row"><span>价格</span><b>{{ hovered.price.toFixed(2) }}</b></div>
        <div class="tt-row"><span>涨跌</span><b :class="hoverPct.startsWith('-') ? 'dn' : 'up'">{{ hoverPct }}</b></div>
        <div v-if="hovered.avg" class="tt-row"><span>均价</span><b>{{ hovered.avg.toFixed(2) }}</b></div>
        <div v-if="hasVolume" class="tt-row">
          <span>成交量</span><b>{{ Math.round((hovered.volume || 0) / 100).toLocaleString() }}手</b>
        </div>
        <template v-if="hoverMarks && (hoverMarks.buyCount || hoverMarks.sellCount)">
          <div class="tt-marks">
            <div v-if="hoverMarks.buyCount" class="tt-mark buy">
              主买 {{ hoverMarks.buyCount }}笔 · {{ formatWan(hoverMarks.buyMoney) }}
            </div>
            <div v-if="hoverMarks.sellCount" class="tt-mark sell">
              主卖 {{ hoverMarks.sellCount }}笔 · {{ formatWan(hoverMarks.sellMoney) }}
            </div>
          </div>
        </template>
      </div>
    </div>

    <div v-if="!points.length" class="empty">暂无当日分时数据</div>
  </div>
</template>

<style scoped>
.intraday {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 14px 18px 6px;
  border: 1px solid rgba(137, 211, 181, 0.16);
  border-radius: 18px;
  background: radial-gradient(circle at 50% 38%, #223039 0, #131c24 62%, #0c1318 100%);
}

.intraday-head {
  display: flex;
  align-items: center;
  gap: 14px;
  color: #8aa0ae;
  font-size: 11px;
}

.stamp {
  margin-right: auto;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  letter-spacing: 0.06em;
}

.legend {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.legend i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.legend .buy {
  background: rgba(255, 48, 40, 0.75);
  box-shadow: 0 0 8px rgba(255, 48, 40, 0.55);
}

.legend .sell {
  background: rgba(0, 176, 30, 0.8);
  box-shadow: 0 0 8px rgba(0, 176, 30, 0.55);
}

.source {
  color: #6f8492;
}

.chart {
  display: block;
  width: 100%;
  height: auto;
}

.grid-line {
  stroke: rgba(140, 170, 190, 0.16);
  stroke-width: 1;
  stroke-dasharray: 4 6;
}

.grid-line.zero {
  stroke: rgba(70, 140, 220, 0.6);
  stroke-dasharray: none;
  stroke-width: 1.2;
}

.axis-text {
  fill: #8aa0ae;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 13px;
}

.price-line {
  fill: none;
  stroke: #eef4fa;
  stroke-width: 1.8;
  stroke-linejoin: round;
}

.avg-line {
  fill: none;
  stroke: #e8c65a;
  stroke-width: 1.5;
}

.mark {
  stroke: rgba(255, 255, 255, 0.45);
  stroke-width: 0.8;
}

.mark.buy {
  fill: rgba(255, 48, 40, 0.55);
}

.mark.sell {
  fill: rgba(0, 176, 30, 0.6);
}

.crosshair line {
  stroke: rgba(200, 220, 235, 0.45);
  stroke-width: 1;
  stroke-dasharray: 3 4;
}

.crosshair circle {
  fill: #fff;
  stroke: #e5544b;
  stroke-width: 1.4;
}

.chart-wrap {
  position: relative;
}

.tooltip {
  position: absolute;
  top: 8px;
  z-index: 3;
  min-width: 118px;
  padding: 8px 10px;
  border: 1px solid rgba(120, 160, 185, 0.28);
  border-radius: 8px;
  background: rgba(12, 20, 27, 0.94);
  color: #d6e3ee;
  font-size: 11px;
  line-height: 1.7;
  transform: translateX(-50%);
  pointer-events: none;
  box-shadow: 0 10px 24px -12px rgba(0, 0, 0, 0.8);
}

.tt-time {
  margin-bottom: 3px;
  color: #8aa0ae;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
}

.tt-row {
  display: flex;
  justify-content: space-between;
  gap: 14px;
}

.tt-row span {
  color: #8aa0ae;
}

.tt-row b.up {
  color: #ff6b5e;
}

.tt-row b.dn {
  color: #2ecb8b;
}

.tt-marks {
  margin-top: 5px;
  padding-top: 5px;
  border-top: 1px solid rgba(120, 160, 185, 0.2);
}

.tt-mark.buy {
  color: #ff6a5e;
}

.tt-mark.sell {
  color: #35c04a;
}

.vol.up {
  fill: #e5544b;
  opacity: 0.85;
}

.vol.down {
  fill: #1fa76a;
  opacity: 0.85;
}

.axis-line {
  stroke: rgba(140, 170, 190, 0.2);
}

.empty {
  padding: 10px 0 14px;
  color: #7e94a2;
  font-size: 12px;
  text-align: center;
}
</style>
