<template>
  <div>
    <!-- 4 张平台监管视角 KPI 卡片 -->
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="q.status = undefined; loadOrders()">
          <div style="font-size: 24px; font-weight: 700">{{ summary.total }} 单</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">全部工单总数</div>
        </div>
      </a-col>
      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="q.status = '待派单'; loadOrders()">
          <div style="font-size: 24px; font-weight: 700; color: #7c3aed">{{ summary.unassigned || 0 }} 单</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">待派单（点击去 AI 一键分配）</div>
        </div>
      </a-col>
      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="q.status = '待完成'; loadOrders()">
          <div style="font-size: 24px; font-weight: 700; color: #2563eb">{{ Math.max(0, summary.pending - (summary.unassigned || 0)) }} 单</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">已派发执行中（待接单/巡检中/退回）</div>
        </div>
      </a-col>
      <a-col :xs="12" :lg="6">
        <div class="kpi-tile" @click="q.status = '已完成'; loadOrders()">
          <div style="font-size: 24px; font-weight: 700; color: #16a34a">{{ summary.completed }} 单</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">已完成归档（逾期 {{ summary.overdue }} 单）</div>
        </div>
      </a-col>
    </a-row>

    <div class="page-card">
      <a-alert
        type="info"
        show-icon
        style="margin-bottom: 14px"
        message="职责说明：平台管理员在此创建周期/特巡工单、使用 AI 一键派单、查看一线师傅手机端实时签到与巡检照片；现场接单、GPS 签到与拍照录入由师傅在手机员工端 H5 完成。"
      />

      <a-space wrap style="width: 100%; justify-content: space-between; margin-bottom: 14px">
        <a-space wrap>
          <a-radio-group v-model:value="statusQuick" button-style="solid" size="small" @change="onQuickStatus">
            <a-radio-button value="">全部</a-radio-button>
            <a-radio-button value="待派单">待派单 ({{ summary.unassigned || 0 }})</a-radio-button>
            <a-radio-button value="待接单">待接单</a-radio-button>
            <a-radio-button value="待完成">巡检中</a-radio-button>
            <a-radio-button value="已退回">已退回</a-radio-button>
            <a-radio-button value="已完成">已完成</a-radio-button>
          </a-radio-group>
          <a-input-search v-model:value="q.keyword" placeholder="搜索工单号/名称/站点" style="width: 210px" @search="loadOrders" allow-clear />
          <a-select v-model:value="q.order_type" placeholder="工单类型" allow-clear style="width: 110px" @change="loadOrders">
            <a-select-option v-for="t in orderTypes" :key="t" :value="t">{{ t }}</a-select-option>
          </a-select>
          <a-select v-model:value="q.station_id" placeholder="按站点筛选" allow-clear style="width: 170px" @change="loadOrders">
            <a-select-option v-for="s in stations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
          </a-select>
        </a-space>
        <a-space>
          <a-button type="primary" ghost @click="router.push('/ai-schedule')">✨ AI 一键派单</a-button>
          <a-button type="primary" @click="openApply">＋ 新建工单</a-button>
        </a-space>
      </a-space>

      <a-table :dataSource="orders" :loading="loading" rowKey="id" :scroll="{ x: 1120 }">
        <a-table-column title="工单名称 / 编号" width="250">
          <template #default="{ record }">
            <div style="font-weight: 600">{{ record.order_name }}</div>
            <div style="font-size: 12px; color: #94a3b8">{{ record.order_no }} · {{ freqLabel(record.inspect_frequency) }}</div>
          </template>
        </a-table-column>
        <a-table-column title="类型" dataIndex="order_type" width="90">
          <template #default="{ text }"><a-tag :color="typeColor(text)">{{ text }}</a-tag></template>
        </a-table-column>
        <a-table-column title="覆盖站点与排期" width="215">
          <template #default="{ record }">
            <div>
              {{ record.station_name }}
              <a-tag v-if="(record.station_ids || []).length > 1" color="cyan" style="margin-left: 4px">等{{ record.station_ids.length }}站</a-tag>
            </div>
            <div style="font-size: 12px; color: #94a3b8">{{ record.inspect_start_date }} ~ {{ record.inspect_end_date }}</div>
          </template>
        </a-table-column>
        <a-table-column title="负责师傅与执行进度" width="185">
          <template #default="{ record }">
            <div>
              <a-tag v-if="record.status === '待派单'" color="purple">待 AI 分配师傅</a-tag>
              <a-tag v-else color="geekblue">{{ record.inspector_name }}</a-tag>
            </div>
            <div style="font-size: 12px; color: #64748b; margin-top: 2px">
              子任务完成：{{ record.subtask_completed }} / {{ record.subtask_total }}
            </div>
          </template>
        </a-table-column>
        <a-table-column title="状态" width="145">
          <template #default="{ record }">
            <a-tag :color="statusColor(record.status)">{{ record.status }}</a-tag>
            <a-tag v-if="record.time_status !== '正常'" :color="record.time_status === '逾期' ? 'red' : 'orange'">{{ record.time_status }}</a-tag>
          </template>
        </a-table-column>
        <a-table-column title="管理操作" fixed="right" width="245">
          <template #default="{ record }">
            <a-space size="small" wrap>
              <a-button v-if="record.status === '待派单'" size="small" type="primary" @click="goAiDispatch(record.id)">✨ AI 一键派单</a-button>
              <a-button v-if="record.status === '已退回'" size="small" type="primary" @click="openActionModal('redispatch', record)">重新改派</a-button>
              <a-button size="small" type="link" @click="openDetail(record.id)">查看进度/照片</a-button>
              <a-button v-if="['待派单','待接单','待完成','已退回'].includes(record.status)" size="small" @click="openActionModal('cancel', record)">取消</a-button>
              <a-button size="small" @click="exportSingle(record)">导出</a-button>
            </a-space>
          </template>
        </a-table-column>
      </a-table>
    </div>

    <!-- 取消 / 重新改派 二次确认弹窗（无员工退回操作） -->
    <a-modal v-model:open="actionModal.open" :title="actionModal.title" @ok="submitAction">
      <a-form layout="vertical">
        <a-form-item v-if="actionModal.type === 'redispatch'" label="选择改派的在岗一线师傅">
          <a-select v-model:value="actionModal.newInspectorId" placeholder="请选择在岗运维师傅">
            <a-select-option
              v-for="u in users"
              :key="u.id"
              :value="u.id"
              :disabled="u.shift_status !== 'on_duty'"
            >
              {{ u.real_name }}（{{ u.station_name || '片区' }} · 在手 {{ u.active_order_count }} 单{{ u.shift_status !== 'on_duty' ? ' · 请假中' : '' }}）
            </a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item v-else label="请输入取消原因">
          <a-textarea v-model:value="actionModal.reason" :rows="3" placeholder="请如实填写取消原因，系统将自动通知对应师傅..." />
        </a-form-item>
      </a-form>
    </a-modal>

    <!-- 新建工单弹窗（默认保存为待派单，无需费脑挑人，交给 AI 一键派单） -->
    <a-modal v-model:open="applyOpen" title="新建运维工单（支持半月周期巡检 / 专项特巡 / 设备检查）" width="660px" :footer="null">
      <a-form layout="vertical">
        <a-row :gutter="12">
          <a-col :span="14">
            <a-form-item label="工单名称">
              <a-input v-model:value="applyForm.order_name" placeholder="例如：华东片区12月下旬半月周期巡检计划" />
            </a-form-item>
          </a-col>
          <a-col :span="10">
            <a-form-item label="工单类型">
              <a-select v-model:value="applyForm.order_type" @change="updatePreview">
                <a-select-option v-for="t in orderTypes" :key="t" :value="t">{{ t }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>

        <a-row :gutter="12">
          <a-col :span="11">
            <a-form-item label="所属片区项目">
              <a-select v-model:value="applyForm.project_id" @change="onApplyProjectChange">
                <a-select-option v-for="p in projects" :key="p.id" :value="p.id">{{ p.project_name }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
          <a-col :span="13">
            <a-form-item label="覆盖场站（可多选，系统自动按站拆任务）">
              <a-select v-model:value="applyForm.station_ids" mode="multiple" max-tag-count="responsive" @change="updatePreview">
                <a-select-option v-for="s in applyStations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>

        <a-row :gutter="12">
          <a-col :span="8">
            <a-form-item label="巡检频率">
              <a-select v-model:value="applyForm.inspect_frequency" @change="updatePreview">
                <a-select-option value="半月">每半月一次（推荐）</a-select-option>
                <a-select-option value="周">每周一次</a-select-option>
                <a-select-option value="日">单次 / 按日</a-select-option>
                <a-select-option value="月">每月一次</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
          <a-col :span="8"><a-form-item label="计划开始日期"><a-input v-model:value="applyForm.inspect_start_date" type="date" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="计划截止日期"><a-input v-model:value="applyForm.inspect_end_date" type="date" /></a-form-item></a-col>
        </a-row>

        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="周期数"><a-input-number v-model:value="applyForm.inspect_cycle_count" :min="1" style="width: 100%" @change="updatePreview" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="每周期次数"><a-input-number v-model:value="applyForm.inspect_count" :min="1" style="width: 100%" @change="updatePreview" /></a-form-item></a-col>
          <a-col :span="8">
            <a-form-item label="派单方式">
              <a-select v-model:value="applyForm.dispatch_mode">
                <a-select-option value="ai_pool">保存为待派单（交 AI 派单）</a-select-option>
                <a-select-option value="manual">手动指定一位师傅</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>

        <a-form-item v-if="applyForm.dispatch_mode === 'manual'" label="手动指定运维师傅">
          <a-select v-model:value="applyForm.inspector_id" placeholder="请选择在岗运维师傅">
            <a-select-option v-for="u in users" :key="u.id" :value="u.id" :disabled="u.shift_status !== 'on_duty'">
              {{ u.real_name }}（{{ u.station_name || '片区' }} · 在手 {{ u.active_order_count }} 单）
            </a-select-option>
          </a-select>
        </a-form-item>

        <a-alert type="info" show-icon :message="`任务拆单预览：共 ${formulaPreview.subtask_count} 个站点巡检任务（${formulaPreview.formula}）`" style="margin-bottom: 12px" />
        <a-form-item label="任务说明 / 注意事项"><a-textarea v-model:value="applyForm.remark" :rows="2" placeholder="如：重点检查液冷枪头温升、防尘滤网与灭火器压力..." /></a-form-item>

        <a-space style="width: 100%; justify-content: flex-end">
          <a-button @click="applyOpen = false">取消</a-button>
          <a-button :loading="submitting" @click="submitApply(false)">
            {{ applyForm.dispatch_mode === 'ai_pool' ? '保存为待派单' : '确认直接派发' }}
          </a-button>
          <a-button v-if="applyForm.dispatch_mode === 'ai_pool'" type="primary" :loading="submitting" @click="submitApply(true)">
            ✨ 保存并立即 AI 一键派单
          </a-button>
        </a-space>
      </a-form>
    </a-modal>

    <!-- 工单进度与留档抽屉（纯监控查看，严禁管理员代点签到/巡检） -->
    <a-drawer v-model:open="detailOpen" :title="detail?.order_name || '工单执行监控'" width="720px">
      <template v-if="detail">
        <a-steps :current="stepIndex(detail.status)" size="small" style="margin-bottom: 18px">
          <a-step title="创建工单" />
          <a-step title="AI/主管派发" />
          <a-step title="师傅手机接单巡检" />
          <a-step title="拍照留档完工" />
        </a-steps>

        <a-alert
          v-if="detail.status === '待派单'"
          type="warning"
          show-icon
          style="margin-bottom: 14px"
          message="当前工单尚未分配负责人，可点击下方按钮使用 AI 一键派单择优分配给在岗师傅。"
        >
          <template #action>
            <a-button size="small" type="primary" @click="detailOpen = false; goAiDispatch(detail.id)">✨ 去 AI 一键派单</a-button>
          </template>
        </a-alert>

        <a-descriptions bordered size="small" :column="2">
          <a-descriptions-item label="工单编号">{{ detail.order_no }}</a-descriptions-item>
          <a-descriptions-item label="工单类型">{{ detail.order_type }}（{{ freqLabel(detail.inspect_frequency) }}）</a-descriptions-item>
          <a-descriptions-item label="目标站点">{{ detail.station_name }}</a-descriptions-item>
          <a-descriptions-item label="负责师傅">{{ detail.status === '待派单' ? '暂未指派' : detail.inspector_name }}</a-descriptions-item>
          <a-descriptions-item label="当前状态">{{ detail.status }}（{{ detail.time_status }}）</a-descriptions-item>
          <a-descriptions-item label="计划时间">{{ detail.inspect_start_date }} ~ {{ detail.inspect_end_date }}</a-descriptions-item>
          <a-descriptions-item v-if="detail.reject_reason" label="师傅退回原因" :span="2">
            <span style="color: #dc2626">{{ detail.reject_reason }}</span>
          </a-descriptions-item>
          <a-descriptions-item label="备注说明" :span="2">{{ detail.remark || '-' }}</a-descriptions-item>
        </a-descriptions>

        <div class="section-heading" style="margin-top: 18px">
          <span class="section-heading-title">站点巡检子任务进度</span>
          <span class="section-heading-sub">由一线师傅在手机端 GPS 签到后自动更新状态</span>
        </div>
        <a-table :dataSource="detail.subtasks" size="small" :pagination="false" rowKey="id">
          <a-table-column title="序号" dataIndex="sequence" width="60" />
          <a-table-column title="站点" dataIndex="station_name" />
          <a-table-column title="计划日期" dataIndex="plan_date" width="110" />
          <a-table-column title="执行状态" dataIndex="status" width="100">
            <template #default="{ text }">
              <a-tag :color="text === '已完成' ? 'green' : (text === '巡检中' ? 'orange' : 'blue')">{{ text }}</a-tag>
            </template>
          </a-table-column>
          <a-table-column title="完工时间" width="150">
            <template #default="{ record }">{{ record.completed_at ? record.completed_at.slice(0, 16).replace('T', ' ') : '待师傅完成' }}</template>
          </a-table-column>
        </a-table>

        <div class="section-heading" style="margin-top: 18px">
          <span class="section-heading-title">一线师傅现场签到与留档照片</span>
        </div>
        <a-empty v-if="!detail.inspections?.length" description="师傅暂未提交现场签到与巡检照片" />
        <a-card v-for="rec in detail.inspections" :key="rec.id" size="small" style="margin-bottom: 10px">
          <div>
            <b>GPS 签到位置：</b>{{ rec.checkin_location }}
            <span style="margin: 0 8px; color: #cbd5e1">|</span>
            <b>异常检查项：</b>
            <a-tag :color="rec.abnormal_count ? 'red' : 'green'">{{ rec.abnormal_count }} 处</a-tag>
          </div>
          <div style="margin-top: 6px"><b>现场巡检备注：</b>{{ rec.remark || '无' }}</div>
          <div v-if="rec.images?.length" style="margin-top: 8px">
            <a-image-preview-group>
              <a-space wrap :size="8">
                <a-image
                  v-for="(img, idx) in rec.images"
                  :key="idx"
                  :src="img"
                  :width="140"
                  :height="86"
                  style="object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1"
                />
              </a-space>
            </a-image-preview-group>
          </div>
        </a-card>
      </template>
    </a-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import dayjs from 'dayjs'
import api, { downloadBlob } from '../api/client'

const route = useRoute()
const router = useRouter()

const orderTypes = ['巡视', '特巡', '消缺', '设备检查', '其他']
const loading = ref(false)
const submitting = ref(false)
const orders = ref<any[]>([])
const summary = ref({ total: 0, unassigned: 0, pending: 0, completed: 0, overdue: 0 })
const statusQuick = ref('')
const q = reactive({ keyword: '', station_id: undefined as string | undefined, order_type: undefined as string | undefined, status: undefined as string | undefined })

const projects = ref<any[]>([])
const stations = ref<any[]>([])
const users = ref<any[]>([])

const applyOpen = ref(false)
const applyForm = reactive({
  order_name: '',
  order_type: '巡视',
  project_id: '',
  station_ids: [] as string[],
  dispatch_mode: 'ai_pool' as 'ai_pool' | 'manual',
  inspector_id: '' as string | undefined,
  inspect_start_date: dayjs().format('YYYY-MM-DD'),
  inspect_end_date: dayjs().add(3, 'day').format('YYYY-MM-DD'),
  inspect_frequency: '半月',
  inspect_cycle_count: 1,
  inspect_count: 1,
  remark: '',
})
const formulaPreview = ref({ subtask_count: 1, formula: '' })

const actionModal = reactive({ open: false, type: '' as 'cancel' | 'redispatch' | '', title: '', orderId: '', reason: '', newInspectorId: '' })
const detailOpen = ref(false)
const detail = ref<any>(null)

const applyStations = computed(() =>
  applyForm.project_id ? stations.value.filter((s) => s.project_id === applyForm.project_id) : stations.value
)

function typeColor(t: string) {
  return ({ 巡视: 'blue', 特巡: 'orange', 消缺: 'red', 设备检查: 'cyan', 其他: 'default' } as any)[t] || 'blue'
}
function freqLabel(f?: string) {
  return ({ 半月: '每半月一次', 周: '每周一次', 日: '按日/单次', 月: '每月一次' } as any)[f || '日'] || f
}
function statusColor(s: string) {
  return ({ 待派单: 'purple', 待接单: 'gold', 待完成: 'blue', 已完成: 'green', 已取消: 'default', 已退回: 'volcano' } as any)[s] || 'default'
}
function stepIndex(status: string) {
  if (status === '待派单') return 0
  if (status === '待接单') return 1
  if (status === '待完成') return 2
  if (status === '已完成') return 3
  return 1
}

function onQuickStatus() {
  q.status = statusQuick.value || undefined
  loadOrders()
}

function goAiDispatch(woId: string) {
  router.push({ path: '/ai-schedule', query: { wo_id: woId } })
}

async function loadOrders() {
  loading.value = true
  try {
    const { data } = await api.get('/work-orders', { params: q })
    orders.value = data.items || []
    summary.value = data.summary || summary.value
  } finally {
    loading.value = false
  }
}

async function updatePreview() {
  const { data } = await api.post('/work-orders/preview-subtasks', null, {
    params: {
      order_type: applyForm.order_type,
      station_count: Math.max(1, applyForm.station_ids.length),
      inspect_cycle_count: applyForm.inspect_cycle_count,
      inspect_frequency: applyForm.inspect_frequency,
      inspect_count: applyForm.inspect_count,
    },
  })
  formulaPreview.value = data
}

function openApply() {
  if (!applyForm.project_id && projects.value.length) {
    applyForm.project_id = projects.value[0].id
    const sts = stations.value.filter((s) => s.project_id === applyForm.project_id)
    if (sts.length) applyForm.station_ids = sts.slice(0, 4).map((s) => s.id)
  }
  applyForm.dispatch_mode = 'ai_pool'
  const firstOnDuty = users.value.find((u) => u.shift_status === 'on_duty')
  if (!applyForm.inspector_id && firstOnDuty) applyForm.inspector_id = firstOnDuty.id
  applyOpen.value = true
  updatePreview()
}

function onApplyProjectChange() {
  const sts = stations.value.filter((s) => s.project_id === applyForm.project_id)
  applyForm.station_ids = sts.slice(0, 4).map((s) => s.id)
  updatePreview()
}

async function submitApply(goAiAfter: boolean) {
  if (!applyForm.order_name || !applyForm.station_ids.length) {
    return message.warning('请填写工单名称并至少选择一个站点')
  }
  submitting.value = true
  try {
    const saveUnassigned = applyForm.dispatch_mode === 'ai_pool'
    const { data } = await api.post('/work-orders', {
      order_name: applyForm.order_name,
      order_type: applyForm.order_type,
      project_id: applyForm.project_id,
      station_id: applyForm.station_ids[0],
      station_ids: applyForm.station_ids,
      inspector_id: saveUnassigned ? undefined : applyForm.inspector_id,
      save_as_unassigned: saveUnassigned,
      inspect_start_date: applyForm.inspect_start_date,
      inspect_end_date: applyForm.inspect_end_date,
      inspect_frequency: applyForm.inspect_frequency,
      inspect_cycle_count: applyForm.inspect_cycle_count,
      inspect_count: applyForm.inspect_count,
      remark: applyForm.remark,
    })
    applyOpen.value = false
    applyForm.order_name = ''
    if (goAiAfter && saveUnassigned) {
      message.success(`待派工单 ${data.order_no} 已创建，正在跳转 AI 一键派单`)
      router.push({ path: '/ai-schedule', query: { wo_id: data.id } })
    } else {
      message.success(saveUnassigned ? `工单 ${data.order_no} 已保存为【待派单】` : `工单 ${data.order_no} 已直接派发给师傅`)
      await loadOrders()
    }
  } finally {
    submitting.value = false
  }
}

function openActionModal(type: 'cancel' | 'redispatch', record: any) {
  actionModal.type = type
  actionModal.orderId = record.id
  actionModal.reason = ''
  const firstOnDuty = users.value.find((u) => u.shift_status === 'on_duty' && u.id !== record.inspector_id) || users.value[0]
  actionModal.newInspectorId = firstOnDuty?.id || ''
  actionModal.title = type === 'cancel' ? `确认取消工单：${record.order_name}` : `改派退回工单：${record.order_name}`
  actionModal.open = true
}

async function submitAction() {
  if (actionModal.type === 'cancel') {
    if (!actionModal.reason.trim()) return message.warning('请填写取消原因')
    await api.post(`/work-orders/${actionModal.orderId}/cancel`, { reason: actionModal.reason })
    message.info('已取消工单并通知相关师傅')
  } else if (actionModal.type === 'redispatch') {
    await api.post(`/work-orders/${actionModal.orderId}/redispatch`, { new_inspector_id: actionModal.newInspectorId })
    message.success('已重新改派工单并通知新师傅接单')
  }
  actionModal.open = false
  loadOrders()
}

async function openDetail(id: string) {
  const { data } = await api.get(`/work-orders/${id}`)
  detail.value = data
  detailOpen.value = true
}

async function exportSingle(rec: any) {
  await downloadBlob(`/work-orders/${rec.id}/export`, `${rec.order_no}_工单明细.xlsx`)
}

onMounted(async () => {
  const [pRes, sRes, uRes] = await Promise.all([api.get('/admin/projects'), api.get('/admin/stations'), api.get('/admin/staff-options')])
  projects.value = pRes.data.items || []
  stations.value = sRes.data.items || []
  users.value = uRes.data.items || []
  if (route.query.status) {
    statusQuick.value = String(route.query.status)
    q.status = statusQuick.value
  }
  await loadOrders()
})
</script>
