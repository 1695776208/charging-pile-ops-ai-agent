<template>
  <div :class="embedded ? '' : 'page-card'">
    <div v-if="section === 'rules' || (!section && activeTab === 'rules')">
      <a-row :gutter="20">
        <a-col :xs="24" :lg="14">
          <a-form layout="vertical">
            <div class="param-group-title">一、周期巡检与派单负荷规范</div>
            <a-row :gutter="16">
              <a-col :span="12">
                <a-form-item label="默认周期巡检间隔（天，15天=每半个月一次）">
                  <a-input-number v-model:value="form.periodic_cycle_days" :min="1" :max="60" style="width: 100%" />
                </a-form-item>
              </a-col>
              <a-col :span="12">
                <a-form-item label="每位师傅每日最多接单上限（单）">
                  <a-input-number v-model:value="form.max_daily_subtasks_per_staff" :min="1" :max="30" style="width: 100%" />
                </a-form-item>
              </a-col>
            </a-row>

            <a-row :gutter="16">
              <a-col :span="12">
                <a-form-item label="现场 GPS 签到允许定位偏差（米）">
                  <a-input-number v-model:value="form.gps_max_distance_meters" :min="50" :max="5000" :step="50" style="width: 100%" />
                </a-form-item>
              </a-col>
              <a-col :span="12">
                <a-form-item label="工单快到期提前提醒时间（小时）">
                  <a-input-number v-model:value="form.due_soon_hours" :min="1" :max="72" style="width: 100%" />
                </a-form-item>
              </a-col>
            </a-row>

            <div class="param-group-title">二、高温 / 寒潮 / 用电高峰自动特巡预警阈值</div>
            <a-row :gutter="16">
              <a-col :span="8">
                <a-form-item label="高温特巡触发（℃ 以上）">
                  <a-input-number v-model:value="form.high_temp_alert_c" :min="28" :max="50" style="width: 100%" />
                </a-form-item>
              </a-col>
              <a-col :span="8">
                <a-form-item label="寒潮特巡触发（℃ 以下）">
                  <a-input-number v-model:value="form.low_temp_alert_c" :min="-20" :max="15" style="width: 100%" />
                </a-form-item>
              </a-col>
              <a-col :span="8">
                <a-form-item label="高峰负荷特巡触发（%）">
                  <a-input-number v-model:value="form.peak_load_alert_pct" :min="50" :max="100" style="width: 100%" />
                </a-form-item>
              </a-col>
            </a-row>

            <div class="param-group-title">三、AI 辅助与安全开关</div>
            <a-row :gutter="16">
              <a-col :span="8">
                <a-form-item label="自动预警高温/高峰特巡">
                  <a-switch v-model:checked="form.auto_special_patrol_advisory" checked-children="已开启" un-checked-children="关闭" />
                </a-form-item>
              </a-col>
              <a-col :span="8">
                <a-form-item label="AI 派单需人工确认后下发">
                  <a-switch v-model:checked="form.require_human_confirmation" checked-children="必须确认" un-checked-children="自动派发" />
                </a-form-item>
              </a-col>
              <a-col :span="8">
                <a-form-item label="巡检异常必须上传照片">
                  <a-switch v-model:checked="form.require_photo_on_abnormal" checked-children="必填" un-checked-children="选填" />
                </a-form-item>
              </a-col>
            </a-row>

            <a-space>
              <a-button type="primary" :loading="saving" @click="saveParams">保存设置并立即生效</a-button>
              <span style="font-size: 12px; color: #94a3b8">当前规则版本：{{ currentVersion }}</span>
            </a-space>
          </a-form>
        </a-col>

        <a-col :xs="24" :lg="10">
          <div style="background: #f8fafc; border: 1px solid #edf0f5; border-radius: 10px; padding: 16px">
            <div class="param-group-title" style="margin-top: 0">快捷检测与定时报告维护</div>
            <div style="font-size: 13px; color: #475569; margin-bottom: 14px; line-height: 1.7">
              系统已自动定时巡检快到期/逾期工单，并按日/周/月自动出运营简报。您也可随时手动触发一次：
            </div>
            <a-space direction="vertical" style="width: 100%">
              <a-button block @click="runManualJob('JOB_OVERDUE_SCAN')">立即检测快到期/逾期工单并通知师傅</a-button>
              <a-button block @click="runManualJob('JOB_DAILY_REPORT')">立即生成今日运营简报并推送飞书</a-button>
            </a-space>

            <a-divider />
            <div class="param-group-title">当前场站安全与风险提示</div>
            <div v-if="alerts" style="font-size: 13px; line-height: 2">
              <div>逾期未闭环工单：<a-tag :color="alerts.overdue_work_orders ? 'red' : 'green'">{{ alerts.overdue_work_orders }} 单</a-tag></div>
              <div>待核查故障记录：<a-tag :color="alerts.unverified_faults ? 'orange' : 'green'">{{ alerts.unverified_faults }} 条</a-tag></div>
              <div v-if="alerts.missing_extinguisher_stations?.length" style="color: #dc2626">
                缺少灭火器站台：{{ alerts.missing_extinguisher_stations.join('、') }}
              </div>
            </div>
          </div>
        </a-col>
      </a-row>
    </div>

    <div v-if="section === 'logs' || (!section && activeTab === 'logs')">
      <a-space style="margin-bottom: 12px">
        <a-select v-model:value="logType" placeholder="全部操作类型" allow-clear style="width: 160px" @change="loadLogs">
          <a-select-option value="operation">业务操作</a-select-option>
          <a-select-option value="login">用户登录</a-select-option>
          <a-select-option value="rule_change">参数调整</a-select-option>
          <a-select-option value="dispatch_audit">AI 派单通知</a-select-option>
          <a-select-option value="ai_audit">AI 诊断与报告</a-select-option>
        </a-select>
        <a-button @click="loadLogs">刷新日志</a-button>
      </a-space>

      <a-table :dataSource="logs" rowKey="id" size="middle">
        <a-table-column title="类型" dataIndex="log_type" width="120">
          <template #default="{ text }"><a-tag color="blue">{{ logTypeLabel(text) }}</a-tag></template>
        </a-table-column>
        <a-table-column title="操作内容" dataIndex="action" />
        <a-table-column title="操作人" dataIndex="operator_name" width="150" />
        <a-table-column title="操作时间" width="170">
          <template #default="{ record }">{{ formatTime(record.created_at) }}</template>
        </a-table-column>
      </a-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { message } from 'ant-design-vue'
