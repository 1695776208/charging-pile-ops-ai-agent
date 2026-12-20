<template>
  <div>
    <!-- 顶部生成栏 -->
    <div class="page-card">
      <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px">
        <a-space wrap>
          <span style="font-weight: 600">生成运营报告：</span>
          <a-select v-model:value="genForm.report_type" style="width: 150px">
            <a-select-option value="daily">日运营简报</a-select-option>
            <a-select-option value="weekly">周运维分析</a-select-option>
            <a-select-option value="monthly">月度深度报告</a-select-option>
            <a-select-option value="instant">即时运营报告</a-select-option>
          </a-select>
          <a-checkbox-group
            v-model:value="genForm.push_channels"
            :options="[{ label: '站内通知', value: 'in_app' }, { label: '推送飞书群', value: 'feishu' }, { label: '发送邮件', value: 'email' }]"
          />
          <a-button type="primary" :loading="generating" @click="generateReport">✨ 一键生成报告</a-button>
        </a-space>
        <a-button @click="openCompare" :disabled="reports.length < 2">历史报告对比</a-button>
      </div>
    </div>

    <a-row :gutter="16">
      <!-- 左侧历史报告清单 -->
      <a-col :xs="24" :lg="7">
        <div class="page-card">
          <div class="section-heading">
            <span class="section-heading-title">历史报告列表</span>
            <span class="section-heading-sub">共 {{ reports.length }} 份</span>
          </div>
          <div
            v-for="item in reports"
            :key="item.id"
            class="report-list-item"
            :class="{ active: activeReport?.id === item.id }"
            @click="activeReport = item; askReply = ''"
          >
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px">
              <a-tag color="blue">{{ typeLabel(item.report_type) }}</a-tag>
              <span style="font-size: 12px; color: #94a3b8">{{ item.period_end }}</span>
            </div>
            <div style="font-weight: 600; font-size: 13px; color: #1e293b">{{ item.title }}</div>
            <div style="font-size: 12px; color: #64748b; margin-top: 2px">{{ item.period_start }} 至 {{ item.period_end }}</div>
          </div>
        </div>
      </a-col>

      <!-- 右侧清爽简报视图（卡片分块排版，彻底告别 Markdown 乱码） -->
      <a-col :xs="24" :lg="17">
        <template v-if="activeReport">
          <div class="page-card">
            <div style="display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 10px; border-bottom: 1px solid #f1f5f9; padding-bottom: 14px; margin-bottom: 16px">
              <div>
                <h2 style="margin: 0 0 6px; font-size: 18px; color: #0f172a">{{ activeReport.title }}</h2>
                <div style="font-size: 12px; color: #64748b">
                  类型：{{ typeLabel(activeReport.report_type) }} ｜ 统计周期：{{ activeReport.period_start }} 至 {{ activeReport.period_end }}
                </div>
              </div>
              <a-space>
                <a-button v-if="activeReport.file_url" :href="activeReport.file_url" target="_blank">导出/打印版</a-button>
                <a-button type="primary" ghost @click="pushReport">推送至飞书群</a-button>
              </a-space>
            </div>

            <!-- 顶部 4 项核心指标 -->
            <a-row :gutter="12" style="margin-bottom: 16px" v-if="activeReport.content?.overview?.kpis">
              <a-col :span="6">
                <div class="mini-stat"><div class="ms-val">{{ activeReport.content.overview.kpis.total_orders }}</div><div class="ms-lbl">工单总数</div></div>
              </a-col>
              <a-col :span="6">
                <div class="mini-stat"><div class="ms-val" style="color: #16a34a">{{ activeReport.content.overview.kpis.completion_rate || 0 }}%</div><div class="ms-lbl">工单完成率</div></div>
              </a-col>
              <a-col :span="6">
                <div class="mini-stat"><div class="ms-val" style="color: #2563eb">{{ activeReport.content.overview.kpis.online_rate || 95 }}%</div><div class="ms-lbl">设备在线率</div></div>
              </a-col>
              <a-col :span="6">
                <div class="mini-stat"><div class="ms-val" style="color: #d97706">{{ activeReport.content.device_diagnosis?.health_score || 90 }} 分</div><div class="ms-lbl">场站健康分</div></div>
              </a-col>
            </a-row>

            <!-- 六大模块清晰卡片 -->
            <div class="report-block">
              <div class="rb-title">一、运行概览</div>
              <p class="rb-body">{{ cleanText(activeReport.content?.overview?.summary) }}</p>
            </div>

            <div class="report-block">
              <div class="rb-title">二、充放电与收益分析</div>
              <p class="rb-body">{{ cleanText(activeReport.content?.charge_discharge?.summary) }}</p>
            </div>

            <div class="report-block">
              <div class="rb-title">三、设备状态诊断</div>
              <p class="rb-body">{{ cleanText(activeReport.content?.device_diagnosis?.summary) }}</p>
            </div>

            <div class="report-block">
              <div class="rb-title">四、重点异常与风险提醒</div>
              <div v-for="(a, idx) in activeReport.content?.anomalies || []" :key="idx" style="margin-bottom: 6px; font-size: 13px">
                <a-tag :color="a.level === '危急' || a.level === '高' ? 'red' : 'orange'">{{ a.level }}</a-tag>
                <strong>{{ a.station }}</strong>：{{ a.detail }}
              </div>
            </div>

            <div class="report-block">
              <div class="rb-title">五、核心根因分析</div>
              <p class="rb-body">{{ cleanText(activeReport.content?.root_cause) }}</p>
            </div>

            <div class="report-block" style="background: #f0f7ff; border-color: #bfdbfe">
              <div class="rb-title" style="color: #1d4ed8">六、可执行运维建议与趋势预测</div>
              <ul style="margin: 6px 0 8px; padding-left: 18px; color: #1e293b; font-size: 13px; line-height: 1.7">
                <li v-for="(s, idx) in activeReport.content?.suggestions || []" :key="idx">{{ cleanText(s) }}</li>
              </ul>
              <div v-if="activeReport.content?.trend" style="font-size: 13px; color: #475569">
                <strong>未来趋势：</strong>{{ cleanText(activeReport.content.trend) }}
              </div>
            </div>

            <!-- 底部追问下钻 -->
            <div style="margin-top: 16px; padding-top: 14px; border-top: 1px solid #f1f5f9">
              <div style="font-weight: 600; margin-bottom: 8px; font-size: 14px">针对本报告向 AI 追问细节</div>
              <a-input-search
                v-model:value="askText"
                placeholder="例如：为什么张江站过温频繁？应该先安排哪个班组处理？"
                enter-button="追问"
                :loading="asking"
                @search="askFollowUp"
              />
              <div v-if="askReply" style="margin-top: 10px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px 14px; border-radius: 8px; font-size: 13px; line-height: 1.7; white-space: pre-wrap">
                {{ cleanText(askReply) }}
              </div>
            </div>
          </div>
        </template>
      </a-col>
    </a-row>

    <!-- 历史报告对比弹窗 -->
    <a-modal v-model:open="compareOpen" title="历史报告指标对比" :footer="null" width="600px">
      <a-space style="margin-bottom: 14px">
        <a-select v-model:value="cmpA" style="width: 230px" placeholder="基线报告">
          <a-select-option v-for="r in reports" :key="r.id" :value="r.id">{{ r.title }}</a-select-option>
        </a-select>
        <a-select v-model:value="cmpB" style="width: 230px" placeholder="目标报告">
          <a-select-option v-for="r in reports" :key="r.id" :value="r.id">{{ r.title }}</a-select-option>
        </a-select>
        <a-button type="primary" @click="runCompare">开始对比</a-button>
      </a-space>
      <template v-if="cmpResult">
        <a-alert type="info" :message="cmpResult.conclusion" style="margin-bottom: 12px" />
        <a-descriptions bordered size="small" :column="2">
          <a-descriptions-item label="工单量变化">{{ cmpResult.deltas.total_orders_delta }} 单</a-descriptions-item>
          <a-descriptions-item label="完成率变化">{{ cmpResult.deltas.completion_rate_delta_pct }}%</a-descriptions-item>
          <a-descriptions-item label="逾期率变化">{{ cmpResult.deltas.overdue_rate_delta_pct }}%</a-descriptions-item>
          <a-descriptions-item label="健康分变化">{{ cmpResult.deltas.health_score_delta }} 分</a-descriptions-item>
        </a-descriptions>
      </template>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const reports = ref<any[]>([])
