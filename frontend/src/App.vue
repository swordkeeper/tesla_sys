<script setup lang="ts">
import StockBoard from './views/StockBoard.vue'
</script>

<template>
  <div class="layout">
    <header class="header">
      <h1>股票辅助系统</h1>
      <span class="subtitle">tesla_sys · 数据获取 / 分析 / 存档</span>
    </header>
    <main class="main">
      <StockBoard />
    </main>
  </div>
</template>

<style scoped>
.layout {
  min-height: 100vh;
}

.header {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 20px 28px;
  background: #fff;
  border-bottom: 1px solid #e4e7ed;
}

.header h1 {
  margin: 0;
  font-size: 20px;
}

.subtitle {
  color: #909399;
  font-size: 13px;
}

.main {
  padding: 24px 28px;
}
</style>
