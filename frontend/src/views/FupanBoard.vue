<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type NoteQuestion, type NoteStatement } from '../api/client'

const questions = ref<NoteQuestion[]>([])
const statements = ref<NoteStatement[]>([])
const loading = ref(false)
const error = ref('')

const questionText = ref('')
const questionStars = ref(3)
const statementText = ref('')
const submitting = ref(false)

const starsFilter = ref<number | null>(null)
const starOptions = [
  { value: null, label: '全部' },
  { value: 5, label: '5 星' },
  { value: 4, label: '4 星' },
  { value: 3, label: '3 星' },
  { value: 2, label: '2 星' },
  { value: 1, label: '1 星' },
]

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [qs, ss] = await Promise.all([api.listQuestions(), api.listStatements()])
    questions.value = qs
    statements.value = ss
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    ElMessage.error('加载复盘记录失败，请确认后端已启动')
  } finally {
    loading.value = false
  }
}

onMounted(load)

const filteredQuestions = computed(() =>
  starsFilter.value === null
    ? questions.value
    : questions.value.filter((q) => q.stars === starsFilter.value)
)

const statementGroups = computed(() => {
  const map = new Map<string, NoteStatement[]>()
  for (const s of statements.value) {
    const list = map.get(s.date)
    if (list) list.push(s)
    else map.set(s.date, [s])
  }
  return [...map.entries()].map(([date, items]) => ({
    date,
    items: [...items].sort((a, b) => a.time.localeCompare(b.time) || a.id - b.id),
  }))
})

const statementCount = computed(() => statements.value.length)

function starText(stars: number) {
  return `${'★'.repeat(stars)}${'☆'.repeat(Math.max(0, 5 - stars))}`
}

async function submitQuestion() {
  const content = questionText.value.trim()
  if (!content) {
    ElMessage.warning('请先写下问题')
    return
  }
  submitting.value = true
  try {
    await api.createQuestion({ content, stars: questionStars.value })
    questionText.value = ''
    questionStars.value = 3
    await load()
    ElMessage.success('问题已记录')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : String(e))
  } finally {
    submitting.value = false
  }
}

async function submitStatement() {
  const content = statementText.value.trim()
  if (!content) {
    ElMessage.warning('请先写下陈述')
    return
  }
  submitting.value = true
  try {
    await api.createStatement({ content })
    statementText.value = ''
    await load()
    ElMessage.success('陈述已记录')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : String(e))
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="board">
    <div class="board-head">
      <div>
        <h2>复盘记录</h2>
        <p class="sub">
          问题只记不答<span class="sep">·</span>陈述按日期归档<span class="sep">·</span>
          不做总结与点评
        </p>
      </div>

      <div class="totals">
        <span class="total"><b>{{ questions.length }}</b>个问题</span>
        <span class="total"><b>{{ statementCount }}</b>条陈述</span>
      </div>
    </div>

    <div v-if="error" class="error-banner">
      <strong>接口异常</strong>
      <span>{{ error }}</span>
    </div>

    <div class="entry">
      <div class="panel entry-card">
        <div class="panel-head">
          <div class="panel-title">记录问题</div>
          <div class="panel-meta">编号自动顺延</div>
        </div>

        <div class="entry-body">
          <textarea
            v-model="questionText"
            class="input"
            rows="4"
            placeholder="把问题精炼成一句或一段话，例如：今天的赚钱效应是在扩散还是在收缩？"
          ></textarea>

          <div class="entry-foot">
            <div class="stars">
              <span class="stars-cap">重要程度</span>
              <button
                v-for="n in 5"
                :key="n"
                class="star-btn"
                :class="{ on: n <= questionStars }"
                :title="`${n} 星`"
                @click="questionStars = n"
              >
                ★
              </button>
            </div>

            <button class="btn" :disabled="submitting" @click="submitQuestion">记入清单</button>
          </div>
        </div>
      </div>

      <div class="panel entry-card">
        <div class="panel-head">
          <div class="panel-title">记录每日陈述</div>
          <div class="panel-meta">时间取当前</div>
        </div>

        <div class="entry-body">
          <textarea
            v-model="statementText"
            class="input"
            rows="4"
            placeholder="记录今天对行情的认识与事实陈述，例如：今天开盘，某只票出异动……"
          ></textarea>

          <div class="entry-foot end">
            <button class="btn" :disabled="submitting" @click="submitStatement">追加陈述</button>
          </div>
        </div>
      </div>
    </div>

    <div class="grid">
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">问题清单</div>
          <div class="panel-meta">{{ filteredQuestions.length }} 条</div>
        </div>

        <div class="filters">
          <button
            v-for="opt in starOptions"
            :key="String(opt.value)"
            class="chip"
            :class="{ on: starsFilter === opt.value }"
            @click="starsFilter = opt.value"
          >
            {{ opt.label }}
          </button>
        </div>

        <div class="q-list">
          <article v-for="q in filteredQuestions" :key="q.code" class="q-item">
            <div class="q-head">
              <span class="q-code">{{ q.code }}</span>
              <span class="q-stars" :class="`s${q.stars}`">{{ starText(q.stars) }}</span>
              <span class="q-date">{{ q.date }}</span>
            </div>
            <p class="q-text">{{ q.content }}</p>
          </article>

          <div v-if="!filteredQuestions.length" class="empty">
            {{ questions.length ? '该星级下没有问题' : '暂无问题记录' }}
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">每日陈述</div>
          <div class="panel-meta">按日期倒序</div>
        </div>

        <div class="s-list">
          <div v-for="group in statementGroups" :key="group.date" class="s-group">
            <div class="s-date">
              <span>{{ group.date }}</span>
              <i></i>
            </div>

            <article v-for="(s, i) in group.items" :key="s.id" class="s-item">
              <div class="s-head">
                <span class="s-no">第 {{ i + 1 }} 条</span>
                <span class="s-time">{{ s.time }}</span>
              </div>
              <p class="s-text">{{ s.content }}</p>
            </article>
          </div>

          <div v-if="!statementGroups.length" class="empty">暂无陈述记录</div>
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

.sub .sep {
  margin: 0 8px;
  opacity: 0.7;
}

.totals {
  display: flex;
  gap: 10px;
}

.total {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.9);
  font-size: 12px;
  color: var(--text-3);
}

