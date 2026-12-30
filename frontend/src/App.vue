<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref } from 'vue'
import { api, type StockSummary } from './api/client'
import Icon from './Icon.vue'
import StockBoard from './views/StockBoard.vue'
import SectorBoard from './views/SectorBoard.vue'
import TdxBoard from './views/TdxBoard.vue'
import { tradingTime } from './views/market'
import 'element-plus/es/components/message/style/css'

const FupanBoard = defineAsyncComponent(() => import('./views/FupanBoard.vue'))
const DataBoard = defineAsyncComponent(() => import('./views/DataBoard.vue'))
type TdxKind = 'ball' | 'dragon' | 'flow'
const embedRoutes: Record<string, TdxKind> = {
  '/tdx/ball': 'ball',
  '/tdx/dragon': 'dragon',
  '/tdx/flow': 'flow',
}
const embedKind = embedRoutes[location.pathname.replace(/\/+$/, '')]
const tdxKind = ref<TdxKind>(embedKind ?? 'ball')

const stocks = ref<StockSummary[]>([])
const loading = ref(false)
const failed = ref(false)
const updated = ref('')
const pages = {
  overview: '行情总览', watchlist: '自选股', sectors: '实时板块',
  notes: '复盘记录', data: '数据维护', tdx: '通达信关联',
}
type Page = keyof typeof pages
function currentPage(): Page {
  if (embedKind) return 'tdx'
  const key = location.hash.slice(1) as Page
  return Object.prototype.hasOwnProperty.call(pages, key) ? key : 'overview'
}
const page = ref<Page>(currentPage())
const inMarket = computed(() => page.value === 'overview' || page.value === 'watchlist')
const inSectors = computed(() => page.value === 'sectors')
const sectorBoard = ref<InstanceType<typeof SectorBoard>>()
const disconnected = computed(() => inSectors.value ? !!sectorBoard.value?.error : failed.value)
const connected = computed(() => inSectors.value ? sectorBoard.value?.updated : updated.value)
const sectorStatus = computed(() => {
  if (sectorBoard.value?.refreshing) return '正在刷新…'
  if (disconnected.value) return connected.value ? '上次数据' : '读取失败'
  if (sectorBoard.value?.unsaved) return '未保存'
  return connected.value ? '已保存' : '正在读取…'
})
const narrow = window.matchMedia('(max-width: 1000px)')
const collapsed = ref(narrow.matches)
const dark = ref(document.documentElement.dataset.theme === 'dark')
const now = ref(new Date())
const dateText = computed(() => {
  const date = now.value.toLocaleDateString('sv-SE')
  return date + '　' + now.value.toLocaleDateString('zh-CN', { weekday: 'long' })
})
const time = (value: Date) => value.toLocaleTimeString('zh-CN', { hour12: false })
let clock: number