import api from '../api/client'

const props = defineProps<{ embedded?: boolean; section?: 'rules' | 'logs' }>()

const route = useRoute()
const activeTab = ref(String(route.query.tab || 'rules'))
const saving = ref(false)
const currentVersion = ref('v1.0.0')
const alerts = ref<any>(null)
const logs = ref<any[]>([])
const logType = ref<string | undefined>(undefined)

const form = reactive({
  periodic_cycle_days: 15,
  max_daily_subtasks_per_staff: 6,
  gps_max_distance_meters: 500,
  due_soon_hours: 12,
  max_replan_count: 3,
  high_temp_alert_c: 35,
  low_temp_alert_c: 5,
  peak_load_alert_pct: 85,
  auto_special_patrol_advisory: true,
  require_human_confirmation: true,
  require_photo_on_abnormal: true,
})

watch(() => route.query.tab, (val) => {
  if (val && !props.section) activeTab.value = String(val)
})

function logTypeLabel(t: string) {
  return ({ operation: '业务操作', login: '用户登录', rule_change: '参数调整', plan_audit: '排班方案', dispatch_audit: '派单通知', ai_audit: 'AI 辅助' } as any)[t] || '系统记录'
}

function formatTime(iso?: string) {
  return iso ? iso.slice(0, 16).replace('T', ' ') : ''
}

