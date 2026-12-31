<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import Icon from '../Icon.vue'
import { cacheStamp, cacheTime, marketPause, type CacheInfo } from '../api/client'
import { auctionPlot, sampleAuction, liveTail, points, percent, tone, tradingTime, type AuctionSample, type IndexDisplay } from './market'

const props = defineProps<{ indices: IndexDisplay & CacheInfo, minute: number | null }>()
function cacheLabel(symbol: string) {
  const stamp = cacheStamp(props.indices.as_of?.[symbol])
  return stamp ? '缓存 ' + cacheTime(stamp) : '暂无当日样本'
}
defineEmits<{ 'select-index': [index: number] }>()
const samples = shallowRef<Record<string, AuctionSample[]>>({})
watch(() => props.indices, (data, before) => {
  if (!data.auction || data.date !== before?.date || data.local_cache !== before?.local_cache) samples.value = {}
  if (!data.auction || data.stale) return
  samples.value = Object.fromEntries(data.cards.map(c => {
    const at = data.local_cache ? data.as_of?.[c.symbol] : data.updatedAt
    const series = data.local_cache && (!at || c.change_pct === null) ? []
      : sampleAuction(samples.value[c.symbol], at, c.change_pct)
    return [c.symbol, series]
  }))
}, { immediate: true })
const plots = computed(() => props.indices.cards.map(card => {
  if (props.indices.auction) {
    const plot = auctionPlot(samples.value[card.symbol])
    const tail = props.indices.stale || card.change_pct === null ? null : plot.tail
    return { ...card, ...plot, tail }
  }
  const minute = props.indices.stale || props.indices.local_cache ? null : props.indices.liveMinute
  const tail = liveTail(card.prices, minute, card.point, card.y, 100)
  return { ...card, tail, time: '', line: card.line + (tail?.line ?? ''), area: card.area + (tail?.area ?? '') }
}))
const index = computed(() => plots.value[props.indices.selected])
const stats = computed(() => {
  const { open, high, low, previous, change } = index.value
  return [
    { label: '今开', value: open },
    { label: '最高', value: high },
    { label: '最低', value: low },
    { label: '昨收', value: previous },
  ].map(({ label, value }) => ({ label, point: points(value), color: tone(change(value) ?? 0) }))
})
const showAverage = ref(true)
const expanded = ref(false)
const hovered = ref<number | null>(null)
const cursor = computed(() => {
  const x = hovered.value ?? props.minute
  if (x === null) return null
  if (props.indices.auction) {
    const series = samples.value[index.value.symbol]
    if (!series?.length) return null
    const point = series.reduce((a, b) => Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a)
    if (Math.abs(point.x - x) > .5) return null
    return { x: point.x, price: point.value, mean: null, change: point.value, time: point.time }
  }
  const price = index.value.prices[x]
  if (price == null) return null
  return { x, price, mean: index.value.means[x], change: index.value.change(price), time: tradingTime(x) }
})
const latest = computed(() => {
  const { last, prices, tail } = index.value
  if (tail || props.indices.auction) return tail
  return last === null ? null : { x: last, price: prices[last]! }
})
const empty = computed(() => {
  if (marketPause.value) return marketPause.value.reason
  if (props.indices.local_cache && props.indices.auction) return '本机缓存暂无该指数的竞价参考涨幅'
  if (props.indices.local_cache) return props.indices.as_of?.[index.value.symbol]
    ? '本机缓存暂无分时记录' : '本机缓存暂无该指数的当日样本'
  if (props.indices.stale && !props.indices.date) return '无法读取通达信指数，请检查客户端登录状态'
  if (!props.indices.date) return '正在读取通达信指数…'
  if (props.indices.auction) return '集合竞价中，等待通达信发布涨跌幅'
  return index.value.point === null ? '暂无该指数行情' : '暂无分钟数据'
})
const xLabels = ['09:30', '10:30', '11:30 / 13:00', '14:00', '15:00']
const chart = ref<HTMLElement>()

function inspect(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * 240
  hovered.value = props.indices.auction ? x : Math.round(x)
}

async function expand() {
  if (document.fullscreenElement) await document.exitFullscreen()
  else await chart.value?.requestFullscreen()
}
</script>