async function refresh() {
  if (!inMarket.value || loading.value) return
  loading.value = true
  try {
    stocks.value = await api.listStocks()
    updated.value = time(new Date())
    failed.value = false
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function switchPage(next: Page) {
  location.hash = next
  if (narrow.matches) collapsed.value = true
}

function navigate() {
  page.value = currentPage()
  if (!inMarket.value) pause()
  else if (!updated.value) refresh()
  window.scrollTo(0, 0)
}

function resize() {
  collapsed.value = narrow.matches
}

function changeTheme() {
  dark.value = !dark.value
  document.documentElement.dataset.theme = dark.value ? 'dark' : 'light'
}

// 午休前后共享一个刻度。未操作时间轴时显示完整的模拟走势。
const ticks = ['09:30 开盘', '10:00', '10:30', '11:00', '11:30 – 13:00 午休', '13:30', '14:00', '14:30', '15:00 收盘']
const minute = ref<number | null>(null)
const playing = ref(false)
let playback: number

function pause() {
  window.clearInterval(playback)
  playing.value = false
}

function togglePlay() {
  if (playing.value) return pause()
  if (minute.value === null || minute.value === 240) minute.value = 0
  playing.value = true
  playback = window.setInterval(() => {
    minute.value = (minute.value ?? 0) + 1
    if (minute.value >= 240) pause()
  }, 150)
}

function seek(event: Event) {
  pause()
  minute.value = (event.target as HTMLInputElement).valueAsNumber
}

function resetPlayback() {
  pause()
  minute.value = null
}

onMounted(() => {
  if (embedKind) return
  if (inMarket.value) refresh()
  window.addEventListener('hashchange', navigate)
  clock = window.setInterval(() => { now.value = new Date() }, 1000)
  narrow.addEventListener('change', resize)
})
onUnmounted(() => {
  pause()
  window.removeEventListener('hashchange', navigate)
  window.clearInterval(clock)
  narrow.removeEventListener('change', resize)
})
</script>

<template>
  <main v-if="embedKind" class="embed-page">
    <TdxBoard :kind="embedKind" />
  </main>
  <div v-else class="shell" :class="{ collapsed, 'no-playback': !inMarket }" @keydown.esc="narrow.matches && (collapsed = true)">
    <button v-if="!collapsed" class="scrim" aria-label="收起菜单" @click="collapsed = true"></button>
    <aside id="sidebar">
      <div class="brand">
        <svg viewBox="0 0 40 38" width="28" height="27" aria-hidden="true">
          <path fill="#83bdff" d="M1 10 6 2h33l-5 8z" />
          <path fill="#497cff" d="M14 13h10L11 36H1z" />
          <path fill="#618fff" d="M27 13h6L20 36h-6z" />
        </svg>
        <strong class="nav-text">TESLA SYS</strong>
      </div>
      <nav aria-label="工作台">
        <button :aria-current="page === 'overview' ? 'page' : undefined" title="行情总览" @click="switchPage('overview')">
          <Icon name="overview" /><span class="nav-text">行情总览</span>
        </button>
        <button :aria-current="page === 'watchlist' ? 'page' : undefined" title="自选股" @click="switchPage('watchlist')">
          <Icon name="star" /><span class="nav-text">自选股</span>
        </button>
        <button :aria-current="inSectors ? 'page' : undefined" title="实时板块" @click="switchPage('sectors')">
          <Icon name="layers" /><span class="nav-text">实时板块</span>
        </button>
        <button :aria-current="page === 'notes' ? 'page' : undefined" title="复盘记录" @click="switchPage('notes')">
          <Icon name="calendar" /><span class="nav-text">复盘记录</span>
        </button>
        <button :aria-current="page === 'data' ? 'page' : undefined" title="数据维护" @click="switchPage('data')">
          <Icon name="folder" /><span class="nav-text">数据维护</span>
        </button>
        <button :aria-current="page === 'tdx' ? 'page' : undefined" title="通达信关联" @click="switchPage('tdx')">
          <Icon name="pulse" /><span class="nav-text">通达信关联</span>
        </button>
        <button disabled title="数据分析（规划中）">
          <Icon name="analysis" /><span class="nav-text">数据分析</span>
        </button>
      </nav>
      <div v-if="inMarket || inSectors" class="status" :class="{ failed: disconnected }">
        <i></i><span class="nav-text">{{ disconnected ? '连接异常' : connected ? '系统在线' : '正在连接' }}</span>
        <small class="nav-text">v0.1.0</small>
      </div>
    </aside>

    <header>
      <div class="bar">
        <button class="icon-button menu" :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
          :aria-expanded="!collapsed" aria-controls="sidebar" @click="collapsed = !collapsed">
          <Icon name="panel" :size="20" />
        </button>
        <h1>{{ pages[page] }}</h1>
        <span v-if="inMarket || inSectors" class="badge">{{ inSectors ? '通达信' : '模拟行情' }}</span>
        <span v-if="inSectors" class="sync-state" :class="{ offline: disconnected || sectorBoard?.unsaved }">
          <i></i>{{ sectorStatus }}
          <span v-if="connected">上次读取 {{ connected }}</span>
        </span>
        <div class="clock">
          <Icon name="calendar" :size="17" /><span>{{ dateText }}</span>
          <time>{{ time(now) }}</time>
        </div>
        <button v-if="inMarket" class="icon-button" :disabled="loading"
          :title="updated ? '刷新个股行情 · 上次更新 ' + updated : '刷新个股行情'" @click="refresh">
          <Icon name="refresh" :class="{ spinning: loading }" />
        </button>
        <button class="icon-button" :title="dark ? '切换浅色外观' : '切换深色外观'" @click="changeTheme">
          <Icon :name="dark ? 'sun' : 'moon'" />
        </button>
      </div>
    </header>

    <main>
      <div v-if="inMarket && failed" role="alert">
        {{ updated ? '刷新失败，个股行情仍显示 ' + updated + ' 的数据' : '无法加载个股行情，请检查本地服务' }}
        <button :disabled="loading" @click="refresh">重试</button>
      </div>
      <SectorBoard v-if="inSectors" ref="sectorBoard" />
      <FupanBoard v-else-if="page === 'notes'" class="management" />
      <DataBoard v-else-if="page === 'data'" class="management" />
      <TdxBoard v-else-if="page === 'tdx'" :kind="tdxKind" show-tabs @select-kind="tdxKind = $event" />
      <StockBoard v-else :stocks="stocks" :watch-only="page === 'watchlist'" :minute="minute" :loading="loading"
        @show-all="switchPage('overview')" />
    </main>

    <footer v-if="inMarket">
      <div class="bar">
        <button class="play" :aria-label="playing ? '暂停' : '播放模拟分时'" :title="playing ? '暂停' : '播放模拟分时'" @click="togglePlay">
          <Icon :name="playing ? 'pause' : 'play'" filled :size="16" />
        </button>
        <div class="position">
          <output for="session">{{ tradingTime(minute ?? 0) }}</output>
          <button v-if="minute !== null" title="重置分时进度" @click="resetPlayback">
            <Icon name="close" :size="14" />
          </button>
        </div>
        <div class="timeline">
          <input id="session" type="range" min="0" max="240" :value="minute ?? 0" aria-label="模拟分时进度"
            :aria-valuetext="tradingTime(minute ?? 0)" :style="{ '--fill': (minute ?? 0) / 2.4 + '%' }" @input="seek" />
          <div class="ticks">
            <span v-for="(tick, i) in ticks" :key="tick" :style="{ left: i * 12.5 + '%' }">{{ tick }}</span>
          </div>
        </div>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.shell {
  --rail: 76px;
  --bar: 44px;
  --foot: 44px;
  padding: 0 0 calc(var(--foot) + var(--gap)) var(--rail);
}
.scrim { display: none; }
.shell.no-playback { padding-bottom: var(--gap); }
.embed-page { margin: 0; padding: var(--gutter); }
.shell, .embed-page { --text-3: var(--muted); }
.management {
  --text-2: var(--body);
  --border: var(--line);
  --border-strong: var(--grid);
  --up-soft: rgba(212, 83, 94, .11);
  --down-soft: rgba(18, 161, 121, .11);
  gap: var(--gap);
}
.management :deep(.board-head h2) { font-size: 17px; }
.management :deep(:is(.panel, .stat, .total, .input, .btn.ghost, .btn.alt, .chip:not(.on), .mini:not(:hover))) {
  background: var(--surface);
}
.management :deep(:is(.panel-head, .s-item, .q-item, .job-log, .table th, .table tbody tr:hover)) {
  background: var(--subtle);
}
.management :deep(:is(.q-item:hover, .chip.on)) { background: var(--soft); }
.management :deep(:is(.btn.alt, .chip.on, .mini:not(:hover))) { color: var(--accent); }
.management :deep(:is(.job-log, .table th)) { color: var(--body); }
aside {
  position: fixed;
  z-index: 10;
  inset: 0 auto 0 0;
  width: var(--rail);
  display: flex;
  flex-direction: column;
  overflow: auto;
  background: #102039;
  color: #fff;
  padding: 0 6px;
}
.brand {
  display: grid;
  justify-items: center;
  gap: 3px;
  margin: 12px 0 10px;
}
.brand strong { font: 700 10px/1.3 "Segoe UI", sans-serif; letter-spacing: .5px; color: #dfedff; }
nav { display: grid; gap: 4px; }
nav button {
  flex-direction: column;
  height: 54px;
  gap: 4px;
  color: #c0cfe7;
  font-size: 12px;
  border-radius: 6px;
}
nav button:hover:enabled { background-color: #ffffff13; color: white; }
nav button[aria-current], nav button[aria-current]:hover:enabled {
  background-color: #2362df;
  color: white;
  font-weight: 600;
}
nav button:disabled { color: #8094b1; cursor: not-allowed; }
.status {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: auto;
  gap: 3px 5px;
  align-items: center;
  padding: 10px 0;
  border-top: 1px solid #ffffff20;
  color: #ccdaef;
  font-size: 11px;
}
.status i, .sync-state i { width: 6px; height: 6px; background: #10af88; border-radius: 50%; }
.status i { background: #3adcaf; }
.status small { width: 100%; color: #97abc9; font-size: 10px; text-align: center; }
.failed i, .offline i { background: var(--up); }
header, footer { background: var(--surface); z-index: 5; }
header { border-bottom: 1px solid var(--line); position: sticky; top: 0; }
.bar, main { padding: 0 var(--gutter); }
.bar { height: var(--bar); display: flex; align-items: center; gap: 6px; white-space: nowrap; }
.menu { margin-left: -3px; margin-right: 2px; }
.badge { color: var(--accent); background: var(--soft); padding: 2px 7px; border-radius: 4px; font-size: 12px; margin-left: 2px; }
.sync-state, .clock { color: var(--body); display: flex; align-items: center; gap: 7px; font-size: 12px; }
.sync-state { margin-left: 8px; }
.sync-state span { color: var(--muted); border-left: 1px solid var(--grid); padding-left: 10px; margin-left: 3px; }
.clock {
  margin-left: auto;
  padding-right: 12px;
  border-right: 1px solid var(--line);
  margin-right: 4px;
}
.clock time { color: var(--text); font-size: 14px; font-weight: 600; margin-left: 4px; }
.spinning { animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(1turn); } }
main { margin-top: var(--gap); }
[role="alert"] { color: var(--up); margin-bottom: var(--gap); }
[role="alert"] button { text-decoration: underline; margin-left: 10px; }
footer {
  position: fixed;
  inset: auto 0 0 var(--rail);
  border-top: 1px solid var(--line);
}
footer .bar { height: calc(var(--foot) - 1px); gap: 10px; }
.play { background: #2362df; border-radius: 50%; color: white; width: 27px; height: 27px; }
.play:hover { filter: brightness(1.12); }
.position { display: flex; align-items: center; width: 60px; gap: 2px; }
.position button { width: 20px; height: 22px; color: var(--muted); }
.position button:hover { color: var(--accent); background: var(--soft); }
output { color: var(--accent); font-weight: 650; font-size: 14px; }
.timeline { flex: 1; margin: 0 8px; }
input {
  display: block;
  margin: 0 -6px;
  width: calc(100% + 12px);
  height: 18px;
  appearance: none;
  background: linear-gradient(to right, var(--accent) var(--fill), var(--grid) var(--fill)) center / 100% 3px no-repeat;
  cursor: pointer;
  accent-color: var(--accent);
}
input::-webkit-slider-thumb {
  appearance: none;
  border-radius: 50%;
  width: 12px;
  height: 12px;
  border: 3px solid var(--accent);
  background-color: var(--surface);
}
.ticks { position: relative; height: 17px; color: var(--muted); font-size: 11px; }
.ticks span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.ticks span:first-child { transform: none; }
.ticks span:last-child { transform: translateX(-100%); }
.ticks span::before {
  content: '';
  position: absolute;
  top: -5px;
  left: 50%;
  width: 1px;
  height: 4px;
  background: var(--grid);
}
.ticks span:first-child::before, .ticks span:last-child::before { display: none; }
@media (min-width: 1001px) {
  .collapsed { --rail: 46px; }
  .collapsed .nav-text { display: none; }
  .collapsed nav button { height: 38px; }
  .collapsed .status { min-height: var(--foot); }
}
@media (max-width: 1000px) {
  .shell { --rail: 0px; }
  aside { width: 84px; }
  .collapsed aside { display: none; }
  .scrim { display: block; position: fixed; inset: 0; background: #07173266; z-index: 9; border-radius: 0; }
  .ticks span:nth-child(even) { display: none; }
}
@media (max-width: 760px) {
  .bar { gap: 3px; }
  .clock { border: none; margin-right: 0; padding-right: 5px; }
  .clock span, .clock svg, .sync-state span { display: none; }
  .clock time { font-size: 13px; }
  .badge { font-size: 11px; padding: 2px 6px; }
  footer .bar { gap: 6px; }
  .position { width: 55px; }
  .ticks { font-size: 10px; }
  .ticks span:not(:first-child, :nth-child(5), :last-child) { display: none; }
  output { font-size: 13px; }
}
@media (max-width: 480px) {
  .sync-state, .ticks span:nth-child(5) { display: none; }
}
@media (max-width: 350px) {
  .clock { display: none; }
  .badge { margin-right: auto; }
}
</style>
