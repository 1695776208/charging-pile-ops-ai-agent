<template>
  <div>
    <!-- 顶部控制与闭环快捷入口 -->
    <div class="page-card">
      <div class="section-heading" style="margin-bottom: 12px">
        <div>
          <span class="section-heading-title">员工 AI 高频提问洞察与知识盲区看板</span>
          <div class="section-heading-sub" style="margin-top: 4px">
            实时聚合双端 Copilot 多轮对话与 RAG V3 工具轨迹，定位一线高频痛点、知识库缺口与越权试探
          </div>
        </div>
        <a-space wrap>
          <a-radio-group v-model:value="channel" button-style="solid" size="small" @change="loadData">
            <a-radio-button value="">全部终端</a-radio-button>
            <a-radio-button value="h5">仅员工端 H5</a-radio-button>
            <a-radio-button value="admin">仅管理端 PC</a-radio-button>
          </a-radio-group>
          <a-button size="small" :loading="loading" @click="loadData">
            <template #icon><SyncOutlined /></template>
            刷新数据
          </a-button>
          <a-button size="small" type="primary" ghost @click="goSystemTab('kb')">去知识库补文档</a-button>
          <a-button size="small" @click="goSystemTab('exams')">下发专项考核</a-button>
        </a-space>
      </div>

      <!-- 4 项关键指标 -->
      <a-row :gutter="[12, 12]">
        <a-col :xs="12" :md="6">
          <div class="ins-metric">
            <div class="ins-label">累计 AI 提问量</div>
            <div class="ins-value">{{ kpis.total_questions }}</div>
            <div class="ins-sub">员工端 H5 贡献 {{ kpis.staff_questions }} 条（{{ kpis.active_staff_count }} 人活跃）</div>
          </div>
        </a-col>
        <a-col :xs="12" :md="6">
          <div class="ins-metric">
            <div class="ins-label">RAG 知识库命中率</div>
            <div class="ins-value ok">{{ kpis.rag_hit_rate_pct }}%</div>
            <div class="ins-sub">覆盖精确码快车道与并发混合精排</div>
          </div>
        </a-col>
        <a-col :xs="12" :md="6">
          <div class="ins-metric">
            <div class="ins-label">安全拒答 / 越权拦截</div>
            <div class="ins-value warn">{{ kpis.refusal_or_rbac_blocks }}</div>
            <div class="ins-sub">拦截库外幻觉与一线跨站越权查询</div>
          </div>
        </a-col>
        <a-col :xs="12" :md="6">
          <div class="ins-metric">
            <div class="ins-label">工具平均响应耗时</div>
            <div class="ins-value">{{ kpis.avg_tool_latency_ms }} <span class="ins-unit">ms</span></div>
            <div class="ins-sub">含 RAG V3、高德路线与 MCP 遥测</div>
          </div>
        </a-col>
      </a-row>
    </div>

    <!-- ECharts 可视化双图 -->
    <a-row :gutter="[16, 16]" style="margin-bottom: 16px">
      <a-col :xs="24" :lg="12">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">提问主题分布（洞察一线最常卡壳的场景）</span>
          </div>
          <div ref="catChartEl" style="height: 280px; width: 100%"></div>
        </div>
      </a-col>
      <a-col :xs="24" :lg="12">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">AI 工具与 RAG 路由调用热度</span>
          </div>
          <div ref="toolChartEl" style="height: 280px; width: 100%"></div>
        </div>
      </a-col>
    </a-row>

    <!-- 高频提问排行 + 知识盲区/越权拦截表 -->
    <a-row :gutter="[16, 16]">
      <a-col :xs="24" :xl="14">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">高频提问 Top 排行榜</span>
            <span class="section-heading-sub">自动去重归类，便于沉淀标准 SOP 或定向培训</span>
          </div>
          <a-table
            :dataSource="topQuestions"
            :loading="loading"
            rowKey="question"
            size="small"
            :pagination="{ pageSize: 8 }"
          >
            <a-table-column title="提问内容" dataIndex="question">
              <template #default="{ text }">
                <span style="color: #0f172a; font-weight: 500">{{ text }}</span>
              </template>
            </a-table-column>
            <a-table-column title="主题" dataIndex="category" width="120">
              <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
            </a-table-column>
            <a-table-column title="次数" dataIndex="count" width="66" align="center">
              <template #default="{ text }"><strong class="ins-num">{{ text }}</strong></template>
            </a-table-column>
            <a-table-column title="RAG 状态" dataIndex="rag_status" width="128">
              <template #default="{ text }">
                <a-tag :color="ragTagColor(text)" style="margin: 0">{{ text }}</a-tag>
              </template>
            </a-table-column>
            <a-table-column title="最近提问" width="120">
              <template #default="{ record }">
                <span style="font-size: 12px; color: #64748b">{{ record.last_user_name }}</span>
              </template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>

      <a-col :xs="24" :xl="10">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">知识盲区与越权拦截预警</span>
            <span class="section-heading-sub">0 命中拒答 / RBAC 拦截明细</span>
          </div>
          <a-empty v-if="!blindSpots.length && !loading" description="暂无知识盲区或越权拦截记录" />
          <a-table
            v-else
            :dataSource="blindSpots"
            :loading="loading"
            rowKey="created_at"
            size="small"
            :pagination="{ pageSize: 6 }"
          >
            <a-table-column title="触发问题" dataIndex="question">
              <template #default="{ record }">
                <div style="font-size: 12.5px; color: #0f172a; font-weight: 500">{{ record.question }}</div>
                <div style="font-size: 11.5px; color: #92400e; margin-top: 2px">{{ record.reason }}</div>
              </template>
            </a-table-column>
            <a-table-column title="来源" width="110">
              <template #default="{ record }">
                <div style="font-size: 12px">{{ record.user_name }}</div>
                <a-tag size="small" style="margin: 2px 0 0">{{ record.channel }}</a-tag>
              </template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>
    </a-row>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { SyncOutlined } from '@ant-design/icons-vue'