async function loadAll() {
  const [pRes, mRes] = await Promise.all([api.get('/admin/system/params'), api.get('/integrations/monitor/overview')])
  const items = pRes.data.items || []
  const byKey = Object.fromEntries(items.map((x: any) => [x.param_key, x]))
  if (byKey.work_order_rules) {
    currentVersion.value = byKey.work_order_rules.rule_version
    form.periodic_cycle_days = byKey.work_order_rules.param_value?.periodic_cycle_days ?? 15
    form.max_daily_subtasks_per_staff = byKey.work_order_rules.param_value?.max_daily_subtasks_per_staff ?? 6
    form.max_replan_count = byKey.work_order_rules.param_value?.max_replan_count ?? 3
  }
  if (byKey.inspection_rules) {
    form.gps_max_distance_meters = byKey.inspection_rules.param_value?.gps_max_distance_meters ?? 500
    form.high_temp_alert_c = byKey.inspection_rules.param_value?.high_temp_alert_c ?? 35
    form.low_temp_alert_c = byKey.inspection_rules.param_value?.low_temp_alert_c ?? 5
    form.peak_load_alert_pct = byKey.inspection_rules.param_value?.peak_load_alert_pct ?? 85
    form.require_photo_on_abnormal = byKey.inspection_rules.param_value?.require_photo_on_abnormal ?? true
  }
  if (byKey.reminder_rules) {
    form.due_soon_hours = byKey.reminder_rules.param_value?.due_soon_hours ?? 12
  }
  if (byKey.ai_switches) {
    form.require_human_confirmation = byKey.ai_switches.param_value?.require_human_confirmation ?? true
    form.auto_special_patrol_advisory = byKey.ai_switches.param_value?.auto_special_patrol_advisory ?? true
  }
  alerts.value = mRes.data?.alerts || null
  await loadLogs()
}

async function saveParams() {
  saving.value = true
  try {
    const { data } = await api.put('/admin/system/params/work_order_rules', {
      param_value: {
        supported_types: ['巡视', '特巡', '消缺', '设备检查', '其他'],
        periodic_cycle_days: form.periodic_cycle_days,
        max_daily_subtasks_per_staff: form.max_daily_subtasks_per_staff,
        max_replan_count: form.max_replan_count,
        lock_completed_on_replan: true,
      },
      bump_version: true,
    })
    await api.put('/admin/system/params/inspection_rules', {
      param_value: {
        frequencies: ['半月', '周', '日', '月'],
        gps_max_distance_meters: form.gps_max_distance_meters,
        high_temp_alert_c: form.high_temp_alert_c,
        low_temp_alert_c: form.low_temp_alert_c,
        peak_load_alert_pct: form.peak_load_alert_pct,
        require_photo_on_abnormal: form.require_photo_on_abnormal,
        remark_max_length: 200,
      },
      bump_version: false,
    })
    await api.put('/admin/system/params/reminder_rules', {
      param_value: { due_soon_hours: form.due_soon_hours, channels: ['in_app', 'feishu'] },
      bump_version: false,
    })
    await api.put('/admin/system/params/ai_switches', {
      param_value: {
        ai_enabled: true,
        require_human_confirmation: form.require_human_confirmation,
        auto_special_patrol_advisory: form.auto_special_patrol_advisory,
        llm_fallback_enabled: true,
      },
      bump_version: false,
    })
    currentVersion.value = data.rule_version
    message.success(`业务规则与预警阈值已保存并实时生效（版本 ${data.rule_version}）`)
    loadLogs()
  } finally {
    saving.value = false
  }
}

async function runManualJob(code: string) {
  await api.post(`/admin/system/jobs/${code}/run`)
  message.success('执行完成')
  loadAll()
}

async function loadLogs() {
  const { data } = await api.get('/admin/system/logs', { params: { log_type: logType.value } })
  logs.value = data.items || []
}

onMounted(loadAll)
</script>

<style scoped>
.param-group-title {
  font-size: 14px;
  font-weight: 700;
  color: #1e293b;
  margin: 10px 0 12px;
  padding-left: 8px;
  border-left: 3px solid #2563eb;
}
</style>
