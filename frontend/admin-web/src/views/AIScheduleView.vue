<template>
  <div>
    <!-- 待派单池（一键选中即可让 AI 给现成工单生成 3 套派单方案） -->
    <div class="page-card" v-if="pendingOrders.length">
      <div class="section-heading">
        <span class="section-heading-title">待派工单池（点击任意待派单自动载入站点与类型）</span>
        <span class="section-heading-sub">共 {{ pendingOrders.length }} 条待分配工单（来源：半月周期计划 / 故障核查转消缺 / 预警特巡）</span>
      </div>
      <div class="pending-grid">
        <div
          v-for="wo in pendingOrders"
          :key="wo.id"
          class="pending-pill"
          :class="{ selected: form.source_work_order_id === wo.id }"
          @click="pickPendingOrder(wo)"
        >
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 4px">
            <span>
              <a-tag :color="typeColor(wo.order_type)">{{ wo.order_type }}</a-tag>
              <a-tag v-if="wo.time_status === '紧急'" color="red">紧急</a-tag>
            </span>
            <span style="font-size: 11px; color: #64748b">{{ wo.order_no }}</span>
          </div>
          <div style="font-weight: 600; font-size: 13px; color: #0f172a">{{ wo.order_name }}</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">
            覆盖 {{ (wo.station_ids || [wo.station_id]).length }} 座站点 · 周期：{{ freqText(wo.inspect_frequency) }}
          </div>
        </div>
      </div>
    </div>

    <!-- 第 1 步：自由选择派单类型（半月巡/周巡/消缺/特巡/设备检查）与范围 -->
    <div class="page-card">
      <div class="section-heading">
        <div>
          <span class="section-heading-title">第一步：自由选择派单类型与目标站点</span>
          <a-tag v-if="linkedPendingOrder" color="purple" closable style="margin-left: 10px" @close="clearLinkedOrder">
            已关联待派单：{{ linkedPendingOrder.order_no }}（派发后自动拆单）
          </a-tag>
        </div>
        <span class="section-heading-sub">系统基于 12 人运维团队当前在手单量、驻点距离与电工资质，一键生成 3 套方案</span>
      </div>

      <!-- 快捷场景切换按钮 -->
      <div style="margin-bottom: 14px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
        <span style="font-size: 13px; color: #475569; font-weight: 600">快速选派单模式：</span>
        <a-radio-group v-model:value="modePreset" button-style="solid" @change="applyModePreset">
          <a-radio-button value="semi_monthly">周期巡检（每{{ periodicCycleDays }}天）</a-radio-button>
          <a-radio-button value="weekly">周巡视</a-radio-button>
          <a-radio-button value="defect">突发故障消缺</a-radio-button>
          <a-radio-button value="special">高温/寒潮/高峰特巡</a-radio-button>
          <a-radio-button value="check">专项设备检查</a-radio-button>
        </a-radio-group>
      </div>

      <a-row :gutter="[12, 12]" align="bottom">
        <a-col :xs="24" :md="12" :xl="5">
          <div class="field-lbl">所属片区项目</div>
          <a-select
            v-model:value="form.project_id"
            style="width: 100%"
            placeholder="请选择项目"
            @change="onProjectChange"
          >
            <a-select-option v-for="p in projects" :key="p.id" :value="p.id">{{ p.project_name }}</a-select-option>
          </a-select>
        </a-col>

        <a-col :xs="24" :md="12" :xl="7">
          <div class="field-lbl">目标场站（支持多选，自动同城派单不跨省）</div>
          <a-select
            v-model:value="form.station_ids"
            mode="multiple"
            style="width: 100%"
            placeholder="请选择需要派单的站点"
            max-tag-count="responsive"
          >
            <a-select-option v-for="s in filteredStations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
          </a-select>
        </a-col>

        <a-col :xs="12" :md="8" :xl="3">
          <div class="field-lbl">巡检频率</div>
          <a-select v-model:value="form.inspect_frequency" style="width: 100%">
            <a-select-option value="半月">每半月一次</a-select-option>
            <a-select-option value="周">每周一次</a-select-option>
            <a-select-option value="日">单次 / 按日</a-select-option>
            <a-select-option value="月">每月一次</a-select-option>
          </a-select>
        </a-col>

        <a-col :xs="12" :md="8" :xl="4">
          <div class="field-lbl">计划执行日期</div>
          <a-input v-model:value="form.schedule_date" type="date" style="width: 100%" />
        </a-col>

        <a-col :xs="24" :md="8" :xl="5">
          <a-button type="primary" size="large" block :loading="generating" @click="generateThreePlans">
            ✨ 生成 3 套建议方案
          </a-button>
        </a-col>
      </a-row>
    </div>

    <!-- 第 2 步：直观对比 3 套建议方案 + 拟派单明细表（支持手动换人） -->
    <template v-if="activeTask && activeTask.scored_plans?.length">
      <div class="page-card">
        <div class="section-heading">
          <span class="section-heading-title">第二步：对比 3 套建议方案并核对派单师傅</span>
          <span class="section-heading-sub">点击方案卡片切换对比，明细表支持直接下拉微调换人</span>
        </div>

        <a-alert
          v-if="cleanExplanation"
          type="info"
          show-icon
          style="margin-bottom: 16px"
          :message="`AI 推荐说明：${cleanExplanation}`"
        />

        <!-- 3 套方案卡片 -->
        <a-row :gutter="16" style="margin-bottom: 18px">
          <a-col :xs="24" :md="8" v-for="(plan, idx) in activeTask.scored_plans" :key="plan.plan_id">
            <div
              class="plan-card"
              :class="{ active: selectedPlanId === plan.plan_id }"
              @click="selectPlan(plan.plan_id)"
            >
              <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px">
                <strong style="font-size: 15px; color: #0f172a">{{ plan.plan_name }}</strong>
                <a-tag :color="idx === 0 ? 'blue' : 'default'">{{ idx === 0 ? '系统首选' : `${plan.scores.total_score} 分` }}</a-tag>
              </div>
              <div style="font-size: 12px; color: #64748b; min-height: 36px; margin-bottom: 12px">{{ plan.strategy }}</div>

              <div class="plan-metrics">
                <div><div class="pm-num">{{ plan.total_subtasks }}</div><div class="pm-lbl">拟派工单</div></div>
                <div><div class="pm-num">{{ plan.staff_count || Object.keys(plan.staff_workload || {}).length }}</div><div class="pm-lbl">投入师傅</div></div>
                <div><div class="pm-num">{{ plan.estimated_total_km }} km</div><div class="pm-lbl">预计总路程</div></div>
                <div><div class="pm-num" style="color: #2563eb">{{ plan.scores.total_score }}</div><div class="pm-lbl">综合评分</div></div>
              </div>
            </div>
          </a-col>
        </a-row>

        <!-- 拟下达工单明细表 -->
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
          <strong style="font-size: 14px; color: #1e293b">
            《{{ currentPlan?.plan_name }}》拟派单明细表（派了谁去哪个站，一目了然）
          </strong>
          <span style="font-size: 12px; color: #64748b">系统已自动过滤休假人员；如需微调可直接下拉换人</span>
        </div>

        <a-table :dataSource="currentAssignments" :pagination="false" size="middle" rowKey="sequence" bordered>
          <a-table-column title="序号" dataIndex="sequence" width="60" />
          <a-table-column title="拟派工单名称" dataIndex="order_name" />
          <a-table-column title="目标站点" dataIndex="station_name" />
          <a-table-column title="计划日期" dataIndex="plan_date" width="112" />
          <a-table-column title="指派运维师傅（可下拉换人）" width="240">
            <template #default="{ record }">
              <a-select
                v-if="activeTask.status !== 'completed'"
                :value="overrides[record.sequence] || record.assignee_id"
                style="width: 100%"
                size="small"
                @change="(val: string) => (overrides[record.sequence] = val)"
              >
                <a-select-option
                  v-for="u in staffOptions"
                  :key="u.id"
                  :value="u.id"
                  :disabled="u.shift_status !== 'on_duty'"
                >
                  {{ u.real_name }} · {{ u.station_name?.slice(0, 4) || '片区' }}（在手{{ u.active_order_count }}单{{ u.shift_status !== 'on_duty' ? '·请假' : '' }}）
                </a-select-option>
              </a-select>
              <strong v-else>{{ record.assignee_name }}</strong>
            </template>
          </a-table-column>
          <a-table-column title="资质标签" width="170">
            <template #default="{ record }">
              <a-tag v-for="sk in (record.assignee_skills || []).slice(0, 2)" :key="sk" color="cyan" style="margin-bottom: 2px">{{ sk }}</a-tag>
            </template>
          </a-table-column>
          <a-table-column title="预计路程" width="95">
            <template #default="{ record }">{{ record.estimated_km === 0 ? '本站驻点' : `${record.estimated_km} km` }}</template>
          </a-table-column>
          <a-table-column title="AI 推荐理由" dataIndex="reason" />
        </a-table>

        <!-- 第 3 步：一键下达指令 -->
        <div v-if="activeTask.status !== 'completed'" class="dispatch-bar">
          <div>
            <strong style="font-size: 15px; color: #0f172a">第三步：确认无误，一键下发给一线师傅</strong>
            <div style="font-size: 12px; color: #64748b; margin-top: 2px">
              已选定「{{ currentPlan?.plan_name }}」，点击确认后系统将按站点与师傅逐条创建正式工单，员工手机端 H5 将立即收到接单提醒
            </div>
          </div>
          <a-button type="primary" size="large" style="background: #16a34a; border-color: #16a34a" :loading="dispatching" @click="confirmDispatch">
            ✅ 确认并一键下发指令
          </a-button>
        </div>

        <!-- 下发成功反馈 -->
        <a-result
          v-if="activeTask.dispatch_result?.work_orders?.length"
          status="success"
          :title="`已成功下发 ${activeTask.dispatch_result.work_orders.length} 条正式工单指令！`"
          :sub-title="`被指派的一线师傅已在手机端收到通知，可在员工端 H5 (${staffH5Url}) 立即接单并 GPS 签到巡检`"
          style="padding: 20px 0 8px"
        >
          <template #extra>
            <a-space>
              <a-button type="primary" @click="router.push('/work-orders')">去工单管理查看接单进度</a-button>
              <a-button :href="staffH5Url" target="_blank">📱 打开员工端 H5 体验接单</a-button>
              <a-button @click="resetForNext">继续派下一批</a-button>
            </a-space>
          </template>
          <div style="max-width: 780px; margin: 0 auto">
            <a-table :dataSource="activeTask.dispatch_result.work_orders" :pagination="false" size="small" rowKey="id">
              <a-table-column title="工单编号" dataIndex="order_no" />
              <a-table-column title="工单名称" dataIndex="order_name" />
              <a-table-column title="目标站点" dataIndex="station_name" />
              <a-table-column title="接单师傅" dataIndex="inspector_name">
                <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
              </a-table-column>
              <a-table-column title="状态" dataIndex="status">
                <template #default="{ text }"><a-tag color="gold">{{ text }}</a-tag></template>
              </a-table-column>
            </a-table>
          </div>
        </a-result>
      </div>
    </template>

    <!-- 近期排班记录 -->
    <div class="page-card" v-if="historyTasks.length">
      <div class="section-heading">
        <span class="section-heading-title">最近 AI 一键派单记录</span>
        <a-button size="small" @click="loadHistory">刷新</a-button>
      </div>
      <a-table :dataSource="historyTasks" :pagination="false" size="small" rowKey="id">
        <a-table-column title="计划日期" dataIndex="schedule_date" width="120" />
        <a-table-column title="状态" width="120">
          <template #default="{ record }">
            <a-tag :color="record.status === 'completed' ? 'green' : (record.status === 'waiting_confirmation' ? 'orange' : 'blue')">
              {{ statusText(record.status) }}
            </a-tag>
          </template>
        </a-table-column>
        <a-table-column title="已派发明细">
          <template #default="{ record }">
            <span v-if="record.dispatch_result?.work_orders?.length">
              已派 {{ record.dispatch_result.work_orders.length }} 单（{{ record.dispatch_result.work_orders.map((w: any) => `${w.station_name}→${w.inspector_name}`).join('；') }}）
            </span>
            <span v-else style="color: #94a3b8">待确认下发</span>
          </template>
        </a-table-column>
        <a-table-column title="操作" width="100">
          <template #default="{ record }">
            <a-button size="small" type="link" @click="loadTaskDetail(record.id)">查看方案</a-button>
          </template>
        </a-table-column>
      </a-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import dayjs from 'dayjs'