<template>
  <section class="indices panel" aria-label="通达信指数，选择查看分时">
    <button v-for="(item, i) in plots" :key="item.symbol" class="index" :aria-pressed="indices.selected === i"
      :title="item.name + ' · ' + item.symbol + (indices.local_cache ? ' · ' + cacheLabel(item.symbol) + ' · 非实时' : '')"
      @click="$emit('select-index', i)">
      <span class="index-name">{{ item.name }} <span class="points">{{ points(item.point) }}</span></span>
      <strong :class="tone(item.change_pct ?? 0)">{{ percent(item.change_pct) }}</strong>
      <svg class="spark" :class="tone(item.change_pct ?? 0)" viewBox="0 0 240 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient :id="'spark-' + i" x2="0" y2="1">
            <stop stop-color="currentColor" stop-opacity=".24" />
            <stop offset="1" stop-color="currentColor" stop-opacity="0" />
          </linearGradient>
        </defs>
        <path :d="item.area" :fill="'url(#spark-' + i + ')'" />
        <path :d="item.line" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"
          stroke-linecap="round" vector-effect="non-scaling-stroke" fill="none" />
        <path v-if="item.tail" :d="item.tail.dot" stroke="currentColor"
          stroke-width="4" stroke-linecap="round" vector-effect="non-scaling-stroke" />
      </svg>
    </button>
  </section>

  <section ref="chart" class="trend panel" @fullscreenchange="expanded = !!chart?.matches(':fullscreen')">
    <div class="panel-head">
      <h2 :title="indices.local_cache ? '本机通达信缓存' : indices.auction ? '集合竞价涨幅' : '优先通达信分时，缺失分钟使用该分钟内最后收到的实时报价'">{{ index.name }}</h2>
      <span v-if="marketPause" class="kind stale">行情已暂停</span>
      <span v-else-if="indices.local_cache" class="kind stale" role="status">
        {{ cacheLabel(index.symbol) }} · 非实时{{ indices.stale ? ' · 读取失败' : '' }}
      </span>
      <span v-else class="kind" :class="{ stale: indices.stale }" title="指数交易日">
        {{ indices.date }}{{ indices.stale ? (indices.date ? ' · 上次数据' : '读取失败') : '' }}
      </span>
      <div class="stats">
        <span v-for="stat in stats" :key="stat.label">{{ stat.label }} <b :class="stat.color">{{ stat.point }}</b></span>
      </div>
      <div class="legend">
        <span v-if="indices.auction">{{ indices.local_cache ? '竞价参考' : '竞价涨幅 ' + (index.time ?? '') }} {{ percent(index.tail?.price ?? null) }}</span>
        <span v-else>指数</span>
        <button v-if="!indices.auction" :aria-pressed="showAverage" title="开盘至该分钟已取得的指数点位算术平均，缺失分钟不计"
          @click="showAverage = !showAverage">点位均值</button>
      </div>
      <button v-if="chart?.requestFullscreen" class="icon-button expand" :title="expanded ? '退出全屏' : '全屏查看'"
        @click="expand"><Icon :name="expanded ? 'shrink' : 'expand'" :size="17" /></button>
    </div>

    <div class="plot" @pointermove="inspect" @pointerdown="inspect" @pointerleave="hovered = null">
      <div v-for="(level, i) in index.levels" :key="i" class="gridline" :class="{ zero: level === index.previous }"
        :style="{ top: i * 25 + '%' }">
        <span>{{ indices.auction ? percent(level) : points(level) }}</span>
        <span v-if="!indices.auction" :class="tone(index.change(level) ?? 0)">{{ percent(index.change(level)) }}</span>
      </div>
      <div class="times" :class="{ auction: indices.auction }">
        <span v-for="label in indices.auction ? ['09:15', '09:20', '09:25', '09:30'] : xLabels" :key="label">{{ label }}</span>
      </div>
      <svg class="curve" viewBox="0 0 240 100" preserveAspectRatio="none" role="img"
        :aria-label="`${index.name}分时，点位 ${points(index.point)}，涨跌幅 ${percent(index.change_pct)}`">
        <defs>
          <linearGradient id="area" x2="0" y2="1">
            <stop stop-color="var(--accent)" stop-opacity=".26" />
            <stop offset="1" stop-color="var(--accent)" stop-opacity=".008" />
          </linearGradient>
        </defs>
        <path :d="index.area" fill="url(#area)" />
        <path :d="index.line" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"
          stroke-linecap="round" vector-effect="non-scaling-stroke" />
        <path v-if="!indices.auction && showAverage" :d="index.average" fill="none" stroke="var(--avg)" stroke-width="1.8"
          stroke-linejoin="round" vector-effect="non-scaling-stroke" />
      </svg>
      <div v-if="!latest && !index.line" class="no-series" role="status">{{ empty }}</div>
      <i v-if="latest && !indices.local_cache" class="dot" :style="{ left: latest.x / 2.4 + '%', top: index.y(latest.price) + '%' }"></i>
      <div v-if="cursor" class="cursor" :style="{ left: cursor.x / 2.4 + '%' }">
        <i class="dot" :style="{ top: index.y(cursor.price) + '%' }"></i>
        <div class="tip" :class="{ right: cursor.x > 120 }">
          <b>{{ cursor.time }}</b>
          <div v-if="!indices.auction">指数 <strong>{{ points(cursor.price) }}</strong></div>
          <div v-if="!indices.auction && showAverage">均值 <strong>{{ points(cursor.mean) }}</strong></div>
          <div>涨跌幅 <strong :class="tone(cursor.change ?? 0)">{{ percent(cursor.change) }}</strong></div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.indices {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  overflow: hidden;
}
.index {
  position: relative;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  height: 70px;
  padding: 0 clamp(10px, 1vw, 18px);
  border-radius: 0;
  white-space: nowrap;
}
.index + .index { border-left: 1px solid var(--line); }
.index:focus-visible { outline-offset: -2px; }
.index:hover { background: var(--subtle); }
.index[aria-pressed="true"] {
  background: linear-gradient(to top, var(--soft), color-mix(in srgb, var(--soft) 35%, var(--surface)));
  box-shadow: inset 0 -2px var(--accent);
}
.index-name { font-weight: 600; font-size: 14px; }
.index strong { font: 650 clamp(20px, 1.6vw, 25px)/1.2 "Segoe UI", sans-serif; letter-spacing: -.4px; }
.points { font-size: 12px; font-weight: 500; margin-left: 6px; color: var(--body); }
.spark { position: absolute; width: 47%; height: 42%; right: 5%; bottom: 11%; }
.trend { display: flex; flex-direction: column; container-type: inline-size; }
.trend:fullscreen { border: none; border-radius: 0; padding: 3vh 2vw; }
.kind { color: var(--muted); font-size: 12px; }
.kind.stale { color: var(--avg); }
.trend .panel-head { justify-content: flex-start; flex-wrap: wrap; gap: 4px 10px; }
.no-series { position: absolute; inset: 0; display: grid; place-items: center; text-align: center; color: var(--muted); }
.stats { display: flex; gap: 14px; font-size: 12px; color: var(--muted); border-left: 1px solid var(--grid); padding-left: 14px; }
.stats b { font-weight: 600; margin-left: 2px; }
@container (width < 800px) { .stats span:last-child { display: none; } }
@container (width < 710px) { .stats { display: none; } }
.legend, .legend > * { display: flex; align-items: center; }
.legend { margin-left: auto; font-size: 12px; color: var(--body); gap: 12px; }
.legend > * { gap: 7px; }
.legend > *::before { content: ''; width: 17px; height: 3px; border-radius: 2px; background: var(--accent); }
.legend button { padding: 5px 0; }
.legend button::before { background: var(--avg); }
.legend button[aria-pressed="false"] { opacity: .5; text-decoration: line-through; }
.expand { margin-right: -8px; color: var(--muted); }
.plot {
  position: relative;
  margin: 14px calc(var(--pad) + 50px) 32px calc(var(--pad) + 58px);
  flex: 1;
  cursor: crosshair;
  touch-action: pan-y;
  user-select: none;
}
.plot > * { pointer-events: none; }
.gridline {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  position: absolute;
  height: 0;
  border-top: 1px dashed var(--grid);
  font-size: 12px;
  color: var(--muted);
}
.gridline.zero { border-color: var(--muted); }
.gridline span:first-child { margin-left: -58px; }
.gridline span:last-child { margin-right: -50px; text-align: right; }
.times {
  position: absolute;
  inset: auto 0 -26px;
  display: grid;
  grid-template-columns: .5fr 1fr 1fr 1fr .5fr;
  text-align: center;
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.times span:first-child { text-align: left; }
.times.auction { grid-template-columns: .5fr 1fr 1fr .5fr; }
.times span:last-child { text-align: right; }
.curve { width: 100%; height: 100%; position: absolute; overflow: visible; }
.dot {
  position: absolute;
  left: 100%;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--accent);
  border: 1.5px solid var(--surface);
  transform: translate(-50%, -50%);
  box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent) 16%, transparent);
}
.cursor { position: absolute; height: 100%; border-left: 1px dashed var(--accent); }
.tip {
  position: absolute;
  background: var(--surface);
  border-radius: 9px;
  border: 1px solid var(--line);
  box-shadow: 0 5px 20px #0c25611a;
  top: 8%;
  left: 14px;
  width: 146px;
  padding: 10px 12px;
  font-size: 12px;
  color: var(--body);
}
.tip div { margin-top: 4px; display: flex; justify-content: space-between; }
.tip.right { left: auto; right: 14px; }
@media (max-width: 1160px) {
  .spark { width: 41%; height: 37%; bottom: 12%; }
}
@media (max-width: 930px) {
  .indices {
    display: flex;
    overflow-x: auto;
    scrollbar-width: none;
    scroll-snap-type: x proximity;
  }
  .index { flex: 1 0 162px; scroll-snap-align: start; height: 62px; }
}
@media (max-width: 540px) {
  .trend .panel-head { gap: 4px 6px; }
  .legend, .kind { font-size: 11px; }
  .legend { gap: 10px; }
  .plot { margin: 12px 17px 32px 62px; }
  .gridline, .times { font-size: 10px; }
  .gridline span:first-child { margin-left: -50px; }
  .gridline span:last-child { display: none; }
  .times { bottom: -27px; display: flex; justify-content: space-between; }
  .times:not(.auction) span:nth-child(even) { display: none; }
  .tip { width: 112px; padding: 6px; font-size: 11px; }
}
</style>
