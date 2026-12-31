<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api } from '../api/client'
import type { BigOrderData, IntradayData, TdxMeta } from '../api/client'
import IntradayChart from './IntradayChart.vue'

type TdxKind = 'ball' | 'dragon' | 'flow'

const props = withDefaults(defineProps<{ kind: TdxKind; showTabs?: boolean }>(), { showTabs: false })
const emit = defineEmits<{ selectKind: [kind: TdxKind] }>()

const tdxTabs: { kind: TdxKind; label: string }[] = [
  { kind: 'ball', label: '大红球' },
  { kind: 'dragon', label: '龙虎榜' },
  { kind: 'flow', label: '资金流向' },
]

const tdxCode = ref('')
const tdxName = ref('')
// 通达信窗口里正在看的品种，由本地后端读取窗口标题得到
const liveCode = ref('')
const liveName = ref('')
const liveAvailable = ref(false)
let pollTimer: number | undefined
let orderTimer: number | undefined
let polling = false
const ready = ref(false)
const loadingCode = ref('')

const isPlaceholder = (value: string) => !value || value === 'xxxxxx' || value === 'STOCKNAME'

const shownName = computed(() => liveName.value || tdxName.value)
const shownCode = computed(() => liveCode.value || tdxCode.value)

// 大红球：分时曲线 + 主力大单
const intraday = ref<IntradayData | null>(null)
const bigOrders = ref<BigOrderData | null>(null)
const stockMeta = ref<TdxMeta | null>(null)
const activeSegment = ref(0)
const sideMode = ref<'both' | 'buy' | 'sell'>('both')
const sideModes: { label: string; value: 'both' | 'buy' | 'sell' }[] = [
  { label: '都显示', value: 'both' },
  { label: '只显示主买', value: 'buy' },
  { label: '只显示主卖', value: 'sell' },
]

interface MoneySegment {
  label: string
  min: number
  max: number
}

const smallCapSegments: MoneySegment[] = [
  { label: '全部', min: 0, max: Number.POSITIVE_INFINITY },
  { label: '100-300万', min: 1_000_000, max: 3_000_000 },
  { label: '300-500万', min: 3_000_000, max: 5_000_000 },
  { label: '500-1000万', min: 5_000_000, max: 10_000_000 },
  { label: '1000-3000万', min: 10_000_000, max: 30_000_000 },
  { label: '>3000万', min: 30_000_000, max: Number.POSITIVE_INFINITY },
]

// 金额分段固定，不随流通市值变化
const moneySegments = computed<MoneySegment[]>(() => smallCapSegments)

const volumeSegments: MoneySegment[] = [
  { label: '>6000手', min: 6000, max: Number.POSITIVE_INFINITY },
  { label: '3000-6000手', min: 3000, max: 6000 },
  { label: '1000-3000手', min: 1000, max: 3000 },
  { label: '500-1000手', min: 500, max: 1000 },
]

const segment = computed(() => moneySegments.value[activeSegment.value] ?? moneySegments.value[0])

function formatCap(value: number | null): string {
  if (value === null || Number.isNaN(value)) return '—'
  if (value >= 10000) return `${(value / 10000).toFixed(2)}万亿`
  return `${value.toFixed(2)}亿`
}

