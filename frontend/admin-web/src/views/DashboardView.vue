<template>
  <div>
    <!-- Section 3.9: 下拉框联动年月选择框，固定在页面上方 -->
    <div class="sticky-filter-bar">
      <a-space wrap style="width: 100%; justify-content: space-between">
        <a-space wrap>
          <span style="font-weight: 600">统计年月：</span>
          <a-select v-model:value="filters.year" style="width: 110px" @change="loadStats">
            <a-select-option value="">全部年份</a-select-option>
            <a-select-option value="2026">2026 年</a-select-option>
            <a-select-option value="2025">2025 年</a-select-option>
          </a-select>
          <a-select v-model:value="filters.month" style="width: 110px" :disabled="!filters.year" @change="loadStats">
            <a-select-option value="">全年</a-select-option>
            <a-select-option v-for="m in 12" :key="m" :value="String(m).padStart(2, '0')">{{ m }} 月</a-select-option>
          </a-select>
          <a-select v-model:value="filters.project_id" placeholder="按项目筛选" allow-clear style="width: 220px" @change="onProjectChange">
            <a-select-option v-for="p in projects" :key="p.id" :value="p.id">{{ p.project_name }}</a-select-option>
          </a-select>
          <a-select v-model:value="filters.station_id" placeholder="按站点筛选" allow-clear style="width: 220px" @change="loadStats">
            <a-select-option v-for="s in filteredStations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
          </a-select>
        </a-space>
        <a-space>
          <a-button @click="loadStats">刷新看板</a-button>
          <a-button type="primary" @click="exportStats">导出统计 Excel</a-button>
        </a-space>
      </a-space>
    </div>

    <!-- AI 自然语言统计解读（浅色卡片样式，统一视觉） -->
    <a-alert
      type="info"
      show-icon
      style="margin-bottom: 16px; border-radius: 10px"
      :message="stats.ai_interpretation || '正在加载运维数据分析...'"
    />

    <!-- KPI 卡片 -->
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="12" :md="6">
        <a-card class="kpi-card"><a-statistic title="工单总数" :value="stats.summary.total_orders" suffix="单" /></a-card>
      </a-col>
      <a-col :xs="12" :md="6">
        <a-card class="kpi-card"><a-statistic title="待办工单" :value="stats.summary.pending_orders" suffix="单" :value-style="{ color: '#d97706' }" /></a-card>
      </a-col>
      <a-col :xs="12" :md="6">
        <a-card class="kpi-card"><a-statistic title="已办工单 / 完成率" :value="stats.summary.completion_rate" suffix="%" :value-style="{ color: '#16a34a' }" /></a-card>
      </a-col>
      <a-col :xs="12" :md="6">
        <a-card class="kpi-card"><a-statistic title="逾期率 / 危急故障" :value="stats.summary.overdue_rate" suffix="%" :value-style="{ color: '#dc2626' }" /></a-card>
      </a-col>
    </a-row>

    <!-- 图表区域：5 种工单数量分布 + 近 14 日充放电与完成率趋势 -->
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="24" :lg="10">
        <div class="page-card">
          <h3 style="margin-top: 0">五类工单数量分布（巡视/特巡/消缺/设备检查/其他）</h3>
          <div ref="pieRef" style="height: 310px"></div>
        </div>
      </a-col>
      <a-col :xs="24" :lg="14">
        <div class="page-card">
          <h3 style="margin-top: 0">近 14 日光储充放电量与工单完成率趋势</h3>
          <div ref="trendRef" style="height: 310px"></div>
        </div>
      </a-col>
    </a-row>

    <!-- 项目工单排名 + 站点消缺工单排名 -->
    <a-row :gutter="16">
      <a-col :xs="24" :lg="12">
        <div class="page-card">
          <h3 style="margin-top: 0">项目工单排名</h3>
          <a-table :dataSource="stats.project_ranking" :pagination="false" size="small" rowKey="name">
            <a-table-column title="排名" :customRender="({ index }) => index + 1" width="70" />
            <a-table-column title="项目名称" dataIndex="name" />
            <a-table-column title="工单数量" dataIndex="count" width="110">
              <template #default="{ text }"><a-tag color="blue">{{ text }} 单</a-tag></template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>
      <a-col :xs="24" :lg="12">
        <div class="page-card">
          <h3 style="margin-top: 0">站点消缺工单排名</h3>
          <a-table :dataSource="stats.station_defect_ranking" :pagination="false" size="small" rowKey="name">
            <a-table-column title="排名" :customRender="({ index }) => index + 1" width="70" />
            <a-table-column title="站点名称" dataIndex="name" />
            <a-table-column title="消缺工单数" dataIndex="count" width="120">
              <template #default="{ text }"><a-tag color="red">{{ text }} 单</a-tag></template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>
    </a-row>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import * as echarts from 'echarts'
