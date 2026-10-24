<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'

import AppIcon from '@/components/AppIcon.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import {
  conversationTrend,
  files,
  overviewStats,
  PARSE_STATUS,
  recentFiles,
  recentTasks,
  services,
  TASK_STATUS,
  TASK_TYPE_LABELS,
  taskStats,
} from '@/mock/db'
import { currentUser } from '@/utils/auth'
import { formatBytes, relativeTime } from '@/utils/format'

const router = useRouter()
const user = currentUser()

const stats = computed(() => overviewStats())
const taskStat = computed(() => taskStats())
const taskList = computed(() => recentTasks())
const fileList = computed(() => recentFiles())

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return '夜深了'
  if (hour < 12) return '上午好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

const today = computed(() =>
  new Date().toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' })
)

const maxTrend = computed(() => Math.max(...conversationTrend.map((item) => item.value), 1))

const distribution = computed(() => {
  const total = Math.max(1, taskStat.value.total)
  return [
    { key: 'finished', label: '已完成', value: taskStat.value.finished, color: '#2f8f6b' },
    { key: 'running', label: '运行中', value: taskStat.value.running, color: '#c4862c' },
    { key: 'waitting', label: '排队中', value: taskStat.value.waitting, color: '#9aa7b6' },
    { key: 'error', label: '失败', value: taskStat.value.error, color: '#c25c53' },
  ].map((item) => ({ ...item, percent: Math.round((item.value / total) * 100) }))
})

const fileStatus = computed(() => {
  const parsed = files.filter((item) => item.parseStatus === 'parsed').length
  const pending = files.filter((item) => item.parseStatus === 'pending').length
  const parsing = files.filter((item) => item.parseStatus === 'parsing').length
  const failed = files.filter((item) => item.parseStatus === 'failed').length
  return { parsed, pending, parsing, failed }
})

const onlineServices = computed(() => services.filter((item) => item.status === 'online').length)

const quickActions = [
  { label: '发起对话', desc: '向知识库提问', icon: 'chat', to: '/chat' },
  { label: '上传文档', desc: '扩充知识库', icon: 'upload', to: '/admin/knowledge' },
  { label: '新建任务', desc: '解析或同步', icon: 'tasks', to: '/admin/tasks' },
]
</script>

