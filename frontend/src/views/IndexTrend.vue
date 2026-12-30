<script setup lang="ts">
import { computed, ref } from 'vue'
import Icon from '../Icon.vue'
import { indexes, signed, tone, tradingTime } from './market'

const props = defineProps<{ minute: number | null }>()
const selected = ref(0)
const index = computed(() => indexes[selected.value])
const stats = computed(() => {
  const { values, quote } = index.value
  return [
    { label: '今开', value: values[0] },
    { label: '最高', value: Math.max(...values) },
    { label: '最低', value: Math.min(...values) },
    { label: '昨收', value: 0 },
  ].map(({ label, value }) => ({ label, point: quote(value), color: value ? tone(value) : '' }))
})
const showAverage = ref(true)
const expanded = ref(false)
const hovered = ref<number | null>(null)
const cursor = computed(() => hovered.value ?? props.minute)
const xLabels = ['09:30', '10:30', '11:30 / 13:00', '14:00', '15:00']
const chart = ref<HTMLElement>()

function inspect(event: PointerEvent) {
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  hovered.value = Math.round(Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * 240)
}

async function expand() {
  if (document.fullscreenElement) await document.exitFullscreen()
  else await chart.value?.requestFullscreen()
}
</script>

<template>
  <section class="indices panel" aria-label="主要指数，选择查看模拟分时">
    <button v-for="(item, i) in indexes" :key="item.name" class="index" :aria-pressed="selected === i"
      @click="selected = i">
      <span class="index-name">{{ item.name }} <span class="points">{{ item.point.toFixed(2) }}</span></span>
      <strong :class="tone(item.change)">{{ signed(item.change) }}%</strong>
      <svg class="spark" :class="tone(item.change)" viewBox="0 0 240 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient :id="'spark-' + i" x2="0" y2="1">
            <stop stop-color="currentColor" stop-opacity=".24" />
            <stop offset="1" stop-color="currentColor" stop-opacity="0" />
          </linearGradient>
        </defs>
        <path :d="item.line + ' V100 H0 Z'" :fill="'url(#spark-' + i + ')'" />
        <path :d="item.line" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"
          vector-effect="non-scaling-stroke" fill="none" />
      </svg>
    </button>
  </section>

  <section ref="chart" class="trend panel" @fullscreenchange="expanded = !!chart?.matches(':fullscreen')">
    <div class="panel-head">
      <h2>{{ index.name }}</h2>
      <span class="kind">模拟分时</span>
      <div class="stats">
        <span v-for="stat in stats" :key="stat.label">{{ stat.label }} <b :class="stat.color">{{ stat.point }}</b></span>
      </div>
      <div class="legend">
        <span>指数</span>
        <button :aria-pressed="showAverage" title="显示或隐藏分时均线" @click="showAverage = !showAverage">均线</button>
      </div>
      <button v-if="chart?.requestFullscreen" class="icon-button expand" :title="expanded ? '退出全屏' : '全屏查看'"
        @click="expand"><Icon :name="expanded ? 'shrink' : 'expand'" :size="17" /></button>
    </div>

    <div class="plot" @pointermove="inspect" @pointerdown="inspect" @pointerleave="hovered = null">
      <div v-for="(level, i) in index.levels" :key="i" class="gridline" :class="{ zero: level === 0 }"
        :style="{ top: i * 25 + '%' }">
        <span>{{ index.quote(level) }}</span>
        <span :class="tone(level)">{{ signed(level) }}%</span>
      </div>
      <div class="times">
        <span v-for="label in xLabels" :key="label">{{ label }}</span>
      </div>
      <svg class="curve" viewBox="0 0 240 100" preserveAspectRatio="none" role="img"
        :aria-label="`${index.name}模拟分时，收盘 ${index.point} 点，涨跌幅 ${signed(index.change)}%`">
        <defs>
          <linearGradient id="area" x2="0" y2="1">
            <stop stop-color="var(--accent)" stop-opacity=".26" />
            <stop offset="1" stop-color="var(--accent)" stop-opacity=".008" />
          </linearGradient>
        </defs>
        <path :d="index.line + ' V100 H0 Z'" fill="url(#area)" />
        <path :d="index.line" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"
          vector-effect="non-scaling-stroke" />
        <path v-if="showAverage" :d="index.average" fill="none" stroke="var(--avg)" stroke-width="1.8"
          stroke-linejoin="round" vector-effect="non-scaling-stroke" />
      </svg>
      <i class="dot" :style="{ top: index.y(index.change) + '%' }"></i>
      <div v-if="cursor !== null" class="cursor" :style="{ left: cursor / 2.4 + '%' }">
        <i class="dot" :style="{ top: index.y(index.values[cursor]) + '%' }"></i>
        <div class="tip" :class="{ right: cursor > 120 }">
          <b>{{ tradingTime(cursor) }}</b>
          <div>指数 <strong>{{ index.quote(index.values[cursor]) }}</strong></div>
          <div v-if="showAverage">均线 <strong>{{ index.quote(index.means[cursor]) }}</strong></div>
          <div>涨跌幅 <strong :class="tone(index.values[cursor])">{{ signed(index.values[cursor]) }}%</strong></div>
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
.stats { display: flex; gap: 14px; font-size: 12px; color: var(--muted); border-left: 1px solid var(--grid); padding-left: 14px; }
.stats b { font-weight: 600; margin-left: 2px; }
@container (width < 750px) { .stats span:last-child { display: none; } }
@container (width < 650px) { .stats { display: none; } }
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
  .panel-head { gap: 7px; }
  .legend, .kind { font-size: 11px; }
  .legend { gap: 10px; }
  .kind { padding-left: 7px; }
  .plot { margin: 12px 17px 32px 62px; }
  .gridline, .times { font-size: 10px; }
  .gridline span:first-child { margin-left: -50px; }
  .gridline span:last-child { display: none; }
  .times { bottom: -27px; display: flex; justify-content: space-between; }
  .times span:nth-child(even) { display: none; }
  .tip { width: 112px; padding: 6px; font-size: 11px; }
}
</style>
