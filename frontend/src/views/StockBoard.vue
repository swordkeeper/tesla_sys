<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { StockSummary } from '../api/client'
import Icon from '../Icon.vue'
import IndexTrend from './IndexTrend.vue'
import { signed, tone } from './market'

const props = defineProps<{
  stocks: StockSummary[]
  minute: number | null
  loading: boolean
  watchOnly: boolean
}>()
defineEmits<{ 'show-all': [] }>()

const search = ref('')
const adding = ref(false)
const rankModes = ['全部', '涨幅', '跌幅']
const rankMode = ref(0)
const watchlist = ref(new Set<string>())
const storageKey = 'tesla_sys.watchlist'
try {
  watchlist.value = new Set(JSON.parse(localStorage.getItem(storageKey) ?? '[]'))
} catch { /* 禁用本地存储时仍可在本次会话中自选。 */ }

function toggleStar(symbol: string) {
  const list = watchlist.value
  if (list.has(symbol)) list.delete(symbol)
  else list.add(symbol)
  try {
    localStorage.setItem(storageKey, JSON.stringify([...list]))
  } catch { /* 存储空间不足时只更新当前页面。 */ }
}

watch(() => props.watchOnly, () => { search.value = ''; adding.value = false })

const favorites = computed(() => props.stocks.filter(s => watchlist.value.has(s.symbol)))
const hasFavorites = computed(() => props.watchOnly && favorites.value.length > 0)
const sample = computed(() => hasFavorites.value ? favorites.value : props.stocks)
const total = computed(() => sample.value.length)
const rising = computed(() => sample.value.filter(s => s.change_pct > 0).length)
const falling = computed(() => sample.value.filter(s => s.change_pct < 0).length)
const ratio = computed(() => total.value ? Math.round(rising.value * 100 / total.value) : 0)
const average = computed(() => sample.value.reduce((sum, s) => sum + s.change_pct, 0) / (total.value || 1))
const choosing = computed(() => props.watchOnly && (adding.value || !hasFavorites.value))
const candidates = computed(() => choosing.value ? props.stocks : sample.value)
const maxChange = computed(() => Math.max(.01, ...candidates.value.map(s => Math.abs(s.change_pct))))
const distribution = computed(() => {
  const counts = Array(7).fill(0)
  for (const { change_pct: change } of sample.value) {
    const magnitude = Math.abs(change)
    counts[3 + Math.sign(change) * (magnitude >= 3 ? 3 : magnitude >= 1 ? 2 : 1)]++
  }
  const max = Math.max(1, ...counts)
  return ['≤−3%', '−3~−1', '−1~0', '平盘', '0~1', '1~3', '≥3%'].map((label, i) => ({
    label, count: counts[i], height: counts[i] / max * 100 + '%', color: tone(i - 3),
  }))
})
const ranking = computed(() => {
  const directions = rankMode.value ? [rankMode.value === 1 ? 1 : -1] : [1, -1]
  return directions.flatMap(order => sample.value.filter(s => s.change_pct * order > 0)
    .sort((a, b) => (b.change_pct - a.change_pct) * order).slice(0, 3)
    .map((stock, i) => ({ stock, place: i + 1 })))
})

function market(symbol: string) {
  const suffix = symbol.split('.')[1]
  return suffix === 'SH' ? '沪' : suffix === 'SZ' ? '深' : suffix === 'BJ' ? '京' : suffix
}

// 接口仅返回最新价与涨跌幅，按百分比反推的涨跌额为近似值。
function difference(s: StockSummary) {
  return s.price * s.change_pct / (100 + s.change_pct)
}

const columns = [
  { key: 'price', label: '最新价' },
  { key: 'change', label: '估算涨跌额' },
  { key: 'change_pct', label: '涨跌幅' },
] as const
type SortKey = typeof columns[number]['key']
const sortKey = ref<SortKey>()
const ascending = ref(false)
function sortBy(key: SortKey) {
  if (key !== sortKey.value) {
    sortKey.value = key
    ascending.value = false
  } else if (!ascending.value) ascending.value = true
  else sortKey.value = undefined
}
const rows = computed(() => {
  const query = search.value.trim().toUpperCase()
  const matches = candidates.value.filter(s => s.name.includes(query) || s.symbol.includes(query))
  const key = sortKey.value
  if (!key) return matches
  const value = (s: StockSummary) => key === 'change' ? difference(s) : s[key]
  return matches.sort((a, b) => (value(a) - value(b)) * (ascending.value ? 1 : -1))
})
</script>