import api, { downloadBlob } from '../api/client'

const filters = reactive({ year: '', month: '', project_id: undefined as string | undefined, station_id: undefined as string | undefined })
const projects = ref<any[]>([])
const stations = ref<any[]>([])
const stats = ref<any>({
  summary: { total_orders: 0, pending_orders: 0, completed_orders: 0, completion_rate: 0, overdue_rate: 0 },
  order_type_distribution: {},
  project_ranking: [],
  station_defect_ranking: [],
  daily_trend: [],
  ai_interpretation: '',
})
const pieRef = ref<HTMLElement>()
const trendRef = ref<HTMLElement>()
let pieChart: echarts.ECharts | null = null
let trendChart: echarts.ECharts | null = null

const filteredStations = computed(() =>
  filters.project_id ? stations.value.filter((s) => s.project_id === filters.project_id) : stations.value
)

function buildYearMonth() {
  if (!filters.year) return undefined
  return filters.month ? `${filters.year}-${filters.month}` : filters.year
}

function onProjectChange() {
  filters.station_id = undefined
  loadStats()
}

async function loadStats() {
  const { data } = await api.get('/admin/reports/statistics', {
    params: { year_month: buildYearMonth(), project_id: filters.project_id, station_id: filters.station_id },
  })
  stats.value = data
  await nextTick()
  renderCharts()
}

function renderCharts() {
  if (pieRef.value) {
    pieChart = pieChart || echarts.init(pieRef.value)
    const dist = stats.value.order_type_distribution || {}
    pieChart.setOption({
      tooltip: { trigger: 'item' },
      legend: { bottom: 0 },
      series: [
        {
          type: 'pie',
          radius: ['42%', '70%'],
          data: Object.keys(dist).map((k) => ({ name: k, value: dist[k] })),
          label: { formatter: '{b}: {c}单' },
        },
      ],
    })
  }
  if (trendRef.value) {
    trendChart = trendChart || echarts.init(trendRef.value)
    const tr = stats.value.daily_trend || []
    trendChart.setOption({
      tooltip: { trigger: 'axis' },
      legend: { data: ['充电量(MWh)', '储能放电(MWh)', '完成率(%)'] },
      xAxis: { type: 'category', data: tr.map((x: any) => x.date.slice(5)) },
      yAxis: [
        { type: 'value', name: 'MWh' },
        { type: 'value', name: '%', max: 100 },
      ],
      series: [
        { name: '充电量(MWh)', type: 'bar', data: tr.map((x: any) => +(x.energy_charge_kwh / 1000).toFixed(1)), itemStyle: { color: '#1677ff' } },
        { name: '储能放电(MWh)', type: 'bar', data: tr.map((x: any) => +(x.energy_discharge_kwh / 1000).toFixed(1)), itemStyle: { color: '#10b981' } },
        { name: '完成率(%)', type: 'line', yAxisIndex: 1, smooth: true, data: tr.map((x: any) => x.completion_rate), itemStyle: { color: '#f59e0b' } },
      ],
    })
  }
}

async function exportStats() {
  const ym = buildYearMonth() || 'all'
  const qs = new URLSearchParams()
  if (buildYearMonth()) qs.set('year_month', buildYearMonth()!)
  if (filters.project_id) qs.set('project_id', filters.project_id)
  if (filters.station_id) qs.set('station_id', filters.station_id)
  await downloadBlob(`/admin/reports/export?${qs.toString()}`, `运维统计报表_${ym}.xlsx`)
}

onMounted(async () => {
  const [pRes, sRes] = await Promise.all([api.get('/admin/projects'), api.get('/admin/stations')])
  projects.value = pRes.data.items || []
  stations.value = sRes.data.items || []
  await loadStats()
})
</script>
