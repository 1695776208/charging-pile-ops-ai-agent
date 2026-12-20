<template>
  <div>
    <!-- 智能主动提醒条：高温/寒潮高峰特巡预警 + 每半月周期巡检提醒 + 待派工单池（确认派发后自动消退） -->
    <div v-if="wb.advisories?.length" class="advisory-strip">
      <div
        v-for="adv in wb.advisories"
        :key="adv.id"
        class="advisory-item"
        :class="`adv-${adv.level || 'info'}`"
      >
        <div style="flex: 1; min-width: 240px">
          <a-tag :color="adv.level === 'error' ? 'red' : (adv.level === 'warning' ? 'orange' : 'blue')" style="font-weight: 600">
            {{ adv.tag }}
          </a-tag>
          <span class="adv-title">{{ adv.title }}</span>
        </div>
        <a-button
          size="small"
          type="primary"
          :danger="adv.level === 'error'"
          @click="jumpWithPreset(adv.preset)"
        >
          ✨ {{ adv.action_label }}
        </a-button>
      </div>
    </div>
    <a-alert
      v-else
      type="success"
      show-icon
      style="margin-bottom: 16px; border-radius: 10px"
      message="本期半月周期巡检、高温/寒潮高峰特巡及待派单已全部确认派发完毕，各场站运行平稳！"
    />

    <!-- 第一行：4 张参考图风格 KPI 卡片（点击直接跳转处理） -->
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="router.push('/work-orders')">
          <div style="display: flex; align-items: center; gap: 14px">
            <div class="kpi-icon-box" style="background: #eff6ff; color: #2563eb">
              <FileTextOutlined />
            </div>
            <div>
              <div style="font-size: 28px; font-weight: 700; line-height: 1.1; color: #0f172a">{{ wb.kpis.total_orders }}</div>
              <div style="font-size: 13px; color: #64748b; margin-top: 4px">工单总数</div>
            </div>
          </div>
          <div style="font-size: 12px; color: #94a3b8; margin-top: 12px">全平台 8 座场站 · 12 名运维师傅</div>
        </div>
      </a-col>

      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="router.push(wb.kpis.unassigned_orders > 0 ? '/ai-schedule' : '/work-orders')">
          <div style="display: flex; align-items: center; gap: 14px">
            <div class="kpi-icon-box" style="background: #fefce8; color: #d97706">
              <WarningOutlined />
            </div>
            <div>
              <div style="font-size: 28px; font-weight: 700; line-height: 1.1; color: #0f172a">{{ wb.kpis.pending_orders }}</div>
              <div style="font-size: 13px; color: #64748b; margin-top: 4px">待办工单</div>
            </div>
          </div>
          <div style="font-size: 12px; color: #64748b; margin-top: 12px">
            待派单 <b style="color: #7c3aed">{{ wb.kpis.unassigned_orders || 0 }}</b>
            <span style="margin: 0 6px; color: #cbd5e1">·</span>
            紧急 <b style="color: #ea580c">{{ wb.kpis.urgent_orders }}</b>
            <span style="margin: 0 6px; color: #cbd5e1">·</span>
            逾期 <b style="color: #dc2626">{{ wb.kpis.overdue_orders }}</b>
          </div>
        </div>
      </a-col>

      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="router.push('/work-orders?status=已完成')">
          <div style="display: flex; align-items: center; gap: 14px">
            <div class="kpi-icon-box" style="background: #f0fdf4; color: #16a34a">
              <CheckCircleOutlined />
            </div>
            <div>
              <div style="font-size: 28px; font-weight: 700; line-height: 1.1; color: #0f172a">{{ wb.kpis.completed_orders }}</div>
              <div style="font-size: 13px; color: #64748b; margin-top: 4px">已办工单</div>
            </div>
          </div>
          <div style="font-size: 12px; color: #94a3b8; margin-top: 12px">完成率 {{ wb.kpis.completion_rate }}%</div>
        </div>
      </a-col>

      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="router.push('/faults')">
          <div style="display: flex; align-items: center; gap: 14px">
            <div class="kpi-icon-box" style="background: #fef2f2; color: #dc2626">
              <AlertOutlined />
            </div>
            <div>
              <div style="font-size: 28px; font-weight: 700; line-height: 1.1; color: #0f172a">{{ wb.kpis.pending_faults }}</div>
              <div style="font-size: 13px; color: #64748b; margin-top: 4px">待核查故障</div>
            </div>
          </div>
          <div style="font-size: 12px; color: #94a3b8; margin-top: 12px">
            累计 {{ wb.kpis.total_faults }} · 核查率 {{ wb.kpis.verify_rate }}%
          </div>
        </div>
      </a-col>
    </a-row>

    <!-- 第二行：左 工单类型分布环形图 + 右 作业任务执行柱状图 -->
    <a-row :gutter="16">
      <a-col :xs="24" :lg="10">
        <div class="page-card">
          <div class="section-heading">
            <span class="section-heading-title">工单类型分布</span>
            <span class="section-heading-sub">5 种工单类型</span>
          </div>
          <div ref="donutRef" style="height: 290px"></div>
        </div>
      </a-col>

      <a-col :xs="24" :lg="14">
        <div class="page-card">
          <div class="section-heading">
            <span class="section-heading-title">现场巡检任务执行进度</span>
            <span class="section-heading-sub">一线师傅手机端实时同步</span>
          </div>
          <div ref="barRef" style="height: 290px"></div>
        </div>
      </a-col>
    </a-row>

    <!-- 第三行：项目工单排名 + 站点消缺工单排名 -->
    <a-row :gutter="16">
      <a-col :xs="24" :lg="12">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">项目工单排名</span>
            <span class="section-heading-sub">按工单总数</span>
          </div>
          <a-table :dataSource="wb.project_ranking" :pagination="false" size="middle" rowKey="name">
            <a-table-column title="排名" width="76">
              <template #default="{ index }">
                <span class="rank-badge" :class="`rank-${index + 1}`">{{ index + 1 }}</span>
              </template>
            </a-table-column>
            <a-table-column title="项目" dataIndex="name" />
            <a-table-column title="工单数" dataIndex="count" width="90" />
            <a-table-column title="完成率" dataIndex="completion_rate" width="100">
              <template #default="{ text }">{{ text }}%</template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>

      <a-col :xs="24" :lg="12">
        <div class="page-card" style="margin-bottom: 0">
          <div class="section-heading">
            <span class="section-heading-title">站点消缺工单排名</span>
            <span class="section-heading-sub">仅「消缺」类型</span>
          </div>
          <a-table :dataSource="wb.station_defect_ranking" :pagination="false" size="middle" rowKey="name">
            <a-table-column title="排名" width="76">
              <template #default="{ index }">
                <span class="rank-badge" :class="`rank-${index + 1}`">{{ index + 1 }}</span>
              </template>
            </a-table-column>
            <a-table-column title="站点" dataIndex="name" />
            <a-table-column title="消缺数" dataIndex="count" width="90" />
            <a-table-column title="逾期" dataIndex="overdue" width="90">
              <template #default="{ text }">
                <span :style="{ color: text > 0 ? '#dc2626' : '#64748b', fontWeight: text > 0 ? 700 : 400 }">{{ text }}</span>
              </template>
            </a-table-column>
          </a-table>
        </div>
      </a-col>
    </a-row>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import * as echarts from 'echarts'
