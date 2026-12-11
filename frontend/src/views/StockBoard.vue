<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type HealthInfo, type StockSummary } from '../api/client'

const stocks = ref<StockSummary[]>([])
const health = ref<HealthInfo | null>(null)
const loading = ref(false)
const error = ref('')
const keyword = ref('')

// 占位数据：主要指数点位与涨幅（后续接真实数据源时替换）
const indexes = [
  { name: '全A指数', point: 1780.25, change_pct: 0.48 },
  { name: '上证指数', point: 3412.56, change_pct: 0.62 },
  { name: '深证成指', point: 10980.34, change_pct: 0.84 },
  { name: '创业板指', point: 2287.11, change_pct: -0.35 },
  { name: '科创50', point: 1024.77, change_pct: 1.12 },
]
const pad2 = (n: number) => String(n).padStart(2, '0')

const refreshedDate = ref('')
const refreshedTime = ref('')

function stampNow() {
  const d = new Date()
  refreshedDate.value = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
  refreshedTime.value = `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`
}

stampNow()

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [h, list] = await Promise.all([api.health(), api.listStocks()])
    health.value = h
    stocks.value = list
    stampNow()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    ElMessage.error('加载行情失败，请确认后端已启动')
  } finally {
    loading.value = false
  }
}

onMounted(load)

const filtered = computed(() => {
  const raw = keyword.value.trim()
  if (!raw) return stocks.value
  const kw = raw.toUpperCase()
  return stocks.value.filter((s) => s.symbol.toUpperCase().includes(kw) || s.name.includes(raw))
})

const upCount = computed(() => stocks.value.filter((s) => s.change_pct > 0).length)
const downCount = computed(() => stocks.value.filter((s) => s.change_pct < 0).length)
const flatCount = computed(() => stocks.value.filter((s) => s.change_pct === 0).length)

const avgChange = computed(() => {
  if (!stocks.value.length) return 0
  return stocks.value.reduce((sum, s) => sum + s.change_pct, 0) / stocks.value.length
})

const maxAbs = computed(() => Math.max(...stocks.value.map((s) => Math.abs(s.change_pct)), 0.01))

const upRatio = computed(() => {
  const total = upCount.value + downCount.value
  if (!total) return 50
  return Math.round((upCount.value / total) * 100)
})

const gainers = computed(() => [...stocks.value].sort((a, b) => b.change_pct - a.change_pct).slice(0, 3))
const losers = computed(() => [...stocks.value].sort((a, b) => a.change_pct - b.change_pct).slice(0, 3))

function signed(v: number) {
  return `${v >= 0 ? '+' : ''}${v.toFixed(2)}`
}

function meterWidth(v: number) {
  return `${Math.max(8, Math.round((Math.abs(v) / maxAbs.value) * 100))}%`
}

function tone(v: number) {
  if (v > 0) return 'up'
  if (v < 0) return 'down'
  return 'flat'
}
</script>