<template>
  <div class="board" :style="{ '--table-rows': Math.min(6, Math.max(1, candidates.length)) }">
    <IndexTrend :minute="minute" />

    <section class="mood panel">
      <div class="panel-head">
        <h2>市场情绪</h2>
        <span class="sample">{{ hasFavorites ? '自选' : watchOnly ? '暂无自选 · 全部样本' : '样本' }} {{ total }} 只</span>
      </div>
      <div class="gauge">
        <svg viewBox="0 0 240 125" aria-hidden="true">
          <defs>
            <linearGradient id="spectrum">
              <stop stop-color="#11b994" />
              <stop offset=".26" stop-color="#65d4b4" />
              <stop offset=".5" stop-color="#ffc666" />
              <stop offset=".74" stop-color="#ff9072" />
              <stop offset="1" stop-color="#f44a61" />
            </linearGradient>
          </defs>
          <path d="M18 120 A102 102 0 0 1 222 120" :stroke="total ? 'url(#spectrum)' : 'var(--grid)'"
            stroke-width="17" fill="none" stroke-dasharray="4.6 1.89" />
          <path d="M34 120 A86 86 0 0 1 206 120" stroke="var(--grid)" fill="none" stroke-width="1.2" />
          <path v-if="total" d="M120 31 L114 14 Q120 10 126 14 Z" fill="var(--text)"
            stroke="var(--surface)" stroke-width="2.5" stroke-linejoin="round"
            :transform="`rotate(${ratio * 1.8 - 90} 120 120)`" />
        </svg>
        <div class="readout"><strong>{{ total ? ratio + '%' : '—' }}</strong>上涨占比</div>
      </div>
      <div class="counts">
        <span>上涨 <b class="up">{{ rising }}</b></span>
        <span>平盘 <b>{{ total - rising - falling }}</b></span>
        <span>下跌 <b class="down">{{ falling }}</b></span>
      </div>
      <div class="distribution" aria-label="涨跌幅分布，单位为百分比">
        <div v-for="bin in distribution" :key="bin.label" :class="bin.color">
          <i :style="{ height: bin.height }"><b>{{ bin.count }}</b></i>
          <span>{{ bin.label }}</span>
        </div>
      </div>
      <div class="average">
        <Icon name="pulse" :size="17" />平均涨跌幅
        <strong :class="tone(average)">{{ total ? signed(average) + '%' : '—' }}</strong>
      </div>
    </section>

    <section class="quotes panel">
      <div class="panel-head">
        <h2>{{ choosing ? '添加自选' : watchOnly ? '自选行情' : '个股行情' }}</h2>
        <span class="count">{{ rows.length }}</span>
        <span v-if="choosing" class="hint">点击星标加入自选</span>
        <button v-if="hasFavorites" class="choose" @click="adding = !adding; search = ''">
          {{ choosing ? '完成' : '＋ 添加自选' }}
        </button>
        <label class="search">
          <Icon name="search" :size="16" />
          <input v-model="search" type="search" placeholder="搜索名称或代码" aria-label="搜索名称或代码" />
        </label>
      </div>
      <table>
        <thead>
          <tr>
            <th class="stock">股票名称</th>
            <th class="code">市场 / 代码</th>
            <th v-for="col in columns" :key="col.key" :class="col.key"
              :aria-sort="sortKey !== col.key ? 'none' : ascending ? 'ascending' : 'descending'">
              <button @click="sortBy(col.key)" :title="col.key === 'change' ? '按最新价和涨跌幅估算' : '点击切换排序'">
                {{ col.label }}<i></i>
              </button>
            </th>
            <th class="strength" title="涨跌幅绝对值相对于样本最大值的比例">相对强度</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in rows" :key="s.symbol">
            <td>
              <div class="identity">
                <button class="star" :aria-pressed="watchlist.has(s.symbol)"
                  :title="(watchlist.has(s.symbol) ? '移出自选 ' : '加入自选 ') + s.name"
                  @click="adding = choosing; toggleStar(s.symbol)">
                  <Icon name="star" :size="15" :filled="watchlist.has(s.symbol)" />
                </button>
                <b>{{ s.name }}</b>
              </div>
            </td>
            <td class="code"><span>{{ market(s.symbol) }}</span>{{ s.symbol.split('.')[0] }}</td>
            <td>{{ s.price.toFixed(2) }}</td>
            <td class="change" :class="tone(s.change_pct)">{{ signed(difference(s)) }}</td>
            <td><span class="percent" :class="tone(s.change_pct)">{{ signed(s.change_pct) }}%</span></td>
            <td class="strength">
              <div class="meter" :class="tone(s.change_pct)">
                <div :style="{ width: Math.abs(s.change_pct) / maxChange * 100 + '%' }"></div>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="!rows.length" class="empty" aria-live="polite">
        <template v-if="loading">正在加载行情…</template>
        <template v-else-if="search.trim()">没有匹配的股票 <button @click="search = ''">清空搜索</button></template>
        <template v-else-if="watchOnly">点击股票名称前的星标加入自选
          <button @click="$emit('show-all')">查看全部股票</button>
        </template>
        <template v-else>暂无行情数据</template>
      </div>
    </section>

    <section class="rank panel">
      <div class="panel-head">
        <h2>{{ hasFavorites ? '自选涨跌排行' : watchOnly ? '样本涨跌排行' : '涨跌排行' }}</h2>
        <div class="tabs">
          <button v-for="(label, i) in rankModes" :key="label" :aria-pressed="rankMode === i"
            @click="rankMode = i">{{ label }}</button>
        </div>
      </div>
      <div class="rank-head"><span>排名</span><span>名称</span><span>代码</span><span>最新价</span><span>涨跌幅</span></div>
      <ol v-if="ranking.length">
        <li v-for="{ stock: s, place } in ranking" :key="s.symbol">
          <span class="place" :class="tone(s.change_pct)">{{ place }}</span>
          <b>{{ s.name }}</b><small>{{ s.symbol.split('.')[0] }}</small>
          <span>{{ s.price.toFixed(2) }}</span>
          <strong :class="tone(s.change_pct)">{{ signed(s.change_pct) }}%</strong>
        </li>
      </ol>
      <div v-else class="empty">暂无符合条件的个股</div>
    </section>
  </div>