import api from '../api/client'

const route = useRoute()
import { getStaffH5Url } from '../utils/h5Url'
const staffH5Url = getStaffH5Url()
const router = useRouter()

const projects = ref<any[]>([])
const stations = ref<any[]>([])
const staffOptions = ref<any[]>([])
const pendingOrders = ref<any[]>([])
const historyTasks = ref<any[]>([])

const generating = ref(false)
const dispatching = ref(false)
const activeTask = ref<any>(null)
const selectedPlanId = ref('A')
const overrides = reactive<Record<number, string>>({})
const modePreset = ref('semi_monthly')
const periodicCycleDays = ref(15)

const form = reactive({
  project_id: '',
  station_ids: [] as string[],
  order_type: '巡视',
  schedule_date: dayjs().format('YYYY-MM-DD'),
  inspect_frequency: '半月',
  inspect_cycle_count: 1,
  inspect_count: 1,
  source_work_order_id: undefined as string | undefined,
})

const filteredStations = computed(() =>
  form.project_id ? stations.value.filter((s) => s.project_id === form.project_id) : stations.value
)

const linkedPendingOrder = computed(() =>
  pendingOrders.value.find((w) => w.id === form.source_work_order_id) || null
)

const currentPlan = computed(() => {
  const list = activeTask.value?.scored_plans || []
  return list.find((p: any) => p.plan_id === selectedPlanId.value) || list[0] || null
})

