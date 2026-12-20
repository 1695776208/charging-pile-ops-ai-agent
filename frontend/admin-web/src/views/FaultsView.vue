<template>
  <div>
    <!-- 故障监管 KPI（纯平台管理员核查视角，无草稿箱） -->
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="24" :md="8">
        <div class="kpi-tile" @click="tab = 'all'; loadFaults()">
          <div style="font-size: 24px; font-weight: 700">{{ summary.reported_total }} 起</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">一线师傅累计上报故障</div>
        </div>
      </a-col>
      <a-col :xs="24" :md="8">
        <div class="kpi-tile" @click="tab = 'pending'; loadFaults()">
          <div style="font-size: 24px; font-weight: 700; color: #dc2626">{{ summary.pending_count }} 起</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">待核查故障（核查后自动转待派消缺单）</div>
        </div>
      </a-col>
      <a-col :xs="24" :md="8">
        <div class="kpi-tile" @click="tab = 'verified'; loadFaults()">
          <div style="font-size: 24px; font-weight: 700; color: #16a34a">{{ summary.verified_count }} 起</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">已完成核查闭环</div>
        </div>
      </a-col>
    </a-row>

    <div class="page-card">
      <a-alert
        type="info"
        show-icon
        style="margin-bottom: 14px"
        message="故障流转说明：现场故障由一线运维师傅在手机员工端 H5 拍照上报；平台管理员在此核查，点击「核查通过」后将自动生成【待派单】消缺工单，可一键跳转 AI 派单。"
      />

      <a-space wrap style="width: 100%; justify-content: space-between; margin-bottom: 14px">
        <a-space wrap>
          <a-radio-group v-model:value="tab" button-style="solid" size="small" @change="loadFaults">
            <a-radio-button value="all">全部故障</a-radio-button>
            <a-radio-button value="pending">待核查 ({{ summary.pending_count }})</a-radio-button>
            <a-radio-button value="verified">已核查</a-radio-button>
          </a-radio-group>
          <a-input-search v-model:value="keyword" placeholder="站点名称/桩资产码模糊搜索" style="width: 240px" @search="loadFaults" allow-clear />
          <a-select v-model:value="levelFilter" placeholder="故障等级" allow-clear style="width: 120px" @change="loadFaults">
            <a-select-option value="一般">一般</a-select-option>
            <a-select-option value="严重">严重</a-select-option>
            <a-select-option value="危急">危急</a-select-option>
          </a-select>
        </a-space>
        <a-button @click="loadFaults">刷新列表</a-button>
      </a-space>

      <!-- 故障卡片网格 -->
      <a-empty v-if="!faults.length" description="暂无符合条件的故障记录" />
      <a-row :gutter="14">
        <a-col :xs="24" :md="12" :xl="8" v-for="f in faults" :key="f.id" style="margin-bottom: 14px">
          <a-card size="small" hoverable>
            <template #title>
              <span class="mono" style="font-size: 13px">{{ f.fault_no }}</span>
              <a-tag :color="levelColor(f.fault_level)" style="margin-left: 8px">{{ f.fault_level }}</a-tag>
            </template>
            <template #extra>
              <a-tag :color="f.status === '核查通过' ? 'green' : (f.status === '待核查' ? 'orange' : 'default')">{{ f.status }}</a-tag>
            </template>
            <div style="font-weight: 600">{{ f.station_name }} · <span class="mono">{{ f.pile_asset_code }}</span></div>
            <div style="font-size: 12px; color: #64748b; margin: 4px 0">{{ f.fault_category }} ｜ 上报师傅：{{ f.reporter_name }}</div>
            <p style="font-size: 13px; color: #334155; min-height: 40px; margin-bottom: 8px">{{ f.description }}</p>
            <div v-if="f.images?.length" style="margin-bottom: 10px">
              <a-image-preview-group>
                <a-space wrap :size="8">
                  <a-image
                    v-for="(img, idx) in f.images"
                    :key="idx"
                    :src="img"
                    :width="136"
                    :height="82"
                    style="object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1; cursor: pointer"
                  />
                </a-space>
              </a-image-preview-group>
              <div style="font-size: 11px; color: #94a3b8; margin-top: 3px">现场上传照片（共 {{ f.images.length }} 张，点击可放大查看）</div>
            </div>
            <a-space wrap>
              <a-button v-if="f.status === '待核查'" size="small" type="primary" @click="openVerify(f)">故障核查转消缺</a-button>
              <a-button size="small" @click="runAIDiagnose(f)">🤖 AI 根因诊断</a-button>
            </a-space>
          </a-card>
        </a-col>
      </a-row>
    </div>

    <!-- 故障核查弹窗 -->
    <a-modal v-model:open="verifyOpen" title="故障核查与自动转待派消缺" width="560px" @ok="submitVerify" ok-text="提交核查结果">
      <a-form layout="vertical" v-if="activeFault">
        <a-alert :message="`${activeFault.station_name} · ${activeFault.pile_asset_code}：${activeFault.description}`" type="warning" style="margin-bottom: 12px" />
        <div v-if="activeFault.images?.length" style="margin-bottom: 12px">
          <div style="font-size: 12px; color: #64748b; margin-bottom: 6px">一线师傅现场拍摄照片（点击放大）：</div>
          <a-image-preview-group>
            <a-space wrap :size="8">
              <a-image
                v-for="(img, idx) in activeFault.images"
                :key="idx"
                :src="img"
                :width="140"
                :height="86"
                style="object-fit: cover; border-radius: 6px; border: 1px solid #cbd5e1"
              />
            </a-space>
          </a-image-preview-group>
        </div>
        <a-form-item label="核查结论">
          <a-radio-group v-model:value="verifyForm.verify_status">
            <a-radio value="核查通过">核查通过（属实，安排消缺）</a-radio>
            <a-radio value="核查驳回">核查驳回（误报或已自愈）</a-radio>
          </a-radio-group>
        </a-form-item>
        <a-form-item label="复核严重等级">
          <a-select v-model:value="verifyForm.verify_level">
            <a-select-option value="一般">一般</a-select-option>
            <a-select-option value="严重">严重</a-select-option>
            <a-select-option value="危急">危急</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="核查说明"><a-textarea v-model:value="verifyForm.verify_desc" :rows="3" /></a-form-item>
        <a-checkbox v-if="verifyForm.verify_status === '核查通过'" v-model:checked="verifyForm.auto_create_work_order">
          核查通过后自动生成【待派单】消缺工单（随后可一键去 AI 派单）
        </a-checkbox>
      </a-form>
    </a-modal>

    <!-- 核查通过后一键去 AI 派单提示弹窗 -->
    <a-modal v-model:open="afterVerifyOpen" title="故障已核查通过并转入待派单池" :footer="null" width="460px">
      <a-result
        status="success"
        :title="`已自动生成待派消缺工单 ${createdOrderInfo.order_no}`"
        sub-title="现在即可前往「AI 一键派单」，由系统择优匹配具备高压/液冷资质且就近的在岗师傅"
        style="padding: 8px 0"
      >
        <template #extra>
          <a-space>
            <a-button @click="afterVerifyOpen = false">留在故障页</a-button>
            <a-button type="primary" @click="goDispatchCreated">✨ 立即去 AI 一键派单</a-button>
          </a-space>
        </template>
      </a-result>
    </a-modal>

    <!-- AI 根因诊断抽屉 -->
    <a-drawer v-model:open="diagOpen" title="🤖 AI 智能故障诊断建议" width="580px">
      <a-spin :spinning="diagLoading">
        <template v-if="diagResult">
          <a-alert type="info" :message="cleanText(diagResult.diagnosis_text)" style="margin-bottom: 14px" />
          <h4>最可能故障原因</h4>
          <ul style="line-height: 1.8"><li v-for="c in diagResult.root_causes" :key="c">{{ c }}</li></ul>
          <h4>标准现场处置步骤</h4>
          <ol style="line-height: 1.8"><li v-for="s in diagResult.sop_steps" :key="s">{{ s }}</li></ol>
          <h4>参考知识库手册</h4>
          <a-tag v-for="r in diagResult.rag_references" :key="r.id" color="blue" style="margin-bottom: 6px">
            《{{ r.title }}》({{ r.category }})
          </a-tag>
        </template>
      </a-spin>
    </a-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import api from '../api/client'

