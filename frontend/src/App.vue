<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import StockBoard from './views/StockBoard.vue'

const now = ref(new Date())
let timer: number | undefined

onMounted(() => {
  timer = window.setInterval(() => {
    now.value = new Date()
  }, 1000)
})

onUnmounted(() => {
  if (timer !== undefined) window.clearInterval(timer)
})

const clock = computed(() =>
  now.value.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
)

const pad2 = (n: number) => String(n).padStart(2, '0')

const dateText = computed(() => {
  const d = now.value
  const weekday = ['日', '一', '二', '三', '四', '五', '六'][d.getDay()]
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} 星期${weekday}`
})
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark">T</div>
        <div class="brand-text">
          <div class="brand-name">TESLA SYS</div>
          <div class="brand-sub">股票辅助系统</div>
        </div>
      </div>

      <nav class="nav">
        <div class="nav-label">工作台</div>

        <div class="nav-item active">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
            <path d="M4 19V9M10 19V5M16 19v-6M22 19V8" />
          </svg>
          <span>行情总览</span>
        </div>

        <div class="nav-item disabled" title="规划中">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
            <path d="m12 3.8 2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9L3.5 10l5.9-.8z" />
          </svg>
          <span>自选股</span>
        </div>

        <div class="nav-item disabled" title="规划中">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 12h4l2.5-7 4 14 2.5-7h5" />
          </svg>
          <span>数据分析</span>
        </div>

        <div class="nav-item disabled" title="规划中">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
            <ellipse cx="12" cy="6" rx="7.5" ry="3" />
            <path d="M4.5 6v6c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3V6" />
            <path d="M4.5 12v6c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-6" />
          </svg>
          <span>数据存档</span>
        </div>
      </nav>

      <div class="side-foot">
        <div class="foot-row">
          <span class="foot-label">数据源</span>
          <span class="foot-val">MOCK</span>
        </div>
        <div class="foot-row">
          <span class="foot-label">版本</span>
          <span class="foot-val">v0.1.0</span>
        </div>
      </div>
    </aside>

    <div class="workspace">
      <header class="topbar">
        <div class="head-left">
          <div class="page-title">行情总览</div>
          <div class="crumb">股票辅助系统 / 工作台</div>
        </div>

        <div class="head-right">
          <div class="live">
            <i class="pulse"></i>
            <span>系统在线</span>
          </div>
          <div class="clock">
            <span class="clock-date">{{ dateText }}</span>
            <span class="clock-time">{{ clock }}</span>
          </div>
        </div>
      </header>

      <main class="content">
        <StockBoard />
      </main>
    </div>
  </div>

  <footer class="footer">
    <span class="footer-brand">TESLA SYS · 股票辅助系统</span>
    <span class="footer-meta">
      <span>数据源 <b>MOCK</b></span>
      <span>版本 <b>v0.1.0</b></span>
    </span>
  </footer>
</template>

<style scoped>
.shell {
  display: flex;
  min-height: 100vh;
}

/* ---------- 侧边栏 ---------- */
.sidebar {
  position: sticky;
  top: 0;
  align-self: flex-start;
  display: flex;
  flex-direction: column;
  gap: 30px;
  width: 244px;
  flex: 0 0 244px;
  height: 100vh;
  padding: 26px 18px 22px;
  border-right: 1px solid rgba(255, 255, 255, 0.14);
  background: linear-gradient(180deg, rgba(18, 68, 104, 0.62), rgba(16, 58, 90, 0.55));
  backdrop-filter: blur(18px);
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 2px 6px;
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 13px;
  background: linear-gradient(140deg, #46ca8b, #2fae74);
  color: #f5fdfb;
  font-size: 19px;
  font-weight: 800;
  box-shadow: 0 12px 24px -14px rgba(6, 46, 30, 0.6);
}

.brand-name {
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #f2f9ff;
}

.brand-sub {
  margin-top: 3px;
  font-size: 12px;
  color: rgba(226, 240, 250, 0.7);
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nav-label {
  padding: 0 12px 8px;
  font-size: 11px;
  letter-spacing: 0.2em;
  color: rgba(226, 240, 250, 0.58);
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 11px 12px;
  border: 1px solid transparent;
  border-radius: 12px;
  color: rgba(232, 244, 252, 0.82);
  font-size: 14px;
  cursor: pointer;
  transition: color 0.2s, background 0.2s, border-color 0.2s;
}

.nav-item svg {
  width: 17px;
  height: 17px;
  opacity: 0.85;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.13);
  color: #ffffff;
}

.nav-item.active {
  border-color: rgba(70, 202, 139, 0.6);
  background: linear-gradient(90deg, rgba(70, 202, 139, 0.34), rgba(255, 255, 255, 0.12));
  color: #ecfff6;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.28);
}

.nav-item.disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.nav-item.disabled:hover {
  background: transparent;
  color: rgba(232, 244, 252, 0.82);
}

.side-foot {
  margin-top: auto;
  padding: 14px 16px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 14px;
  background: linear-gradient(150deg, rgba(255, 255, 255, 0.16), rgba(255, 255, 255, 0.08));
  box-shadow: none;
}

.foot-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
}

.foot-row + .foot-row {
  margin-top: 9px;
}

.foot-label {
  color: rgba(226, 240, 250, 0.65);
}

.foot-val {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 11.5px;
  letter-spacing: 0.06em;
  color: #b5f0d2;
}

/* ---------- 主区域 ---------- */
.workspace {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  padding-bottom: 46px;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 70px;
  padding: 0 30px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(20, 72, 110, 0.55);
  backdrop-filter: blur(16px);
}

.page-title {
  font-size: 15px;
  font-weight: 600;
  color: #f2f9ff;
}

.crumb {
  margin-top: 3px;
  font-size: 12px;
  color: rgba(226, 240, 250, 0.7);
}

.head-right {
  display: flex;
  align-items: center;
  gap: 18px;
}

.live {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 12px;
  border: 1px solid rgba(255, 255, 255, 0.28);
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.15);
  font-size: 12px;
  color: #eafff5;
}

.pulse {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--down);
  animation: pulse 2.1s infinite;
}

.clock {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1.25;
}

.clock-date {
  font-size: 11.5px;
  color: rgba(226, 240, 250, 0.7);
}

.clock-time {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 15px;
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.06em;
  color: #f0f7fd;
}

.content {
  flex: 1;
  margin: 22px 24px 26px;
  padding: 26px 28px;
  border-radius: 24px;
  background: linear-gradient(160deg, #dfeaf4 0%, #d5e2ee 56%, #cbdae8 100%);
  box-shadow: 0 30px 60px -40px rgba(6, 40, 62, 0.7);
}

/* ---------- 固定页脚 ---------- */
.footer {
  position: fixed;
  right: 0;
  bottom: 0;
  left: 244px;
  z-index: 6;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 46px;
  padding: 0 30px;
  border-top: 1px solid rgba(255, 255, 255, 0.14);
  background: rgba(20, 72, 110, 0.55);
  backdrop-filter: blur(16px);
  color: rgba(226, 240, 250, 0.7);
  font-size: 12px;
}

.footer-brand {
  font-size: 11.5px;
  letter-spacing: 0.14em;
  color: #cfe9dd;
}

.footer-meta {
  display: flex;
  align-items: center;
  gap: 22px;
}

.footer-meta b {
  margin-left: 4px;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: #b5f0d2;
}

@media (max-width: 960px) {
  .shell {
    flex-direction: column;
  }

  .sidebar {
    position: static;
    width: 100%;
    flex: none;
    height: auto;
    gap: 16px;
    padding: 16px 18px;
    border-right: none;
    border-bottom: 1px solid rgba(255, 255, 255, 0.14);
  }

  .nav {
    flex-direction: row;
    overflow-x: auto;
  }

  .nav-label,
  .side-foot {
    display: none;
  }

  .nav-item {
    white-space: nowrap;
  }

  .topbar,
  .content {
    padding-left: 16px;
    padding-right: 16px;
  }

  .footer {
    left: 0;
    padding: 0 16px;
  }

  .content {
    margin: 14px 12px 16px;
    padding-top: 18px;
    border-radius: 18px;
  }
}
</style>
