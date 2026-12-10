<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type HealthInfo, type StockSummary } from '../api/client'

const stocks = ref<StockSummary[]>([])
const health = ref<HealthInfo | null>(null)
const loading = ref(false)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [h, list] = await Promise.all([api.health(), api.listStocks()])
    health.value = h
    stocks.value = list
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    ElMessage.error('加载行情失败，请确认后端已启动')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <el-card shadow="never">
    <template #header>
      <div class="toolbar">
        <div class="title">
          行情列表
          <el-tag v-if="health" type="success" size="small">{{ health.provider }}</el-tag>
        </div>
        <div class="actions">
          <span v-if="health" class="version">v{{ health.version }}</span>
          <el-button type="primary" size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>
    </template>

    <el-alert
      v-if="error"
      :title="error"
      type="error"
      :closable="false"
      show-icon
      style="margin-bottom: 12px"
    />

    <el-table v-loading="loading" :data="stocks" stripe>
      <el-table-column prop="symbol" label="代码" width="140" />
      <el-table-column prop="name" label="名称" min-width="120" />
      <el-table-column prop="price" label="最新价" width="120" align="right" />
      <el-table-column label="涨跌幅" width="120" align="right">
        <template #default="{ row }">
          <span :class="row.change_pct >= 0 ? 'up' : 'down'">
            {{ row.change_pct >= 0 ? '+' : '' }}{{ row.change_pct }}%
          </span>
        </template>
      </el-table-column>
    </el-table>
  </el-card>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
}

.actions {
  display: flex;
  align-items: center;
  gap: 12px;
}

.version {
  color: #909399;
  font-size: 12px;
}

.up {
  color: #f56c6c;
}

.down {
  color: #67c23a;
}
</style>