<template>
  <section class="board">
    <div class="board-head">
      <div>
        <h2>市场行情</h2>
        <p class="sub">
          日期：<span class="mono">{{ refreshedDate }}</span>
          <span class="sep">·</span>
          时间：<span class="mono">{{ refreshedTime }}</span>
        </p>
      </div>

      <div class="actions">
        <div class="search">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
            <circle cx="11" cy="11" r="6.5" />
            <path d="m16 16 4 4" />
          </svg>
          <input v-model="keyword" type="text" placeholder="搜索代码 / 名称" />
        </div>

        <button class="btn" :disabled="loading" @click="load">
          <span class="btn-dot" :class="{ spinning: loading }"></span>
          {{ loading ? '刷新中' : '刷新' }}
        </button>

        <span class="provider">
          <i class="pulse"></i>
          {{ health?.provider ?? 'connecting' }}
        </span>
      </div>
    </div>

    <div v-if="error" class="error-banner">
      <strong>接口异常</strong>
      <span>{{ error }}</span>
    </div>

    <div class="kpis">
      <div class="kpi kpi-index">
        <div v-for="idx in indexes" :key="idx.name" class="index-item">
          <span class="idx-name">{{ idx.name }}</span>
          <span class="idx-chg" :class="tone(idx.change_pct)">{{ signed(idx.change_pct) }}%</span>
          <span class="idx-point">{{ idx.point.toFixed(2) }}</span>
        </div>
      </div>

      <div class="kpi">
        <div class="kpi-label">下跌家数</div>
        <div class="kpi-value down">{{ downCount }}</div>
        <div class="kpi-note">平盘 {{ flatCount }} 只</div>
      </div>

      <div class="kpi">
        <div class="kpi-label">平均涨跌幅</div>
        <div class="kpi-value" :class="tone(avgChange)">{{ signed(avgChange) }}%</div>
        <div class="kpi-note">按等权计算</div>
      </div>

      <div class="kpi">
        <div class="kpi-label">多空比</div>
        <div class="kpi-value">{{ upRatio }}%</div>
        <div class="kpi-note">上涨占比</div>
      </div>
    </div>

    <div class="grid">
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">行情列表</div>
          <div class="panel-meta">{{ filtered.length }} 条</div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width: 132px">代码</th>
                <th>名称</th>
                <th style="width: 110px" class="ta-r">最新价</th>
                <th style="width: 120px" class="ta-r">涨跌幅</th>
                <th style="width: 140px">强度</th>
              </tr>
            </thead>

            <tbody v-if="loading && !stocks.length">
              <tr v-for="i in 5" :key="i">
                <td colspan="5"><div class="skeleton"></div></td>
              </tr>
            </tbody>

            <tbody v-else-if="filtered.length">
              <tr v-for="row in filtered" :key="row.symbol">
                <td><span class="sym">{{ row.symbol }}</span></td>
                <td><span class="name">{{ row.name }}</span></td>
                <td class="ta-r"><span class="price">{{ row.price.toFixed(2) }}</span></td>
                <td class="ta-r">
                  <span class="pill" :class="tone(row.change_pct)">
                    {{ signed(row.change_pct) }}%
                  </span>
                </td>
                <td>
                  <div class="meter" :class="tone(row.change_pct)">
                    <span :style="{ width: meterWidth(row.change_pct) }"></span>
                  </div>
                </td>
              </tr>
            </tbody>

            <tbody v-else>
              <tr>
                <td colspan="5" class="empty">
                  {{ stocks.length ? '没有匹配的标的' : '暂无行情数据' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="side">
        <div class="panel">
          <div class="panel-head">
            <div class="panel-title">市场情绪</div>
            <div class="panel-meta">等权</div>
          </div>

          <div class="sentiment">
            <div class="ratio">{{ upRatio }}<small>%</small></div>
            <div class="ratio-cap">上涨标的占比</div>

            <div class="sent-bar">
              <i class="seg-up" :style="{ width: `${upRatio}%` }"></i>
              <i class="seg-flat" :style="{ width: `${stocks.length ? (flatCount / stocks.length) * 100 : 0}%` }"></i>
              <i class="seg-down" :style="{ width: `${stocks.length ? (downCount / stocks.length) * 100 : 0}%` }"></i>
            </div>

            <div class="sent-legend">
              <span><i class="dot up"></i>涨 {{ upCount }}</span>
              <span><i class="dot flat"></i>平 {{ flatCount }}</span>
              <span><i class="dot down"></i>跌 {{ downCount }}</span>
            </div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <div class="panel-title">涨跌榜</div>
            <div class="panel-meta">TOP 3</div>
          </div>

          <div class="rank">
            <div class="rank-group">
              <span class="rank-tag up">涨幅</span>
              <div v-for="(s, i) in gainers" :key="s.symbol" class="rank-row">
                <span class="rank-idx">{{ i + 1 }}</span>
                <span class="rank-name">
                  {{ s.name }}
                  <small>{{ s.symbol }}</small>
                </span>
                <span class="rank-val up">{{ signed(s.change_pct) }}%</span>
              </div>
            </div>

            <div class="rank-group">
              <span class="rank-tag down">跌幅</span>
              <div v-for="(s, i) in losers" :key="s.symbol" class="rank-row">
                <span class="rank-idx">{{ i + 1 }}</span>
                <span class="rank-name">
                  {{ s.name }}
                  <small>{{ s.symbol }}</small>
                </span>
                <span class="rank-val down">{{ signed(s.change_pct) }}%</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.board {
  display: flex;
  flex-direction: column;
  gap: 20px;
  animation: rise 0.5s ease both;
}

/* ---------- 标题区 ---------- */
.board-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}

h2 {
  margin: 0;
  font-size: 27px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}

.sub {
  margin: 7px 0 0;
  font-size: 13px;
  color: var(--text-3);
}

.mono {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  color: var(--text-2);
}

.sub .sep {
  margin: 0 8px;
  color: var(--text-3);
  opacity: 0.7;
}

.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.search {
  position: relative;
}

.search svg {
  position: absolute;
  top: 50%;
  left: 12px;
  width: 15px;
  height: 15px;
  color: var(--text-3);
  transform: translateY(-50%);
  pointer-events: none;
}

.search input {
  width: 232px;
  height: 38px;
  padding: 0 13px 0 35px;
  border: 1px solid var(--border);
  border-radius: 11px;
  outline: none;
  background: rgba(255, 255, 255, 0.96);
  color: var(--text);
  font-size: 13px;
  box-shadow: 0 2px 8px -6px rgba(23, 80, 110, 0.18);
  transition: border-color 0.2s, box-shadow 0.2s, background 0.2s;
}

.search input::placeholder {
  color: var(--text-3);
}

.search input:focus {
  border-color: rgba(56, 191, 124, 0.55);
  background: rgba(255, 255, 255, 1);
  box-shadow: 0 0 0 3px rgba(56, 191, 124, 0.18);
}

.btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 18px;
  border: 1px solid rgba(30, 150, 100, 0.3);
  border-radius: 11px;
  background: linear-gradient(135deg, #46ca8b, #2fae74);
  color: #f6fffb;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 12px 24px -16px rgba(24, 120, 80, 0.3);
  transition: transform 0.2s, opacity 0.2s, box-shadow 0.2s;
}

.btn:hover:not(:disabled) {
  transform: translateY(-1px);
  box-shadow: 0 16px 28px -16px rgba(24, 120, 80, 0.4);
}

.btn:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

.btn-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #f6fffb;
  opacity: 0.9;
}