const currentAssignments = computed(() => currentPlan.value?.assignments || [])

const cleanExplanation = computed(() =>
  String(activeTask.value?.plan_explanation || '')
    .replace(/[*#`|]/g, '')
    .replace(/---+/g, '')
    .trim()
)

function typeColor(t: string) {
  return ({ 巡视: 'blue', 特巡: 'orange', 消缺: 'red', 设备检查: 'cyan', 其他: 'default' } as any)[t] || 'blue'
}
function freqText(f?: string) {
  return ({ 半月: '每半月一次', 周: '每周一次', 日: '单次/按日', 月: '每月一次' } as any)[f || '日'] || f
}
function statusText(s: string) {
  return ({ completed: '已下发生效', waiting_confirmation: '待确认派单', running: '排班计算中', replanning: '重排中', failed: '校验未通过' } as any)[s] || s
}

function applyModePreset() {
  form.source_work_order_id = undefined
  if (modePreset.value === 'semi_monthly') {
    form.order_type = '巡视'
    form.inspect_frequency = '半月'
    form.station_ids = filteredStations.value.slice(0, 4).map((s) => s.id)
  } else if (modePreset.value === 'weekly') {
    form.order_type = '巡视'
    form.inspect_frequency = '周'
    form.station_ids = filteredStations.value.slice(0, 3).map((s) => s.id)
  } else if (modePreset.value === 'defect') {
    form.order_type = '消缺'
    form.inspect_frequency = '日'
    form.station_ids = filteredStations.value.slice(0, 1).map((s) => s.id)
  } else if (modePreset.value === 'special') {
    form.order_type = '特巡'
    form.inspect_frequency = '日'
    form.station_ids = filteredStations.value.slice(0, 3).map((s) => s.id)
  } else if (modePreset.value === 'check') {
    form.order_type = '设备检查'
    form.inspect_frequency = '半月'
    form.station_ids = filteredStations.value.slice(0, 2).map((s) => s.id)
  }
}

async function pickPendingOrder(wo: any) {
  form.source_work_order_id = wo.id
  form.project_id = wo.project_id
  form.station_ids = wo.station_ids?.length ? [...wo.station_ids] : [wo.station_id]
  form.order_type = wo.order_type
  form.inspect_frequency = wo.inspect_frequency || '半月'
  form.inspect_cycle_count = wo.inspect_cycle_count || 1
  form.inspect_count = wo.inspect_count || 1
  syncModeFromForm()
  await loadStaffOptions()
  message.info(`已载入待派单「${wo.order_name}」，点击右侧按钮立即生成 3 套派单方案`)
}

function clearLinkedOrder() {
  form.source_work_order_id = undefined
}

function syncModeFromForm() {
  if (form.order_type === '消缺') modePreset.value = 'defect'
  else if (form.order_type === '特巡') modePreset.value = 'special'
  else if (form.order_type === '设备检查') modePreset.value = 'check'
  else if (form.inspect_frequency === '周') modePreset.value = 'weekly'
  else modePreset.value = 'semi_monthly'
}

async function loadStaffOptions() {
  const { data } = await api.get('/admin/staff-options', { params: { project_id: form.project_id || undefined } })
  staffOptions.value = data.items || []
}

async function onProjectChange() {
  form.source_work_order_id = undefined
  form.station_ids = filteredStations.value.slice(0, 4).map((s) => s.id)
  await loadStaffOptions()
}

function selectPlan(planId: string) {
  selectedPlanId.value = planId
  Object.keys(overrides).forEach((k) => delete overrides[Number(k)])
}

async function generateThreePlans() {
  if (!form.station_ids.length) {
    return message.warning('请至少选择一个目标场站')
  }
  generating.value = true
  try {
    const { data } = await api.post('/ai/schedule/one-click', {
      project_id: form.project_id || undefined,
      station_id: form.station_ids[0],
      station_ids: form.station_ids,
      order_type: form.order_type,
      schedule_date: form.schedule_date,
      inspect_frequency: form.inspect_frequency,
      inspect_cycle_count: form.inspect_cycle_count,
      inspect_count: form.inspect_count,
      source_work_order_id: form.source_work_order_id,
    })
    activeTask.value = data
    selectedPlanId.value = data.scored_plans?.[0]?.plan_id || 'A'
    Object.keys(overrides).forEach((k) => delete overrides[Number(k)])
    message.success('已生成 3 套建议方案，请核对下方派单明细后确认下发')
    await loadHistory()
  } finally {
    generating.value = false
  }
}

async function confirmDispatch() {
  if (!activeTask.value) return
  dispatching.value = true
  try {
    const adjustments = Object.entries(overrides).map(([seq, uid]) => ({
      sequence: Number(seq),
      assignee_id: uid,
    }))
    const { data } = await api.post(`/ai/agent/tasks/${activeTask.value.task_id}/confirm`, {
      approved: true,
      plan_id: selectedPlanId.value,
      adjustments,
    })
    activeTask.value = data.task
    form.source_work_order_id = undefined
    const cnt = data.task?.dispatch_result?.work_orders?.length || 1
    message.success(`指令下发成功！已生成 ${cnt} 条正式工单并通知一线师傅接单`)
    await Promise.all([loadPendingOrders(), loadHistory(), loadStaffOptions()])
  } finally {
    dispatching.value = false
  }
}

async function loadTaskDetail(id: string) {
  const { data } = await api.get(`/ai/agent/tasks/${id}`)
  activeTask.value = data
  selectedPlanId.value = data.selected_plan?.plan_id || data.scored_plans?.[0]?.plan_id || 'A'
}

async function loadPendingOrders() {
  const { data } = await api.get('/work-orders', { params: { status: '待派单' } })
  pendingOrders.value = data.items || []
}

async function loadHistory() {
  const { data } = await api.get('/ai/agent/tasks')
  const all = data.items || []
  const confirmed = all.filter((t: any) => t.status === 'completed')
  const latestDraft = all.find((t: any) => t.status === 'waiting_confirmation')
  historyTasks.value = [...(latestDraft ? [latestDraft] : []), ...confirmed].slice(0, 8)
}

function resetForNext() {
  activeTask.value = null
  form.source_work_order_id = undefined
  Object.keys(overrides).forEach((k) => delete overrides[Number(k)])
}

onMounted(async () => {
  const [pRes, sRes] = await Promise.all([api.get('/admin/projects'), api.get('/admin/stations')])
  projects.value = pRes.data.items || []
  stations.value = sRes.data.items || []
  try {
    const paramRes = await api.get('/admin/system/params')
    const woRule = (paramRes.data.items || []).find((x: any) => x.param_key === 'work_order_rules')
    if (woRule?.param_value?.periodic_cycle_days) {
      periodicCycleDays.value = Number(woRule.param_value.periodic_cycle_days)
    }
  } catch {
    // Non-platform roles may not have access to /admin/system/params
  }
  await Promise.all([loadPendingOrders(), loadHistory()])

  const qWoId = route.query.wo_id as string | undefined
  if (qWoId) {
    const found = pendingOrders.value.find((w) => w.id === qWoId)
    if (found) {
      await pickPendingOrder(found)
      return
    }
  }

  if (route.query.project_id) {
    form.project_id = String(route.query.project_id)
  } else if (projects.value.length) {
    form.project_id = projects.value[0].id
  }

  if (route.query.station_ids) {
    form.station_ids = String(route.query.station_ids).split(',').filter(Boolean)
  } else {
    form.station_ids = filteredStations.value.slice(0, 4).map((s) => s.id)
  }

  if (route.query.order_type) form.order_type = String(route.query.order_type)
  if (route.query.frequency) form.inspect_frequency = String(route.query.frequency)
  syncModeFromForm()
  await loadStaffOptions()
})
</script>

<style scoped>
.pending-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 10px;
}
.pending-pill {
  border: 1.5px solid #e2e8f0;
  border-radius: 10px;
  padding: 10px 12px;
  background: #fafafa;
  cursor: pointer;
  transition: all 0.15s ease;
}
.pending-pill:hover {
  border-color: #93c5fd;
  background: #f0f7ff;
}
.pending-pill.selected {
  border-color: #2563eb;
  background: #eff6ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.12);
}
.field-lbl {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 6px;
}
.plan-card {
  border: 1.5px solid #e2e8f0;
  border-radius: 10px;
  padding: 16px;
  background: #ffffff;
  cursor: pointer;
  transition: all 0.15s ease;
}
.plan-card:hover {
  border-color: #93c5fd;
}
.plan-card.active {
  border-color: #2563eb;
  background: #f8fbff;
  box-shadow: 0 4px 14px rgba(37, 99, 235, 0.12);
}
.plan-metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  text-align: center;
  padding-top: 10px;
  border-top: 1px solid #f1f5f9;
}
.pm-num {
  font-size: 16px;
  font-weight: 700;
  color: #0f172a;
}
.pm-lbl {
  font-size: 11px;
  color: #64748b;
  margin-top: 2px;
}
.dispatch-bar {
  margin-top: 18px;
  padding: 16px 20px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  border-radius: 10px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
</style>