<template>
  <div>
    <section class="hero">
      <div class="hero-copy">
        <p class="hero-kicker">{{ today }}</p>
        <h1 class="hero-title">{{ greeting }}，{{ user.name }}</h1>
        <p class="hero-desc">
          知识库共有 <strong>{{ stats.files }}</strong> 份文档、<strong>{{ stats.chunks.toLocaleString() }}</strong> 个片段；
          今日已产生 <strong>{{ stats.todayConversations }}</strong> 次问答，<strong>{{ stats.runningTasks }}</strong> 个任务正在执行。
        </p>
        <div class="hero-tags">
          <span class="hero-tag"><span class="live-dot"></span> 4 项服务在线</span>
          <span class="hero-tag">演示数据 · 未连接后端</span>
        </div>
      </div>
      <div class="hero-actions">
        <button
          v-for="action in quickActions"
          :key="action.label"
          class="quick-action"
          type="button"
          @click="router.push(action.to)"
        >
          <span class="quick-icon"><AppIcon :name="action.icon" :size="17" /></span>
          <span class="quick-text">
            <strong>{{ action.label }}</strong>
            <small>{{ action.desc }}</small>
          </span>
          <AppIcon class="quick-arrow" name="arrowRight" :size="15" />
        </button>
      </div>
    </section>

    <div class="stat-grid overview-stats">
      <StatCard
        label="知识文档"
        :value="stats.files"
        unit="份"
        :hint="`${fileStatus.parsed} 份已解析`"
        icon="book"
      />
      <StatCard
        label="问答次数"
        :value="stats.todayConversations"
        unit="次"
        trend="+12.4%"
        hint="较昨日"
        icon="chat"
        tone="blue"
      />
      <StatCard
        label="任务成功率"
        :value="stats.taskRate"
        unit="%"
        :hint="`失败 ${taskStat.error} 个`"
        icon="chart"
        tone="violet"
      />
      <StatCard
        label="存储占用"
        :value="formatBytes(stats.storage)"
        :hint="`${stats.activeUsers} 个活跃账号`"
        icon="database"
        tone="amber"
      />
    </div>

    <div class="overview-grid">
      <section class="card trend-card">
        <div class="card-head">
          <div>
            <div class="card-title">近 14 天问答趋势</div>
            <div class="card-sub">按天统计的对话轮次</div>
          </div>
          <span class="badge badge--teal" :dot="false">日均 {{ Math.round(conversationTrend.reduce((sum, item) => sum + item.value, 0) / conversationTrend.length) }}</span>
        </div>
        <div class="card-body">
          <div class="chart">
            <div v-for="item in conversationTrend" :key="item.label" class="chart-col">
              <div class="chart-bar-wrap">
                <span
                  class="chart-bar"
                  :style="{ height: `${Math.max(6, (item.value / maxTrend) * 100)}%` }"
                  :title="`${item.label} · ${item.value} 次`"
                ></span>
              </div>
              <span class="chart-label">{{ item.label }}</span>
            </div>
          </div>
        </div>
      </section>

      <section class="card dist-card">
        <div class="card-head">
          <div>
            <div class="card-title">任务状态分布</div>
            <div class="card-sub">共 {{ taskStat.total }} 个任务</div>
          </div>
          <AppIcon name="tasks" :size="17" class="muted" />
        </div>
        <div class="card-body">
          <div class="dist-bar">
            <span
              v-for="item in distribution"
              :key="item.key"
              :style="{ width: `${item.percent}%`, background: item.color }"
              :title="`${item.label} ${item.value}`"
            ></span>
          </div>
          <ul class="dist-legend">
            <li v-for="item in distribution" :key="item.key">
              <span class="legend-dot" :style="{ background: item.color }"></span>
              <span class="legend-label">{{ item.label }}</span>
              <span class="legend-value">{{ item.value }}</span>
              <span class="legend-percent">{{ item.percent }}%</span>
            </li>
          </ul>
          <button class="link-btn dist-link" type="button" @click="router.push('/admin/tasks')">
            查看全部任务
            <AppIcon name="arrowRight" :size="13" />
          </button>
        </div>
      </section>
    </div>

    <div class="overview-grid even">
      <section class="card">
        <div class="card-head">
          <div>
            <div class="card-title">最近任务</div>
            <div class="card-sub">解析、同步与报告任务</div>
          </div>
          <button class="link-btn" type="button" @click="router.push('/admin/tasks')">全部</button>
        </div>
        <div class="table-wrap">
          <table class="data-table compact">
            <thead>
              <tr>
                <th>任务</th>
                <th>状态</th>
                <th>进度</th>
                <th class="num">时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="task in taskList" :key="task.id">
                <td>
                  <div class="cell-stack">
                    <span class="cell-title">{{ task.name }}</span>
                    <span class="cell-sub">{{ TASK_TYPE_LABELS[task.type] || task.type }}</span>
                  </div>
                </td>
                <td>
                  <StatusBadge :tone="TASK_STATUS[task.status].tone">{{ TASK_STATUS[task.status].label }}</StatusBadge>
                </td>
                <td>
                  <ProgressBar
                    v-if="task.status !== 'waitting'"
                    :value="task.progress"
                    :tone="TASK_STATUS[task.status].progressTone"
                    :show-value="false"
                  />
                  <span v-else class="muted">—</span>
                </td>
                <td class="num muted">{{ relativeTime(task.createdAt) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div>
            <div class="card-title">知识库动态</div>
            <div class="card-sub">最近上传的文档</div>
          </div>
          <button class="link-btn" type="button" @click="router.push('/admin/knowledge')">全部</button>
        </div>
        <div class="card-body file-feed">
          <button
            v-for="file in fileList"
            :key="file.id"
            class="feed-item"
            type="button"
            @click="router.push('/admin/knowledge')"
          >
            <span class="file-mark" :class="file.ext">{{ file.ext }}</span>
            <span class="feed-text">
              <span class="feed-name">{{ file.name }}</span>
              <span class="feed-meta">{{ file.owner }} · {{ relativeTime(file.createdAt) }}</span>
            </span>
            <StatusBadge :tone="PARSE_STATUS[file.parseStatus].tone" :dot="false">
              {{ PARSE_STATUS[file.parseStatus].label }}
            </StatusBadge>
          </button>
        </div>
      </section>
    </div>

    <section class="card services-card">
      <div class="card-head">
        <div>
          <div class="card-title">依赖服务</div>
          <div class="card-sub">数据库、缓存、向量库与图数据库的连接状态</div>
        </div>
        <span class="badge badge--green">
          <span class="dot"></span>
          {{ onlineServices }} 正常 · {{ services.length - onlineServices }} 降级
        </span>
      </div>
      <div class="card-body services-grid">
        <article v-for="service in services" :key="service.name" class="service-item">
          <div class="service-head">
            <span class="service-name">{{ service.name }}</span>
            <span class="service-dot" :class="service.status"></span>
          </div>
          <div class="service-desc">{{ service.desc }}</div>
          <div class="service-meta">
            <span>{{ service.status === 'online' ? '在线' : '降级' }}</span>
            <span class="mono">{{ service.latency }} ms</span>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
.hero {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 26px 28px;
  overflow: hidden;
  border-radius: var(--radius-xl);
  color: #fff;
  background: linear-gradient(120deg, var(--navy-900) 0%, var(--navy-800) 52%, #205a5c 100%);
  box-shadow: 0 18px 40px rgba(16, 34, 52, 0.18);
}

.hero::after {
  content: '';
  position: absolute;
  top: -60px;
  right: 16%;
  width: 220px;
  height: 220px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(122, 210, 193, 0.22), transparent 68%);
}

.hero-copy {
  position: relative;
  z-index: 1;
  max-width: 620px;
}

.hero-kicker {
  color: rgba(255, 255, 255, 0.5);
  font-size: 11px;
  letter-spacing: 0.08em;
}

.hero-title {
  margin: 8px 0 8px;
  font-size: 25px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.hero-desc {
  color: rgba(255, 255, 255, 0.64);
  font-size: 12.5px;
  line-height: 1.8;
}

.hero-desc strong {
  color: #9fe0d1;
  font-weight: 700;
}

.hero-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.hero-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  color: rgba(255, 255, 255, 0.72);
  font-size: 10.5px;
}

.hero-actions {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 236px;
  flex: none;
}

.quick-action {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 12px;
  color: #fff;
  background: rgba(255, 255, 255, 0.07);
  text-align: left;
  transition: background 0.16s var(--ease), transform 0.16s var(--ease);
}

.quick-action:hover {
  background: rgba(255, 255, 255, 0.14);
  transform: translateX(2px);
}

.quick-icon {
  display: grid;
  width: 30px;
  height: 30px;
  flex: none;
  place-items: center;
  border-radius: 9px;
  color: #9fe0d1;
  background: rgba(159, 224, 209, 0.14);
}

.quick-text {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 1px;
}

.quick-text strong {
  font-size: 12.5px;
}

.quick-text small {
  color: rgba(255, 255, 255, 0.46);
  font-size: 10.5px;
}

.quick-arrow {
  color: rgba(255, 255, 255, 0.34);
}

.overview-stats {
  margin-top: 16px;
}

.overview-grid {
  display: grid;
  grid-template-columns: 1.55fr 1fr;
  gap: 16px;
  margin-top: 16px;
}

.overview-grid.even {
  grid-template-columns: 1fr 1fr;
}

/* 柱状图 */
.chart {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  height: 170px;
  padding-top: 8px;
}

.chart-col {
  display: flex;
  height: 100%;
  flex: 1;
  flex-direction: column;
  gap: 7px;
}

.chart-bar-wrap {
  display: flex;
  flex: 1;
  align-items: flex-end;
}

.chart-bar {
  width: 100%;
  border-radius: 5px 5px 3px 3px;
  background: linear-gradient(180deg, #5fb3a6, #2f9486);
  opacity: 0.85;
  transition: opacity 0.16s var(--ease), transform 0.16s var(--ease);
}

.chart-col:hover .chart-bar {
  opacity: 1;
  transform: scaleY(1.02);
}

.chart-label {
  color: var(--ink-300);
  font-size: 9.5px;
  text-align: center;
  white-space: nowrap;
}

/* 分布 */
.dist-bar {
  display: flex;
  height: 10px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--surface-3);
}

.dist-bar span {
  height: 100%;
}

.dist-legend {
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin-top: 16px;
}

.dist-legend li {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.legend-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.legend-label {
  flex: 1;
  color: var(--ink-500);
}

.legend-value {
  color: var(--ink-900);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.legend-percent {
  min-width: 38px;
  color: var(--ink-300);
  font-size: 11px;
  text-align: right;
}

.dist-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 16px;
}

/* 文档动态 */
.file-feed {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px 12px;
}

.feed-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 10px;
  text-align: left;
  transition: background 0.14s var(--ease);
}

.feed-item:hover {
  background: var(--surface-2);
}

.feed-text {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 1px;
}

.feed-name {
  overflow: hidden;
  color: var(--ink-700);
  font-size: 12px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.feed-meta {
  color: var(--ink-300);
  font-size: 10.5px;
}

/* 服务 */
.services-card {
  margin-top: 16px;
}

.services-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.service-item {
  padding: 13px 14px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface-2);
}

.service-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.service-name {
  color: var(--ink-900);
  font-size: 12.5px;
  font-weight: 700;
}

.service-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--green-500);
  box-shadow: 0 0 0 3px rgba(47, 143, 107, 0.12);
}

.service-dot.degraded {
  background: var(--amber-500);
  box-shadow: 0 0 0 3px rgba(196, 134, 44, 0.14);
}

.service-desc {
  margin-top: 4px;
  color: var(--ink-400);
  font-size: 10.5px;
}

.service-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 8px;
  color: var(--ink-300);
  font-size: 10.5px;
}

.data-table.compact thead th,
.data-table.compact tbody td {
  padding: 9px 14px;
}

@media (max-width: 1180px) {
  .overview-grid,
  .overview-grid.even {
    grid-template-columns: 1fr;
  }

  .services-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 860px) {
  .hero {
    flex-direction: column;
    align-items: flex-start;
  }

  .hero-actions {
    width: 100%;
  }
}

@media (max-width: 560px) {
  .services-grid {
    grid-template-columns: 1fr;
  }

  .chart-label:nth-child(even) {
    display: none;
  }
}
</style>