const router = useRouter()
const tab = ref('all')
const keyword = ref('')
const levelFilter = ref<string | undefined>(undefined)
const faults = ref<any[]>([])
const summary = ref({ reported_total: 0, verified_count: 0, pending_count: 0, draft_count: 0 })

const verifyOpen = ref(false)
const activeFault = ref<any>(null)
const verifyForm = reactive({ fault_id: '', verify_status: '核查通过', verify_level: '严重', verify_desc: '', auto_create_work_order: true })

const afterVerifyOpen = ref(false)
const createdOrderInfo = reactive({ id: '', order_no: '' })

const diagOpen = ref(false)
const diagLoading = ref(false)
const diagResult = ref<any>(null)

function levelColor(lvl: string) {
  return ({ 一般: 'blue', 严重: 'orange', 危急: 'red' } as any)[lvl] || 'default'
}
function cleanText(raw?: string) {
  return String(raw || '').replace(/[#*`|]/g, '').replace(/---+/g, ' ').trim()
}

async function loadFaults() {
  const { data } = await api.get('/faults', { params: { tab: tab.value, keyword: keyword.value || undefined, fault_level: levelFilter.value } })
  // 管理端不显示工人未提交的草稿
  faults.value = (data.items || []).filter((x: any) => x.status !== '待上报')
  summary.value = data.summary || summary.value
}

function openVerify(f: any) {
  activeFault.value = f
  verifyForm.fault_id = f.id
  verifyForm.verify_status = '核查通过'
  verifyForm.verify_level = f.fault_level
  verifyForm.verify_desc = '已复核现场照片与桩端告警，确认故障属实，生成待派消缺工单'
  verifyForm.auto_create_work_order = true
  verifyOpen.value = true
}

async function submitVerify() {
  const { data } = await api.post('/faults/verify', verifyForm)
  verifyOpen.value = false
  await loadFaults()
  if (data.created_work_order_no) {
    createdOrderInfo.id = data.created_work_order_id || ''
    createdOrderInfo.order_no = data.created_work_order_no
    afterVerifyOpen.value = true
  } else {
    message.success('故障核查结果已提交')
  }
}

function goDispatchCreated() {
  afterVerifyOpen.value = false
  router.push({ path: '/ai-schedule', query: createdOrderInfo.id ? { wo_id: createdOrderInfo.id } : { order_type: '消缺' } })
}

async function runAIDiagnose(f: any) {
  diagOpen.value = true
  diagLoading.value = true
  diagResult.value = null
  try {
    const { data } = await api.post('/ai/fault/diagnose', {
      fault_id: f.id,
      station_id: f.station_id,
      pile_asset_code: f.pile_asset_code,
      description: f.description,
      fault_level: f.fault_level,
    })
    diagResult.value = data
  } finally {
    diagLoading.value = false
  }
}

onMounted(loadFaults)
</script>
