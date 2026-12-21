<template>
  <div>
    <!-- 一键 AI 出题下发考核卡片 -->
    <a-card size="small" style="margin-bottom: 16px; background: #f8fafc; border: 1px solid #dbeafe">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px">
        <div>
          <strong style="font-size: 15px; color: #0f172a">✨ AI 基于知识库一键出题并下发员工考核</strong>
          <div style="font-size: 12px; color: #64748b; margin-top: 2px">
            自动读取 RAG 运维知识库原文生成单选题 + 情景简答题，一键下发到一线师傅手机端 H5 答题并由 AI 实时阅卷
          </div>
        </div>
      </div>

      <a-row :gutter="12">
        <a-col :xs="24" :md="6">
          <div class="lbl">考核试卷名称</div>
          <a-input v-model:value="form.title" placeholder="例如：12月直流桩过温与特巡专项考核" />
        </a-col>
        <a-col :xs="12" :md="4">
          <div class="lbl">知识库范围</div>
          <a-select v-model:value="form.category" style="width: 100%">
            <a-select-option value="全部知识库">全部知识库</a-select-option>
            <a-select-option value="故障案例库">故障案例库</a-select-option>
            <a-select-option value="设备手册">设备手册</a-select-option>
            <a-select-option value="SOP知识库">SOP知识库</a-select-option>
            <a-select-option value="运维制度">运维制度</a-select-option>
          </a-select>
        </a-col>
        <a-col :xs="12" :md="3">
          <div class="lbl">题量 / 及格线</div>
          <a-input-group compact>
            <a-input-number v-model:value="form.question_count" :min="2" :max="8" style="width: 50%" />
            <a-input-number v-model:value="form.pass_score" :min="60" :max="100" style="width: 50%" />
          </a-input-group>
        </a-col>
        <a-col :xs="24" :md="6">
          <div class="lbl">下发对象（留空默认全员 12 位师傅）</div>
          <a-select
            v-model:value="form.target_user_ids"
            mode="multiple"
            allow-clear
            placeholder="默认全员一线师傅"
            style="width: 100%"
            :max-tag-count="2"
          >
            <a-select-option v-for="s in staffList" :key="s.id" :value="s.id">
              {{ s.real_name }}（{{ s.station_name || '机动组' }}）
            </a-select-option>
          </a-select>
        </a-col>
        <a-col :xs="24" :md="5" style="display: flex; align-items: flex-end">
          <a-button type="primary" block :loading="issuing" @click="issueExam">
            ✨ 一键出题并下发考核
          </a-button>
        </a-col>
      </a-row>
    </a-card>

    <!-- KPI 概览 -->
    <a-row :gutter="12" style="margin-bottom: 16px">
      <a-col :span="6">
        <a-card size="small"><a-statistic title="已下发试卷数" :value="kpis.paper_count || 0" suffix="套" /></a-card>
      </a-col>
      <a-col :span="6">
        <a-card size="small"><a-statistic title="已交卷 / 待作答" :value="`${kpis.completed_count || 0} / ${kpis.pending_count || 0}`" /></a-card>
      </a-col>
      <a-col :span="6">
        <a-card size="small"><a-statistic title="团队平均得分" :value="kpis.avg_score ?? '-'" suffix="分" /></a-card>
      </a-col>
      <a-col :span="6">
        <a-card size="small"><a-statistic title="考核通过率" :value="kpis.pass_rate_pct ?? '-'" suffix="%" /></a-card>
      </a-col>
    </a-row>

    <!-- 员工考核成绩明细表 -->
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
      <strong>全员考核下发与 AI 阅卷记录</strong>
      <a-button size="small" @click="loadAll">刷新成绩</a-button>
    </div>
    <a-table :data-source="assignments" :columns="columns" row-key="id" size="small" :pagination="{ pageSize: 8 }">
      <template #bodyCell="{ column, record }">
        <template v-if="column.key === 'status'">
          <a-tag :color="record.status === '已完成' ? (record.passed ? 'green' : 'red') : 'orange'">
            {{ record.status === '已完成' ? (record.passed ? '已通过' : '未及格') : '待作答' }}
          </a-tag>
        </template>
        <template v-else-if="column.key === 'score'">
          <strong v-if="record.score !== null && record.score !== undefined">{{ record.score }} 分</strong>
          <span v-else style="color: #94a3b8">--</span>
        </template>
        <template v-else-if="column.key === 'action'">
          <a-button v-if="record.status === '已完成'" type="link" size="small" @click="inspectRecord = record">查看答卷与AI评语</a-button>
          <span v-else style="color: #94a3b8; font-size: 12px">等待师傅答题</span>
        </template>
      </template>
    </a-table>

    <!-- 阅卷详情抽屉 -->
    <a-drawer v-model:open="drawerOpen" :title="`${inspectRecord?.user_name || ''} · ${inspectRecord?.paper_title || ''}`" :width="560">
      <template v-if="inspectRecord">
        <a-alert
          :type="inspectRecord.passed ? 'success' : 'error'"
          show-icon
          :message="`得分：${inspectRecord.score} 分（及格线 ${inspectRecord.pass_score} 分）`"
          :description="inspectRecord.ai_feedback"
          style="margin-bottom: 14px"
        />
        <a-card v-for="(d, idx) in inspectRecord.grading_detail" :key="d.id" size="small" style="margin-bottom: 10px">
          <div style="display: flex; justify-content: space-between; margin-bottom: 4px">
            <strong>{{ idx + 1 }}. [{{ d.topic }}]</strong>
            <a-tag :color="d.is_correct ? 'green' : 'red'">{{ d.earned_score }} / {{ d.max_score }} 分</a-tag>
          </div>
          <div style="font-size: 13px; color: #0f172a; margin-bottom: 6px">{{ d.question }}</div>
          <div style="font-size: 12px; color: #475569">员工回答：<strong>{{ d.user_answer || '（未答）' }}</strong></div>
          <div style="font-size: 12px; color: #166534; margin-top: 3px">标准参考：{{ d.correct_answer }}</div>
          <div style="font-size: 12px; color: #1d4ed8; margin-top: 4px">AI 评语：{{ d.comment }}</div>
        </a-card>
      </template>
    </a-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const form = reactive({
  title: '充电桩运维知识库技能专项考核',
  category: '全部知识库',
  question_count: 5,
  pass_score: 80,
  target_user_ids: [] as string[],
})