</template>

<style scoped>
.board {
  --row: 32px;
  display: grid;
  grid-template-columns: minmax(0, 2.15fr) minmax(310px, 1fr);
  grid-template-rows: auto minmax(206px, 1fr) auto;
  min-height: calc(100dvh - var(--bar) - var(--foot) - 2 * var(--gap) - 1px);
  gap: var(--gap);
}
.mood { display: flex; flex-direction: column; container-type: size; }
.sample, .hint { font-size: 12px; color: var(--muted); }
.gauge {
  margin: auto;
  position: relative;
  height: min(37cqh, 46cqw, 170px);
  flex-shrink: 0;
  aspect-ratio: 240 / 125;
}
.gauge svg { width: 100%; height: 100%; }
.readout { position: absolute; inset: auto 0 2%; text-align: center; color: var(--muted); font-size: 12px; }
.readout strong {
  display: block;
  font: 650 clamp(25px, 10cqh, 43px)/1.16 "Segoe UI", sans-serif;
  color: var(--text);
  letter-spacing: -1px;
}
.counts { display: flex; margin: 4px var(--pad) auto; }
.counts span { flex: 1; text-align: center; color: var(--body); font-size: 12px; line-height: 1.2; }
.counts span + span { border-left: 1px solid var(--line); }
.counts b { margin-left: 5px; font-size: 17px; vertical-align: -1px; font-weight: 600; }
.distribution {
  display: flex;
  margin: auto var(--pad) 26px;
  padding-top: 16px;
  height: clamp(55px, 20cqh, 110px);
}
.distribution div {
  flex: 1;
  position: relative;
  display: flex;
  align-items: end;
  justify-content: center;
  border-bottom: 1px solid var(--grid);
}
.distribution i {
  position: relative;
  width: 53%;
  max-width: 32px;
  border-radius: 2px 2px 0 0;
  background: currentColor;
}
.distribution b, .distribution span { position: absolute; left: 50%; transform: translateX(-50%); }
.distribution b { bottom: 100%; font: 600 12px/16px "Segoe UI", sans-serif; }
.distribution span { top: calc(100% + 3px); color: var(--muted); font-size: 11px; white-space: nowrap; }
.average {
  margin: 0 var(--pad);
  height: clamp(32px, 11cqh, 42px);
  border-top: 1px solid var(--line);
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--body);
  font-size: 12px;
}
.average svg { color: var(--muted); }
.average strong { font-size: 15px; margin-left: auto; font-weight: 650; }
@container (height < 315px) {
  .gauge { height: 32cqh; }
  .distribution { height: 48px; margin-bottom: 22px; }
}
@container (height < 265px) {
  .distribution { display: none; }
  .gauge { height: min(46cqh, 46cqw); }
}