import * as echarts from 'echarts'
import api from '../api/client'

const router = useRouter()
const loading = ref(false)
const channel = ref('')

const kpis = reactive({
  total_questions: 0,
  staff_questions: 0,
  active_staff_count: 0,
  rag_hit_rate_pct: 100,
  refusal_or_rbac_blocks: 0,
  avg_tool_latency_ms: 0,
})
const categoryDist = ref<any[]>([])
const toolDist = ref<any[]>([])
const topQuestions = ref<any[]>([])
const blindSpots = ref<any[]>([])

const catChartEl = ref<HTMLElement | null>(null)
const toolChartEl = ref<HTMLElement | null>(null)
let catChart: echarts.ECharts | null = null
let toolChart: echarts.ECharts | null = null

function ragTagColor(st?: string) {
  if (st === '快车道精确命中') return 'success'
  if (st === '混合精排命中') return 'processing'
  if (st === '库外/越权安全拒答') return 'warning'
  return 'default'
}

function goSystemTab(tab: string) {
  router.push({ path: '/system-hub', query: { tab } })
}

function renderCharts() {
  if (catChartEl.value) {
    if (!catChart) catChart = echarts.init(catChartEl.value)
    const names = categoryDist.value.map((x) => x.name)
    const vals = categoryDist.value.map((x) => x.count)
    catChart.setOption({
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      grid: { left: 16, right: 20, top: 18, bottom: 26, containLabel: true },
      xAxis: {
        type: 'category',
        data: names.length ? names : ['暂无数据'],
        axisLabel: { color: '#475569', fontSize: 11, interval: 0, rotate: names.length > 5 ? 18 : 0 },
      },
      yAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#f1f5f9' } } },
      series: [
        {
          name: '提问次数',
          type: 'bar',
          barMaxWidth: 34,
          data: vals.length ? vals : [0],
          itemStyle: { color: '#2563eb', borderRadius: [5, 5, 0, 0] },
        },
      ],
    })
  }

  if (toolChartEl.value) {
    if (!toolChart) toolChart = echarts.init(toolChartEl.value)
    const items = [...toolDist.value].slice(0, 7).reverse()
    toolChart.setOption({
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params: any) => {
          const p = Array.isArray(params) ? params[0] : params
          const row = items[p.dataIndex]
          return row ? `${row.label}<br/>调用次数：${row.count} 次<br/>平均耗时：${row.avg_ms} ms` : ''
        },
      },
      grid: { left: 12, right: 26, top: 14, bottom: 18, containLabel: true },
      xAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#f1f5f9' } } },
      yAxis: {
        type: 'category',
        data: items.length ? items.map((x) => x.label) : ['暂无调用'],
        axisLabel: { color: '#334155', fontSize: 11.5 },
      },
      series: [
        {
          name: '调用次数',
          type: 'bar',
          barMaxWidth: 22,
          data: items.length ? items.map((x) => x.count) : [0],
          itemStyle: { color: '#0f766e', borderRadius: [0, 5, 5, 0] },
        },
      ],
    })
  }
}

function handleResize() {
  catChart?.resize()
  toolChart?.resize()
}

async function loadData() {
  loading.value = true
  try {
    const { data } = await api.get('/ai/copilot/analytics', {
      params: { channel: channel.value || undefined },
    })
    Object.assign(kpis, data.kpis || {})
    categoryDist.value = data.category_distribution || []
    toolDist.value = data.tool_usage_distribution || []
    topQuestions.value = data.top_questions || []
    blindSpots.value = data.blind_spots || []
    await nextTick()
    renderCharts()
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadData()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  catChart?.dispose()
  toolChart?.dispose()
})
</script>

<style scoped>
.ins-metric {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px 14px;
}
.ins-label {
  font-size: 12px;
  color: #64748b;
}
.ins-value {
  font-size: 24px;
  font-weight: 700;
  color: #0f172a;
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
}
.ins-value.ok {
  color: #047857;
}
.ins-value.warn {
  color: #b45309;
}
.ins-unit {
  font-size: 13px;
  font-weight: 500;
  color: #64748b;
}
.ins-sub {
  font-size: 11.5px;
  color: #64748b;
  margin-top: 4px;
}
.ins-num {
  font-variant-numeric: tabular-nums;
}
</style>