.btn-dot.spinning {
  animation: blink 0.9s infinite;
}

@keyframes blink {
  50% {
    opacity: 0.15;
  }
}

.provider {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 14px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.96);
  color: var(--text-2);
  font-size: 11.5px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  box-shadow: 0 2px 8px -6px rgba(23, 80, 110, 0.18);
}

.pulse {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--down);
  animation: pulse 2.1s infinite;
}

/* ---------- 错误提示 ---------- */
.error-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  border: 1px solid rgba(212, 83, 94, 0.3);
  border-radius: 13px;
  background: rgba(212, 83, 94, 0.1);
  color: #c04450;
  font-size: 13px;
}

.error-banner strong {
  color: #ad3440;
}

/* ---------- KPI ---------- */
.kpis {
  display: grid;
  grid-template-columns: minmax(0, 2.4fr) repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.kpi {
  position: relative;
  overflow: hidden;
  padding: 18px 20px 16px;
  border: 1px solid rgba(56, 150, 110, 0.18);
  border-radius: var(--radius);
  background: linear-gradient(160deg, #eefaf3, #e4f4ea);
  box-shadow: var(--shadow);
  transition: transform 0.25s, border-color 0.25s, box-shadow 0.25s;
}

.kpi:nth-child(1) {
  background: linear-gradient(160deg, #eaf8f0, #e1f3e8);
}

.kpi:nth-child(2) {
  background: linear-gradient(160deg, #ecf9f2, #e2f4e9);
}

.kpi:nth-child(3) {
  background: linear-gradient(160deg, #eef9f1, #e5f4ec);
}

.kpi:nth-child(4) {
  background: linear-gradient(160deg, #ebf8f1, #e0f3e7);
}

.kpi::after {
  content: '';
  position: absolute;
  right: -46px;
  bottom: -76px;
  width: 170px;
  height: 170px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(56, 191, 124, 0.2), transparent 66%);
  pointer-events: none;
}

.kpi:hover {
  transform: translateY(-2px);
  border-color: rgba(56, 150, 110, 0.34);
  box-shadow: var(--shadow-lift);
}

.kpi-label {
  font-size: 12px;
  letter-spacing: 0.08em;
  color: #4f7a6b;
}

.kpi-value {
  margin-top: 11px;
  font-size: 30px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.03em;
  line-height: 1.05;
  color: var(--text);
}

.kpi-note {
  margin-top: 7px;
  font-size: 12px;
  color: var(--text-3);
}

/* 指数条：5 个指数挤在同一张卡里 */
.kpi-index {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  min-height: 96px;
  padding: 16px 16px;
}

.index-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  flex: 1 1 0;
  min-width: 0;
  text-align: center;
}

.idx-name {
  font-size: 11px;
  letter-spacing: 0.01em;
  color: #4f7a6b;
  white-space: nowrap;
}

.idx-chg {
  font-size: 19px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.04em;
  line-height: 1.1;
  white-space: nowrap;
}

.idx-point {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 10.5px;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.04em;
  color: var(--text-3);
  white-space: nowrap;
}

/* ---------- 主体网格 ---------- */
.grid {
  display: grid;
  grid-template-columns: minmax(0, 1.9fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.panel {
  overflow: hidden;
  border: 1px solid rgba(56, 150, 110, 0.18);
  border-radius: var(--radius);
  background: linear-gradient(165deg, #ecf9f2 0%, #e2f4e9 100%);
  box-shadow: var(--shadow);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 15px 20px;
  border-bottom: 1px solid rgba(56, 150, 110, 0.16);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.68), rgba(224, 243, 232, 0.55));
}

.panel-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}

.panel-meta {
  font-size: 12px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}

/* ---------- 表格 ---------- */
.table-wrap {
  overflow-x: auto;
}

table {
  width: 100%;
  min-width: 640px;
  border-collapse: collapse;
}

thead th {
  padding: 12px 20px;
  border-bottom: 1px solid rgba(56, 150, 110, 0.16);
  background: rgba(255, 255, 255, 0.6);
  color: #4f7a6b;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.14em;
  text-align: left;
  white-space: nowrap;
}

tbody td {
  padding: 13px 20px;
  border-bottom: 1px solid rgba(56, 150, 110, 0.16);
  font-size: 14px;
}

tbody tr:last-child td {
  border-bottom: none;
}

tbody tr {
  transition: background 0.18s;
}

tbody tr:hover {
  background: rgba(255, 255, 255, 0.6);
}

.ta-r {
  text-align: right;
}

.sym {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 12.5px;
  color: #587983;
}

.name {
  font-weight: 600;
  color: var(--text);
}

.price {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}

.pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.pill.up {
  border: 1px solid rgba(212, 83, 94, 0.28);
  background: var(--up-soft);
  color: #c44a55;
}

.pill.down {
  border: 1px solid rgba(18, 161, 121, 0.28);
  background: var(--down-soft);
  color: #0f8c69;
}

.pill.flat {
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.6);
  color: #4f7a6b;
}

.meter {
  width: 100%;
  max-width: 112px;
  height: 6px;
  border-radius: 999px;
  background: rgba(56, 150, 110, 0.2);
  overflow: hidden;
}

.meter span {
  display: block;
  height: 100%;
  border-radius: 999px;
}

.meter.up span {
  background: linear-gradient(90deg, #f0a2a8, #d4535e);
}

.meter.down span {
  background: linear-gradient(90deg, #7fd9b0, #12a179);
}

.meter.flat span {
  background: rgba(56, 150, 110, 0.32);
}

.empty {
  padding: 42px 20px;
  text-align: center;
  color: var(--text-3);
  font-size: 13px;
}

.skeleton {
  height: 14px;
  border-radius: 7px;
  background: linear-gradient(90deg, #e6f4eb 25%, #d9eddf 37%, #e6f4eb 63%) 0 0 / 420px 100% repeat-x;
  animation: shimmer 1.4s linear infinite;
}

/* ---------- 市场情绪 ---------- */
.sentiment {
  padding: 20px;
}

.ratio {
  font-size: 38px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.03em;
  line-height: 1;
  color: var(--text);
}

.ratio small {
  margin-left: 2px;
  font-size: 16px;
  color: var(--text-3);
}

.ratio-cap {
  margin-top: 7px;
  font-size: 12px;
  color: var(--text-3);
}

.sent-bar {
  display: flex;
  gap: 2px;
  height: 10px;
  margin: 16px 0 12px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(56, 150, 110, 0.2);
}

.sent-bar i {
  display: block;
  height: 100%;
  transition: width 0.6s ease;
}

.seg-up {
  background: linear-gradient(90deg, #f0a2a8, #d4535e);
}

.seg-flat {
  background: #b9d6c4;
}

.seg-down {
  background: linear-gradient(90deg, #7fd9b0, #12a179);
}

.sent-legend {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-2);
}

.sent-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.dot.up {
  background: var(--up);
}

.dot.down {
  background: var(--down);
}

.dot.flat {
  background: #b9d6c4;
}

/* ---------- 涨跌榜 ---------- */
.rank {
  padding: 6px 12px 14px;
}

.rank-group + .rank-group {
  margin-top: 8px;
}

.rank-tag {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  letter-spacing: 0.08em;
}

.rank-tag.up {
  background: var(--up-soft);
  color: #c44a55;
}

.rank-tag.down {
  background: var(--down-soft);
  color: #0f8c69;
}

.rank-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 8px;
  border-radius: 10px;
  transition: background 0.18s;
}

.rank-row:hover {
  background: rgba(255, 255, 255, 0.6);
}

.rank-idx {
  width: 16px;
  font-size: 11px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}

.rank-name {
  flex: 1;
  min-width: 0;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--text);
}

.rank-name small {
  display: block;
  margin-top: 2px;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 11px;
  color: var(--text-3);
}

.rank-val {
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

/* ---------- 颜色与响应式 ---------- */
.up {
  color: var(--up);
}

.down {
  color: var(--down);
}

.flat {
  color: var(--text-2);
}

@media (max-width: 1240px) {
  .kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .kpis {
    grid-template-columns: minmax(0, 1fr);
  }

  .actions {
    width: 100%;
  }

  .search {
    flex: 1;
  }

  .search input {
    width: 100%;
  }

  .provider {
    display: none;
  }

  h2 {
    font-size: 23px;
  }
}
</style>