.quotes, .rank {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  min-height: calc(67px + var(--table-rows) * var(--row));
}
.quotes .panel-head { gap: 7px; white-space: nowrap; }
.count { font-size: 12px; padding: 0 6px; background: var(--subtle); color: var(--body); border-radius: 4px; }
.choose { color: var(--accent); font-size: 12px; height: 24px; padding: 0 6px; }
.choose:hover { background: var(--soft); }
.search {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  padding: 0 7px;
  height: 26px;
  border: 1px solid var(--line);
  background: var(--subtle);
  width: min(188px, 42%);
  border-radius: 4px;
}
.search:focus-within { border-color: var(--accent); }
.search input { min-width: 0; flex: 1; border: 0; background: transparent; outline: none; color: var(--text); font-size: 12px; }
.search input::placeholder { color: var(--muted); }
table { width: 100%; border-collapse: collapse; text-align: right; white-space: nowrap; }
th, td { padding: 0; }
th, .rank-head { background: var(--subtle); color: var(--muted); height: 27px; font-size: 12px; font-weight: 400; }
th button { gap: 5px; padding-block: 4px; }
th button:hover { color: var(--accent); }
th i { display: grid; gap: 2px; }
th i::before, th i::after { content: ''; border-inline: 3.5px solid transparent; }
th i::before { border-bottom: 4px solid var(--flat); }
th i::after { border-top: 4px solid var(--flat); }
th[aria-sort="descending"] i::after { border-top-color: var(--accent); }
th[aria-sort="ascending"] i::before { border-bottom-color: var(--accent); }
.stock { width: 22%; padding-left: calc(var(--pad) + 24px); text-align: left; }
.code { width: 15%; text-align: left; color: var(--muted); }
.code span { display: inline-block; margin-right: 5px; font-size: 10px; color: var(--body); border: 1px solid var(--grid); border-radius: 3px; padding: 0 2px; }
.strength { width: 18%; padding-right: var(--pad); }
td, li { height: var(--row); font-size: 13px; font-weight: 550; }
tr + tr td, li + li { border-top: 1px solid var(--line); }
tbody tr:hover, li:hover { background: var(--subtle); }
.identity { display: flex; align-items: center; text-align: left; margin-left: calc(var(--pad) - 5px); gap: 4px; }
.star { color: #a6b2c6; width: 25px; height: 28px; }
.star[aria-pressed="true"], .star:hover { color: #efad25; }
.identity b, li b { font-size: 13px; font-weight: 600; }
li small { color: var(--muted); font-weight: 400; font-size: 12px; }
.percent {
  display: inline-block;
  padding: 1px 0;
  text-align: center;
  min-width: 67px;
  background: color-mix(in srgb, currentColor 9%, transparent);
  border-radius: 3px;
}
.meter { height: 5px; width: 75%; max-width: 110px; margin-left: auto; background: var(--line); border-radius: 2px; }
.meter div { height: 100%; background: currentColor; border-radius: inherit; }
.empty { margin: auto; padding: 16px 8px; color: var(--muted); text-align: center; }
.empty button { color: var(--accent); padding: 0 8px; }
.tabs { display: flex; border-radius: 4px; background: var(--subtle); padding: 2px; }
.tabs button { font-size: 12px; color: var(--muted); padding: 2px 9px; border-radius: 3px; }
.tabs [aria-pressed="true"] { color: var(--accent); background: var(--surface); font-weight: 600; box-shadow: 0 1px 4px #1a2a521a; }
ol { list-style: none; margin: 0; padding: 0; }
li, .rank-head {
  display: grid;
  grid-template-columns: .58fr 1.15fr 1fr 1fr 1.08fr;
  align-items: center;
  padding: 0 var(--pad);
}
li > :nth-last-child(-n+2), .rank-head > :nth-last-child(-n+2) { text-align: right; }
.place {
  border-radius: 3px;
  width: 18px;
  height: 18px;
  background: color-mix(in srgb, currentColor 10%, transparent);
  text-align: center;
  font: 650 12px/18px "Segoe UI", sans-serif;
}
@media (max-height: 740px) { .board { --row: 30px; } }
@media (max-width: 1080px) {
  .board { grid-template-columns: minmax(0, 1fr) 300px; }
  .strength { width: 16%; }
  .stock { width: 23%; }
  .hint { display: none; }
}
@media (max-width: 900px) {
  .board { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto 252px auto auto auto; min-height: 0; }
  .mood { height: 244px; }
  .quotes { grid-row: 3; }
  .quotes, .rank { min-height: 0; }
  .empty { padding: 32px 8px; }
}
@media (max-width: 600px) {
  .board { grid-template-rows: auto 220px auto auto auto; }
  .identity { margin-left: 3px; gap: 1px; }
  .strength { display: none; }
  th.change_pct, td:nth-child(5) { padding-right: 8px; }
  .percent { min-width: 59px; }
  .stock { width: 24%; padding-left: 29px; }
  .code { width: 20%; }
  .search { padding: 0 5px; gap: 3px; }
}
@media (max-width: 464px) {
  .change, .count { display: none; }
  .stock { width: 30%; }
  .code { width: 23%; }
  .code span { margin-right: 2px; }
  .identity b, li b, td { font-size: 12px; }
  .search { width: 39%; }
}
</style>