import { AlertOutlined, CheckCircleOutlined, FileTextOutlined, WarningOutlined } from '@ant-design/icons-vue'
import api from '../api/client'

const router = useRouter()
const wb = ref<any>({
  data_scope: 'platform',
  kpis: { total_orders: 0, unassigned_orders: 0, pending_orders: 0, urgent_orders: 0, overdue_orders: 0, completed_orders: 0, completion_rate: 0, pending_faults: 0, total_faults: 0, verify_rate: 0 },
  advisories: [],
  order_type_distribution: {},
  subtask_bars: { total: 0, completed: 0, inspecting: 0, pending: 0 },
  project_ranking: [],
  station_defect_ranking: [],
})

const donutRef = ref<HTMLElement>()
const barRef = ref<HTMLElement>()
let donutChart: echarts.ECharts | null = null
let barChart: echarts.ECharts | null = null

function jumpWithPreset(preset: any) {
  if (!preset) return router.push('/ai-schedule')
  const query: Record<string, string> = {}
  if (preset.order_type) query.order_type = preset.order_type
  if (preset.project_id) query.project_id = preset.project_id
  if (preset.station_ids?.length) query.station_ids = preset.station_ids.join(',')
  if (preset.inspect_frequency) query.frequency = preset.inspect_frequency
  if (preset.source_work_order_id) query.wo_id = preset.source_work_order_id
  router.push({ path: '/ai-schedule', query })
}