function formatMoney(value: number): string {
  if (!value) return '0'
  if (Math.abs(value) >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`
  return `${(value / 10_000).toFixed(0)}万`
}

function buildStats(rows: BigOrderData['marks'], key: 'money' | 'lots', groups: MoneySegment[]) {
  return groups.map((group) => {
    const inGroup = rows.filter((row) => row[key] > group.min && row[key] <= group.max)
    const buy = inGroup.filter((row) => row.side === 'buy')
    const sell = inGroup.filter((row) => row.side === 'sell')
    const buyMoney = buy.reduce((sum, row) => sum + row.money, 0)
    const sellMoney = sell.reduce((sum, row) => sum + row.money, 0)
    return {
      label: group.label,
      buyCount: buy.length,
      sellCount: sell.length,
      net: buyMoney - sellMoney,
    }
  })
}

const moneyStats = computed(() => buildStats(bigOrders.value?.marks || [], 'money', moneySegments.value.slice(1)))
const volumeStats = computed(() => buildStats(bigOrders.value?.marks || [], 'lots', volumeSegments))

const detailRows = computed(() => {
  const rows = (bigOrders.value?.marks || []).filter(
    (row) => row.money > segment.value.min && row.money <= segment.value.max,
  )
  return [...rows].sort((a, b) => b.time.localeCompare(a.time)).slice(0, 300)
})

async function loadIntraday(code: string) {
  if (document.hidden || props.kind !== 'ball' || (code && loadingCode.value === code)) return
  loadingCode.value = code
  if (!code) {
    intraday.value = null
    return
  }
  try {
    const data = await api.tdxIntraday(code)
    if (shownCode.value === code) intraday.value = data
  } catch {
    if (shownCode.value === code) intraday.value = null
  } finally {
    if (loadingCode.value === code) loadingCode.value = ''
  }
}

async function loadBigOrders(code: string) {
  if (!code) {
    bigOrders.value = null
    return
  }
  try {
    bigOrders.value = await api.tdxBigOrders(code)
  } catch {
    bigOrders.value = null
  }
}

async function loadMeta(code: string) {
  if (!code) {
    stockMeta.value = null
    return
  }
  try {
    stockMeta.value = await api.tdxMeta(code)
  } catch {
    stockMeta.value = null
  }
}

function parseTdxArgs() {
  let href = window.location.href
  try {
    href = decodeURI(href)
  } catch {
    // 地址无法解码时按原样解析
  }
  const parts = href.split('##')
  const first = (parts[1] ?? '').trim()
  const second = (parts[3] ?? '').trim()
  tdxCode.value = isPlaceholder(first) ? '' : first
  tdxName.value = isPlaceholder(second) ? '' : second
}

// 通达信切换股票时不会主动通知页面，改为轮询本地后端，
// 由后端读取通达信窗口标题里的当前品种，页面原地更新、不重载。
async function pollCurrent() {
  if (document.hidden || polling) return
  polling = true
  try {
    const data = await api.tdxCurrent()
    liveAvailable.value = Boolean(data.available)
    liveCode.value = data.code || ''
    liveName.value = data.name || ''
  } catch {
    liveAvailable.value = false
    liveCode.value = ''
    liveName.value = ''
  } finally {
    polling = false
    ready.value = !document.hidden
  }
}

function visibilityChanged() {
  if (document.hidden) ready.value = false
  else void pollCurrent()
}

onMounted(() => {
  parseTdxArgs()
  // 通达信若只改地址片段，这里也能原地更新，不必等整页刷新
  window.addEventListener('hashchange', parseTdxArgs)
  window.addEventListener('popstate', parseTdxArgs)
  document.addEventListener('visibilitychange', visibilityChanged)
  void pollCurrent()
  // 当前股票：每秒扫描一次
  pollTimer = window.setInterval(() => void pollCurrent(), 1000)
  // 大红球大单：每 3 秒刷新一次（圆圈与明细表同源，一起更新）
  orderTimer = window.setInterval(() => {
    if (ready.value && !document.hidden && props.kind === 'ball') void loadBigOrders(shownCode.value)
  }, 3_000)
  // 只在切股或首次进入大红球时查询分时，同一股票通过按钮手动刷新。
  watch(
    [shownCode, () => props.kind, ready],
    ([code, kind, visible]) => {
      if (!visible || document.hidden) return
      if (stockMeta.value?.code !== code) {
        activeSegment.value = 0
        void loadMeta(code)
      }
      if (kind !== 'ball') return
      if (intraday.value?.code !== code) void loadIntraday(code)
      void loadBigOrders(code)
    },
    { immediate: true },
  )
})

onUnmounted(() => {
  if (pollTimer !== undefined) window.clearInterval(pollTimer)
  if (orderTimer !== undefined) window.clearInterval(orderTimer)
  pollTimer = undefined
  orderTimer = undefined
  window.removeEventListener('hashchange', parseTdxArgs)
  window.removeEventListener('popstate', parseTdxArgs)
  document.removeEventListener('visibilitychange', visibilityChanged)
})
</script>

<template>
  <section class="tdx-board">
    <div class="board-toolbar">
      <div v-if="showTabs" class="tdx-tabs" role="tablist" aria-label="通达信关联页面">
        <button
          v-for="tab in tdxTabs"
          :key="tab.kind"
          type="button"
          role="tab"
          class="tdx-tab"
          :class="{ active: kind === tab.kind }"
          :aria-selected="kind === tab.kind"
          @click="emit('selectKind', tab.kind)"
        >{{ tab.label }}</button>
      </div>
      <div v-else></div>

      <div class="current-stock" aria-live="polite">
        <strong v-if="shownCode">{{ shownCode }}</strong>
        <span v-if="shownName">{{ shownName }}</span>
        <em v-if="stockMeta">自由流通市值 {{ formatCap(stockMeta.free_cap) }}</em>
        <span v-if="!shownCode && !shownName">—</span>
      </div>

      <div class="connection-status" :class="{ online: liveAvailable }">
        <i></i>
        <span>{{ liveAvailable ? '通达信已启动 · 关联正常' : '通达信未启动 · 未关联' }}</span>
      </div>
    </div>

    <div v-if="kind === 'ball'" class="ball-view">
      <div class="money-bar">
        <span class="money-label">金额区间</span>
        <button
          v-for="(option, index) in moneySegments"
          :key="option.label"
          type="button"
          class="money-chip"
          :class="{ active: activeSegment === index }"
          @click="activeSegment = index"
        >{{ option.label }}</button>
        <span class="bar-divider"></span>
        <span class="money-label">显示</span>
        <button
          v-for="item in sideModes"
          :key="item.value"
          type="button"
          class="money-chip"
          :class="{ active: sideMode === item.value }"
          @click="sideMode = item.value"
        >{{ item.label }}</button>
        <button class="money-chip" :disabled="!shownCode || !!loadingCode" @click="loadIntraday(shownCode)">
          {{ loadingCode ? '刷新中…' : '刷新分时' }}
        </button>
        <span class="money-sum">
          <span class="sum-item buy">主买 {{ bigOrders?.mainbuy || '—' }}</span>
          <span class="sum-item sell">主卖 {{ bigOrders?.mainsell || '—' }}</span>
        </span>
      </div>

      <IntradayChart
        :data="intraday"
        :marks="bigOrders?.marks || []"
        :min-money="segment.min"
        :max-money="segment.max"
        :mode="sideMode"
      />

      <div class="stat-grid">
        <table class="stat-table">
          <thead>
            <tr><th>成交额</th><th>买单</th><th>卖单</th><th>净额</th></tr>
          </thead>
          <tbody>
            <tr
              v-for="row in moneyStats"
              :key="row.label"
              :class="{ picked: segment.label === row.label }"
            >
              <td>{{ row.label }}</td>
              <td class="buy">{{ row.buyCount }}笔</td>
              <td class="sell">{{ row.sellCount }}笔</td>
              <td :class="row.net >= 0 ? 'buy' : 'sell'">{{ formatMoney(row.net) }}</td>
            </tr>
          </tbody>
        </table>

        <table class="stat-table">
          <thead>
            <tr><th>成交量</th><th>买单</th><th>卖单</th><th>净额</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in volumeStats" :key="row.label">
              <td>{{ row.label }}</td>
              <td class="buy">{{ row.buyCount }}笔</td>
              <td class="sell">{{ row.sellCount }}笔</td>
              <td :class="row.net >= 0 ? 'buy' : 'sell'">{{ formatMoney(row.net) }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="detail">
        <div class="detail-head">
          <span>大单明细 · {{ segment.label }}</span>
          <small>共 {{ detailRows.length }} 笔（最多显示 300 笔）</small>
        </div>
        <div class="detail-scroll">
          <table class="detail-table">
            <thead>
              <tr><th>成交时间</th><th>大单性质</th><th>成交量</th><th>金额</th><th>价格</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, i) in detailRows" :key="`${row.time}-${i}`">
                <td>{{ row.time }}</td>
                <td :class="row.side">{{ row.nature }}</td>
                <td>{{ row.lots }}手</td>
                <td>{{ (row.money / 10000).toFixed(0) }}万</td>
                <td>{{ row.price.toFixed(2) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div v-else-if="kind === 'dragon'" class="workspace-grid">
      <div class="visual-card radar-card">
        <div class="card-label">LIST RADAR</div>
        <div class="radar">
          <i class="radar-ring r1"></i><i class="radar-ring r2"></i><i class="radar-ring r3"></i>
          <i class="radar-axis x"></i><i class="radar-axis y"></i>
          <i class="radar-sweep"></i>
          <b class="blip b1"></b><b class="blip b2"></b><b class="blip b3"></b><b class="blip b4"></b>
          <span class="radar-center">龙虎</span>
        </div>
      </div>
    </div>

    <div v-else class="workspace-grid flow-layout">
      <div class="visual-card flow-card">
        <div class="card-label">CAPITAL STREAM</div>
        <div class="flow-scene">
          <div class="flow-node source"><small>资金入口</small><strong>IN</strong></div>
          <svg viewBox="0 0 600 180" preserveAspectRatio="none" aria-hidden="true">
            <path class="flow-base" d="M20 90 C150 20 250 160 370 80 S510 40 580 90" />
            <path class="flow-line flow-in" d="M20 90 C150 20 250 160 370 80 S510 40 580 90" />
            <path class="flow-base" d="M20 120 C160 170 260 35 390 115 S510 145 580 90" />
            <path class="flow-line flow-out" d="M20 120 C160 170 260 35 390 115 S510 145 580 90" />
          </svg>
          <div class="flow-node target"><small>市场板块</small><strong>OUT</strong></div>
        </div>
        <div class="flow-legend"><span><i class="in"></i>流入通道</span><span><i class="out"></i>流出通道</span></div>
      </div>
    </div>

    <footer class="board-note">当前页面仅展示布局与动效，不包含模拟行情或交易信号。</footer>
  </section>
</template>

<style scoped>
.tdx-board { display: flex; flex-direction: column; gap: 18px; color: var(--text); }
.board-toolbar { display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 16px; min-height: 42px; }
.tdx-tabs { display: flex; justify-self: start; gap: 5px; padding: 5px; border: 1px solid rgba(255,255,255,.72); border-radius: 14px; background: rgba(237,247,243,.76); }
.tdx-tab { min-width: 82px; padding: 8px 16px; border: 0; border-radius: 10px; background: transparent; color: #688578; font-size: 13px; cursor: pointer; transition: color .2s, background .2s, box-shadow .2s; }
.tdx-tab:hover { color: #287b55; background: rgba(255,255,255,.55); }
.tdx-tab.active { color: #216c4b; background: #fff; box-shadow: 0 4px 12px rgba(40,100,74,.1); font-weight: 600; }
.current-stock { display: flex; align-items: baseline; justify-content: center; gap: 12px; min-width: 180px; color: #173f31; font-size: 24px; font-weight: 700; letter-spacing: .04em; line-height: 1.2; }
.current-stock strong { font-family: ui-monospace, 'Cascadia Mono', monospace; font-size: 26px; letter-spacing: .08em; }
.current-stock em { color: #4f7a68; font-size: 13px; font-style: normal; font-weight: 500; letter-spacing: .02em; }
.connection-status { display: inline-flex; align-items: center; justify-self: end; gap: 8px; padding: 8px 12px; border: 1px solid rgba(113,133,125,.2); border-radius: 11px; color: #7b8983; background: rgba(255,255,255,.42); font-size: 12px; white-space: nowrap; }
.connection-status i { width: 8px; height: 8px; border-radius: 50%; background: #a7b0ac; }
.connection-status.online { border-color: rgba(47,174,116,.25); color: #287b55; background: rgba(239,250,244,.72); }
.connection-status.online i { background: #35bd78; box-shadow: 0 0 0 4px rgba(53,189,120,.14), 0 0 10px rgba(53,189,120,.5); }
.workspace-grid { display: grid; grid-template-columns: minmax(0, 1fr); min-height: 440px; }
.visual-card { border: 1px solid rgba(255,255,255,.66); border-radius: 20px; background: linear-gradient(150deg, rgba(238,249,244,.96), rgba(215,234,227,.9)); box-shadow: 0 18px 36px -28px rgba(23,76,56,.45); }
.visual-card { position: relative; display: flex; flex-direction: column; min-width: 0; padding: 20px; overflow: hidden; }
.card-label { position: relative; z-index: 2; color: #618777; font-size: 10px; font-weight: 700; letter-spacing: .18em; }

.orb-card { background: radial-gradient(circle at 50% 48%, #294b47 0, #173630 45%, #102923 100%); }
.orb-card .card-label { color: #8db7a7; }
.orb-scene { position: relative; display: grid; flex: 1; place-items: center; min-height: 330px; }
.red-orb { position: relative; z-index: 3; display: flex; align-items: center; justify-content: center; flex-direction: column; width: 142px; height: 142px; border-radius: 50%; color: #fff1ee; background: radial-gradient(circle at 34% 28%, #ff9d8d 0, #ef5948 25%, #c72f2c 60%, #7c151b 100%); box-shadow: inset -15px -18px 28px rgba(63,0,8,.42), 0 0 30px rgba(240,75,63,.4), 0 0 90px rgba(240,75,63,.2); animation: orb-breathe 3s ease-in-out infinite; }
.red-orb::after { content: ''; position: absolute; inset: 12px; border: 1px solid rgba(255,255,255,.22); border-radius: 50%; }
.red-orb span { font-size: 27px; font-weight: 800; letter-spacing: .12em; }
.red-orb small { margin-top: 5px; font-size: 11px; opacity: .75; }
.orbit { position: absolute; border: 1px solid rgba(126,211,178,.23); border-radius: 50%; animation: orbit-spin 14s linear infinite; }
.orbit-one { width: 220px; height: 220px; border-top-color: #ef7163; }
.orbit-two { width: 290px; height: 180px; transform: rotate(35deg); animation-duration: 19s; animation-direction: reverse; }
.orbit-three { width: 340px; height: 340px; border-style: dashed; animation-duration: 30s; }
.satellite { position: absolute; z-index: 4; width: 8px; height: 8px; border-radius: 50%; background: #70e0ad; box-shadow: 0 0 12px #70e0ad; }
.satellite-one { animation: satellite-one 7s ease-in-out infinite; }
.satellite-two { animation: satellite-two 9s ease-in-out infinite; }
.satellite-three { animation: satellite-three 11s ease-in-out infinite; }
.scan-line { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border: 1px solid rgba(137,211,181,.15); border-radius: 12px; color: #9bc4b5; background: rgba(0,0,0,.12); font-size: 11px; }
.scan-line i { width: 34px; height: 3px; border-radius: 3px; background: #65d8a2; animation: scan 1.6s ease-in-out infinite; }
.scan-line b { margin-left: auto; color: #648d7d; font-size: 9px; letter-spacing: .12em; }

.radar-card { align-items: center; background: radial-gradient(circle at 50% 52%, #224940, #102c28 72%); }
.radar-card .card-label { align-self: flex-start; color: #8db7a7; }
.radar { position: relative; width: 310px; max-width: 80%; aspect-ratio: 1; margin: auto; border: 1px solid rgba(95,208,158,.3); border-radius: 50%; background: radial-gradient(circle, rgba(70,202,139,.08), transparent 68%); overflow: hidden; }
.radar-ring { position: absolute; inset: 16.66%; border: 1px solid rgba(95,208,158,.22); border-radius: 50%; }
.radar-ring.r2 { inset: 33.33%; } .radar-ring.r3 { inset: 45%; }
.radar-axis { position: absolute; background: rgba(95,208,158,.16); }
.radar-axis.x { top: 50%; left: 0; width: 100%; height: 1px; } .radar-axis.y { top: 0; left: 50%; width: 1px; height: 100%; }
.radar-sweep { position: absolute; inset: 0; border-radius: 50%; background: conic-gradient(from 0deg, transparent 0 78%, rgba(76,224,156,.06) 84%, rgba(76,224,156,.55) 100%); animation: radar-spin 4s linear infinite; }
.radar-center { position: absolute; top: 50%; left: 50%; z-index: 2; padding: 8px 10px; border-radius: 9px; color: #bcf4d7; background: #173c33; font-size: 12px; transform: translate(-50%,-50%); }
.blip { position: absolute; width: 7px; height: 7px; border-radius: 50%; background: #f5c867; box-shadow: 0 0 12px #f5c867; animation: blip 2s ease-in-out infinite; }
.b1 { top: 24%; left: 60%; } .b2 { top: 63%; left: 25%; animation-delay: .5s; } .b3 { top: 72%; left: 70%; animation-delay: 1s; } .b4 { top: 34%; left: 30%; animation-delay: 1.4s; }
.flow-scene { position: relative; display: flex; flex: 1; align-items: center; justify-content: space-between; min-height: 280px; }
.flow-scene svg { position: absolute; inset: 15% 6%; width: 88%; height: 70%; overflow: visible; }
.flow-base { fill: none; stroke: rgba(62,128,102,.13); stroke-width: 10; }
.flow-line { fill: none; stroke-width: 3; stroke-linecap: round; stroke-dasharray: 8 14; animation: flow-dash 1.2s linear infinite; }
.flow-in { stroke: #e56358; } .flow-out { stroke: #36ad7a; animation-direction: reverse; }
.flow-node { position: relative; z-index: 2; display: flex; align-items: center; justify-content: center; flex-direction: column; width: 94px; height: 94px; border: 1px solid rgba(47,174,116,.25); border-radius: 50%; background: #effaf4; box-shadow: 0 0 0 12px rgba(70,202,139,.07); }
.flow-node small { color: #719180; font-size: 10px; } .flow-node strong { margin-top: 5px; color: #32805e; font-size: 18px; }
.flow-node.target { border-color: rgba(229,99,88,.24); background: #fff4f1; } .flow-node.target strong { color: #bd5c52; }
.flow-legend { display: flex; justify-content: center; gap: 24px; color: var(--text-3); font-size: 11px; }
.flow-legend span { display: inline-flex; align-items: center; gap: 7px; }
.flow-legend i { width: 18px; height: 3px; border-radius: 3px; } .flow-legend .in { background: #e56358; } .flow-legend .out { background: #36ad7a; }
.board-note { color: var(--text-3); font-size: 11px; text-align: center; }

.ball-view { display: flex; flex-direction: column; gap: 12px; }
.money-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.money-label { margin-right: 4px; color: #6c8a7c; font-size: 12px; }
.money-chip { padding: 6px 13px; border: 1px solid rgba(56,150,110,.22); border-radius: 9px; background: rgba(255,255,255,.55); color: #4f7566; font-size: 12px; cursor: pointer; transition: background .2s, color .2s, border-color .2s; }
.money-chip:hover { background: #eaf7f0; }
.money-chip.active { border-color: rgba(47,174,116,.5); background: #dcf3e7; color: #216c4b; font-weight: 600; }
.money-sum {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 26px;
  margin-left: auto;
  padding-right: 6px;
}

.sum-item {
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.02em;
}

.sum-item.buy { color: #d43a2f; }
.sum-item.sell { color: #14904f; }

.bar-divider {
  width: 1px;
  height: 18px;
  margin: 0 6px;
  background: rgba(56, 150, 110, 0.25);
}

.stat-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.stat-table { width: 100%; border-collapse: collapse; font-size: 13px; background: #101010; border: 1px solid #2b2b2b; border-radius: 6px; overflow: hidden; }
.stat-table th { padding: 10px 12px; color: #d9d2d2; font-weight: 600; text-align: center; background: #3d1a1a; border-bottom: 1px solid #2b2b2b; }
.stat-table td { padding: 9px 12px; color: #d7d7d7; text-align: center; border-top: 1px solid #232323; }
.stat-table td:first-child { color: #e6e6e6; font-weight: 600; }
.stat-table tr.picked td { background: #4a4a4a; }
.stat-table td.buy { color: #ff4d4d; }
.stat-table td.sell { color: #3ecf6a; }

.detail { display: flex; flex-direction: column; gap: 8px; }
.detail-head { display: flex; align-items: baseline; gap: 10px; color: #e6e6e6; font-size: 13px; font-weight: 600; }
.detail-head small { color: #8d8d8d; font-weight: 400; }
.detail-scroll { max-height: 320px; overflow-y: auto; border: 1px solid #2b2b2b; border-radius: 6px; background: #101010; }
.detail-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.detail-table th { position: sticky; top: 0; padding: 10px 12px; background: #3d1a1a; color: #d9d2d2; font-weight: 600; text-align: left; border-bottom: 1px solid #2b2b2b; }
.detail-table td { padding: 8px 12px; color: #d7d7d7; border-top: 1px solid #232323; }
.detail-table td.buy { color: #ff4d4d; }
.detail-table td.sell { color: #3ecf6a; }

@keyframes orb-breathe { 0%,100% { transform: scale(.96); filter: brightness(.94); } 50% { transform: scale(1.04); filter: brightness(1.12); } }
@keyframes orbit-spin { to { transform: rotate(360deg); } }
@keyframes satellite-one { 0%,100% { transform: translate(-110px,-70px); } 50% { transform: translate(115px,75px); } }
@keyframes satellite-two { 0%,100% { transform: translate(140px,-95px); } 50% { transform: translate(-130px,90px); } }
@keyframes satellite-three { 0%,100% { transform: translate(-155px,85px); } 50% { transform: translate(150px,-80px); } }
@keyframes scan { 0%,100% { transform: scaleX(.35); opacity: .4; } 50% { transform: scaleX(1); opacity: 1; } }
@keyframes radar-spin { to { transform: rotate(360deg); } }
@keyframes blip { 0%,100% { opacity: .35; transform: scale(.7); } 50% { opacity: 1; transform: scale(1.35); } }
@keyframes flow-dash { to { stroke-dashoffset: -44; } }

@media (max-width: 680px) {
  .board-toolbar { grid-template-columns: 1fr; justify-items: center; }
  .tdx-tabs, .connection-status { justify-self: center; }
  .current-stock { font-size: 21px; }
  .orb-scene { transform: scale(.8); }
}
</style>