const activeReport = ref<any>(null)
const generating = ref(false)
const genForm = reactive({ report_type: 'instant', push_channels: ['in_app', 'feishu'] })

const askText = ref('')
const asking = ref(false)
const askReply = ref('')

const compareOpen = ref(false)
const cmpA = ref('')
const cmpB = ref('')
const cmpResult = ref<any>(null)

function typeLabel(t: string) {
  return ({ daily: '日简报', weekly: '周分析', monthly: '月报告', instant: '即时报告' } as any)[t] || '运营报告'
}

function cleanText(raw?: string) {
  if (!raw) return '暂无内容'
  return String(raw)
    .replace(/```[\s\S]*?```/g, '')
    .replace(/\|[\s\-:|]+\|/g, '')
    .replace(/\|/g, ' ')
    .replace(/#{1,6}\s*/g, '')
    .replace(/\*\*/g, '')
    .replace(/---+/g, ' ')
    .replace(/\s{2,}/g, ' ')
    .trim()
}

async function loadReports() {
  const { data } = await api.get('/ai/reports')
  reports.value = data.items || []
  if (!activeReport.value && reports.value.length) activeReport.value = reports.value[0]
}

async function generateReport() {
  generating.value = true
  try {
    const { data } = await api.post('/ai/report/generate', genForm)
    message.success('运营分析报告已生成')
    activeReport.value = data
    await loadReports()
  } finally {
    generating.value = false
  }
}

async function pushReport() {
  if (!activeReport.value) return
  await api.post(`/ai/reports/${activeReport.value.id}/push?channels=feishu&channels=email&channels=in_app`)
  message.success('已推送至飞书群与站内通知')
}

async function askFollowUp() {
  if (!askText.value.trim()) return
  asking.value = true
  try {
    const { data } = await api.post('/ai/assistant/ask', { question: askText.value, report_id: activeReport.value?.id })
    askReply.value = data.answer
  } finally {
    asking.value = false
  }
}

function openCompare() {
  cmpA.value = reports.value[1]?.id || reports.value[0]?.id
  cmpB.value = reports.value[0]?.id
  compareOpen.value = true
  runCompare()
}

async function runCompare() {
  if (!cmpA.value || !cmpB.value) return
  const { data } = await api.get('/ai/reports/compare', { params: { report_a_id: cmpA.value, report_b_id: cmpB.value } })
  cmpResult.value = data
}

onMounted(loadReports)
</script>

<style scoped>
.report-list-item {
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid #edf0f5;
  margin-bottom: 8px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.report-list-item:hover { background: #f8fafc; }
.report-list-item.active { background: #eff6ff; border-color: #93c5fd; }
.mini-stat {
  background: #f8fafc;
  border: 1px solid #edf0f5;
  border-radius: 8px;
  padding: 12px;
  text-align: center;
}
.ms-val { font-size: 20px; font-weight: 700; color: #0f172a; }
.ms-lbl { font-size: 12px; color: #64748b; margin-top: 2px; }
.report-block {
  background: #fafafa;
  border: 1px solid #edf0f5;
  border-radius: 8px;
  padding: 12px 16px;
  margin-bottom: 12px;
}
.rb-title { font-weight: 700; font-size: 14px; color: #0f172a; margin-bottom: 6px; }
.rb-body { margin: 0; font-size: 13px; color: #334155; line-height: 1.7; }
</style>