function renderCharts() {
  if (donutRef.value) {
    donutChart = donutChart || echarts.init(donutRef.value)
    const dist = wb.value.order_type_distribution || {}
    const colors = ['#4472c4', '#dd6b3b', '#5bb37d', '#de9c2d', '#d87696']
    donutChart.setOption({
      color: colors,
      tooltip: { trigger: 'item', formatter: '{b}：{c} 单 ({d}%)' },
      legend: { bottom: 4, icon: 'rect', itemWidth: 12, itemHeight: 6 },
      series: [
        {
          type: 'pie',
          radius: ['46%', '72%'],
          center: ['50%', '45%'],
          itemStyle: { borderColor: '#fff', borderWidth: 2 },
          label: { formatter: '{b} {c}', color: '#334155', fontSize: 12 },
          data: Object.keys(dist).map((k) => ({ name: k, value: dist[k] })),
        },
      ],
    })
  }
  if (barRef.value) {
    barChart = barChart || echarts.init(barRef.value)
    const sb = wb.value.subtask_bars || { total: 0, completed: 0, inspecting: 0, pending: 0 }
    barChart.setOption({
      tooltip: { trigger: 'axis' },
      grid: { top: 32, left: 42, right: 20, bottom: 32 },
      xAxis: {
        type: 'category',
        data: ['子任务总数', '已完成', '巡检中', '待执行'],
        axisLine: { lineStyle: { color: '#cbd5e1' } },
        axisLabel: { color: '#475569' },
      },
      yAxis: {
        type: 'value',
        name: '任务数（个）',
        nameTextStyle: { color: '#64748b', padding: [0, 0, 0, 24] },
        splitLine: { lineStyle: { color: '#f1f5f9' } },
      },
      series: [
        {
          type: 'bar',
          barWidth: 36,
          label: { show: true, position: 'top', color: '#334155', fontWeight: 600 },
          data: [
            { value: sb.total, itemStyle: { color: '#4472c4', borderRadius: [4, 4, 0, 0] } },
            { value: sb.completed, itemStyle: { color: '#5bb37d', borderRadius: [4, 4, 0, 0] } },
            { value: sb.inspecting, itemStyle: { color: '#de9c2d', borderRadius: [4, 4, 0, 0] } },
            { value: sb.pending, itemStyle: { color: '#dd6b3b', borderRadius: [4, 4, 0, 0] } },
          ],
        },
      ],
    })
  }
}

function onResize() {
  donutChart?.resize()
  barChart?.resize()
}

onMounted(async () => {
  const { data } = await api.get('/dashboard/workbench')
  wb.value = data
  await nextTick()
  renderCharts()
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', onResize)
  donutChart?.dispose()
  barChart?.dispose()
})
</script>

<style scoped>
.advisory-strip {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}
.advisory-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
}
.adv-warning {
  background: #fffbeb;
  border-color: #fde68a;
}
.adv-info {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.adv-error {
  background: #fef2f2;
  border-color: #fecaca;
}
.adv-title {
  font-size: 13px;
  color: #1e293b;
  margin-left: 4px;
}
</style>