const staffList = ref<any[]>([])
const kpis = ref<any>({})
const assignments = ref<any[]>([])
const issuing = ref(false)
const inspectRecord = ref<any>(null)
const drawerOpen = computed({
  get: () => Boolean(inspectRecord.value),
  set: (v) => { if (!v) inspectRecord.value = null },
})

const columns = [
  { title: '考核试卷', dataIndex: 'paper_title', key: 'paper_title' },
  { title: '考核师傅', dataIndex: 'user_name', key: 'user_name', width: 100 },
  { title: '驻点', dataIndex: 'station_name', key: 'station_name', width: 160 },
  { title: '状态', key: 'status', width: 90 },
  { title: '得分', key: 'score', width: 85 },
  { title: '操作', key: 'action', width: 140 },
]

async function loadAll() {
  const [ov, stf] = await Promise.all([
    api.get('/exams/admin/overview'),
    api.get('/admin/staff-options'),
  ])
  kpis.value = ov.data.kpis || {}
  assignments.value = ov.data.assignments || []
  staffList.value = stf.data.items || []
}

async function issueExam() {
  issuing.value = true
  try {
    const { data } = await api.post('/exams/generate-and-assign', form)
    message.success(`AI 已基于知识库生成 ${data.question_count} 道考题，并下发给 ${data.assigned_count} 位一线师傅！`)
    await loadAll()
  } finally {
    issuing.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.lbl {
  font-size: 12px;
  color: #475569;
  margin-bottom: 4px;
  font-weight: 500;
}
</style>