.total b {
  font-size: 18px;
  font-variant-numeric: tabular-nums;
  color: var(--text);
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

/* ---------- 面板通用 ---------- */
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

/* ---------- 录入区 ---------- */
.entry {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.entry-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px 20px;
}

.input {
  width: 100%;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 12px;
  outline: none;
  resize: vertical;
  min-height: 96px;
  background: rgba(255, 255, 255, 0.96);
  color: var(--text);
  font-family: inherit;
  font-size: 13.5px;
  line-height: 1.7;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.input::placeholder {
  color: var(--text-3);
}

.input:focus {
  border-color: rgba(56, 191, 124, 0.55);
  box-shadow: 0 0 0 3px rgba(56, 191, 124, 0.18);
}

.entry-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.entry-foot.end {
  justify-content: flex-end;
}

.stars {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.stars-cap {
  margin-right: 8px;
  font-size: 12px;
  color: var(--text-3);
}

.star-btn {
  padding: 0 2px;
  border: none;
  background: none;
  color: #c3d8cc;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  transition: color 0.15s, transform 0.15s;
}

.star-btn:hover {
  transform: translateY(-1px);
}

.star-btn.on {
  color: #efb03c;
}

.btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 20px;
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

/* ---------- 列表区 ---------- */
.grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  gap: 16px;
  align-items: start;
}

.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 14px 20px 0;
}

.chip {
  padding: 5px 12px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.7);
  color: var(--text-2);
  font-size: 12px;
  cursor: pointer;
  transition: background 0.18s, color 0.18s, border-color 0.18s;
}

.chip:hover {
  border-color: rgba(56, 191, 124, 0.45);
  color: var(--text);
}

.chip.on {
  border-color: rgba(56, 191, 124, 0.6);
  background: rgba(56, 191, 124, 0.16);
  color: #227a53;
  font-weight: 600;
}

.q-list {
  max-height: 720px;
  overflow-y: auto;
  padding: 14px 20px 20px;
}

.q-item {
  padding: 13px 15px;
  border: 1px solid rgba(56, 150, 110, 0.16);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.72);
  transition: border-color 0.2s, background 0.2s;
}

.q-item + .q-item {
  margin-top: 10px;
}

.q-item:hover {
  border-color: rgba(56, 191, 124, 0.42);
  background: rgba(255, 255, 255, 0.92);
}

.q-head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.q-code {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: #227a53;
}

.q-stars {
  font-size: 12px;
  letter-spacing: 0.06em;
  color: #efb03c;
}

.q-stars.s5,
.q-stars.s4 {
  color: #e08d2e;
}

.q-date {
  margin-left: auto;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 11px;
  color: var(--text-3);
}

.q-text {
  margin: 9px 0 0;
  font-size: 13.5px;
  line-height: 1.78;
  color: var(--text);
  white-space: pre-wrap;
}

/* ---------- 每日陈述 ---------- */
.s-list {
  max-height: 720px;
  overflow-y: auto;
  padding: 16px 20px 20px;
}

.s-group + .s-group {
  margin-top: 18px;
}

.s-date {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-size: 12px;
  letter-spacing: 0.06em;
  color: #4f7a6b;
}

.s-date i {
  flex: 1;
  height: 1px;
  background: linear-gradient(90deg, rgba(56, 150, 110, 0.32), transparent);
}

.s-item {
  padding: 13px 15px;
  border: 1px solid rgba(56, 150, 110, 0.16);
  border-left: 3px solid rgba(56, 191, 124, 0.5);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.72);
}

.s-item + .s-item {
  margin-top: 10px;
}

.s-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11.5px;
  color: var(--text-3);
}

.s-no {
  letter-spacing: 0.08em;
  color: #4f7a6b;
}

.s-time {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
}

.s-text {
  margin: 8px 0 0;
  font-size: 13.5px;
  line-height: 1.82;
  color: var(--text);
  white-space: pre-wrap;
}

.empty {
  padding: 42px 20px;
  text-align: center;
  color: var(--text-3);
  font-size: 13px;
}

@media (max-width: 1240px) {
  .entry,
  .grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .q-list,
  .s-list {
    max-height: none;
  }
}

@media (max-width: 640px) {
  h2 {
    font-size: 23px;
  }

  .entry-foot {
    flex-wrap: wrap;
  }
}
</style>
