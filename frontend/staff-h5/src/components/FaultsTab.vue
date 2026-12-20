<template>
  <div>
    <!-- Level 2: 独立故障上报页（参考商业小程序 fault-report.vue） -->
    <template v-if="mode === 'report'">
      <div class="sub-header">
        <button class="back-btn" @click="mode = 'list'">‹ 返回列表</button>
        <strong style="font-size: 15px">{{ form.id ? '编辑草稿并上报' : '现场故障拍照上报' }}</strong>
      </div>

      <div class="card">
        <label class="field-label">所属片区项目</label>
        <select v-model="form.project_id" class="select" @change="onProjectChange">
          <option v-for="p in cascade.projects" :key="p.id" :value="p.id">{{ p.project_name }}</option>
        </select>

        <label class="field-label">所属场站</label>
        <select v-model="form.station_id" class="select" @change="onStationChange">
          <option v-for="s in filteredStations" :key="s.id" :value="s.id">{{ s.station_name }}</option>
        </select>

        <label class="field-label">故障充电桩（资产码）</label>
        <select v-model="form.pile_id" class="select">
          <option v-for="p in filteredPiles" :key="p.id" :value="p.id">
            {{ p.asset_code }} · {{ p.pile_name }} ({{ p.rated_power_kw }}kW)
          </option>
        </select>
      </div>

      <div class="card">
        <label class="field-label">故障严重等级</label>
        <div class="lv-row">
          <span
            v-for="lv in ['一般', '严重', '危急']"
            :key="lv"
            class="lv-btn"
            :class="[form.fault_level === lv ? `on-${lv}` : '']"
            @click="form.fault_level = lv"
          >
            {{ lv }}
          </span>
        </div>

        <label class="field-label" style="margin-top: 12px">常见故障类别（点击快选）</label>
        <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px">
          <span
            v-for="c in faultCats"
            :key="c"
            class="pill"
            :class="{ active: form.fault_category === c }"
            @click="form.fault_category = c"
          >
            {{ c }}
          </span>
        </div>

        <label class="field-label" style="margin-top: 12px">故障现象描述（限200字）</label>
        <textarea
          v-model="form.description"
          class="textarea"
          rows="4"
          maxlength="200"
          placeholder="请描述告警代码、模块温度、枪头状态或异常声音..."
        ></textarea>
        <div style="text-align: right; font-size: 11px; color: #94a3b8; margin-top: -6px">{{ form.description.length }} / 200</div>
      </div>

      <div class="card">
        <div class="card-title">
          <span>📷 现场故障照片（{{ form.images.length }}/4）</span>
          <span style="font-size: 11px; color: #64748b">支持拍照或相册多选</span>
        </div>
        <div class="img-grid">
          <div class="img-item" v-for="(img, i) in form.images" :key="i">
            <img :src="img" />
            <span class="img-del" @click="form.images.splice(i, 1)">×</span>
          </div>
          <label v-if="form.images.length < 4" class="img-add-box">
            <span>+</span>
            <span style="font-size: 10px">拍故障</span>
            <input type="file" accept="image/*" style="display: none" @change="uploadPhoto" />
          </label>
        </div>
      </div>

      <div style="display: flex; gap: 10px; padding: 4px 12px 24px">
        <button class="btn ghost block" style="flex: 1" :disabled="submitting" @click="submitReport(true)">暂存草稿</button>
        <button class="btn danger block" style="flex: 2" :disabled="submitting" @click="submitReport(false)">
          {{ submitting ? '上报中...' : '🚨 确认上报平台' }}
        </button>
      </div>
    </template>

    <!-- Level 1: 故障记录列表 -->
    <template v-else>
      <div class="pill-row">
        <span class="pill" :class="{ active: tab === 'all' }" @click="tab = 'all'; loadFaults()">全部 ({{ summary.reported_total }})</span>
        <span class="pill" :class="{ active: tab === 'pending' }" @click="tab = 'pending'; loadFaults()">待核查 ({{ summary.pending_count }})</span>
        <span class="pill" :class="{ active: tab === 'verified' }" @click="tab = 'verified'; loadFaults()">已核查 ({{ summary.verified_count }})</span>
        <span class="pill" :class="{ active: tab === 'draft' }" @click="tab = 'draft'; loadFaults()">草稿箱 ({{ summary.draft_count }})</span>
      </div>

      <div class="card" style="padding: 10px; display: flex; gap: 8px; align-items: center">
        <input v-model="keyword" class="input" style="margin: 0; flex: 1" placeholder="搜索站点名称 / 桩资产码..." @keyup.enter="loadFaults" />
        <button class="btn ghost sm" @click="loadFaults">查询</button>
      </div>

      <div v-if="!faults.length" class="card" style="text-align: center; color: #64748b; padding: 34px 16px">
        <div style="font-size: 28px; margin-bottom: 8px">🚨</div>
        <div>暂无故障上报记录</div>
        <div style="font-size: 12px; color: #94a3b8; margin-top: 6px">点击右下角「＋ 故障上报」快速拍照上报</div>
      </div>

      <div class="card" v-for="f in faults" :key="f.id">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <span>
            <span class="tag" :class="f.fault_level === '危急' ? 'red' : (f.fault_level === '严重' ? 'orange' : '')">{{ f.fault_level }}</span>
            <strong style="font-size: 13.5px">{{ f.pile_asset_code }}</strong>
          </span>
          <span class="tag" :class="f.status === '核查通过' ? 'green' : (f.status === '待核查' ? 'orange' : 'gray')" style="margin: 0">{{ f.status }}</span>
        </div>
        <div style="font-size: 12px; color: #64748b; margin-bottom: 6px">📍 {{ f.station_name }} · {{ f.fault_category }} · {{ f.fault_no }}</div>
        <div style="font-size: 13px; color: #1e293b; line-height: 1.6; margin-bottom: 8px">{{ f.description }}</div>

        <div class="img-grid" v-if="f.images?.length" style="margin-bottom: 10px">
          <div class="img-item" v-for="img in f.images.slice(0, 4)" :key="img" style="width: 96px; height: 64px; cursor: pointer" @click="previewUrl = img">
            <img :src="img" />
          </div>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
          <span style="font-size: 11.5px; color: #64748b">
            {{ f.status === '待核查' ? '已上报，等待平台管理员核查转消缺' : (f.status === '待上报' ? '草稿未提交' : `核查结果：${f.status}`) }}
          </span>
          <div style="display: flex; gap: 6px">
            <button v-if="f.status === '待上报'" class="btn sm" @click="editDraft(f)">编辑上报</button>
            <button class="btn ghost sm" @click="openDiagnose(f)">🤖 AI 排障SOP</button>
          </div>
        </div>
      </div>

      <button class="fab-btn" @click="openNewReport()">＋ 故障上报</button>
    </template>

    <!-- 全屏点击放大看图 -->
    <div class="sheet-mask" v-if="previewUrl" style="align-items: center; padding: 16px" @click="previewUrl = ''">
      <div style="position: relative; max-width: 420px; width: 100%" @click.stop>
        <img :src="previewUrl" style="width: 100%; max-height: 78vh; object-fit: contain; border-radius: 12px; background: #0f172a" />
        <button class="btn block ghost" style="margin-top: 10px" @click="previewUrl = ''">关闭大图预览</button>
      </div>
    </div>

    <!-- AI 根因诊断与 SOP 底部弹层 -->
    <div class="sheet-mask" v-if="diagOpen" @click="diagOpen = false">
      <div class="sheet-body" @click.stop>
        <div class="card-title">
          <span>🤖 AI 智能根因诊断与处置指引</span>
          <button class="btn sm ghost" @click="diagOpen = false">关闭</button>
        </div>
        <div v-if="diagLoading" style="text-align: center; padding: 30px; color: #64748b">正在结合知识库与历史故障智能诊断中...</div>
        <template v-else-if="diagData">
          <div style="background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 10px; padding: 10px 12px; font-size: 13px; line-height: 1.7; color: #1e3a8a; margin-bottom: 12px">
            {{ cleanText(diagData.diagnosis_text) }}
          </div>
          <div style="font-weight: 700; font-size: 13.5px; margin-bottom: 6px">最可能故障原因：</div>
          <ul style="margin: 0 0 12px; padding-left: 18px; font-size: 13px; line-height: 1.7; color: #334155">
            <li v-for="c in diagData.root_causes" :key="c">{{ c }}</li>
          </ul>
          <div style="font-weight: 700; font-size: 13.5px; margin-bottom: 6px">现场标准排查步骤（SOP）：</div>
          <ol style="margin: 0 0 12px; padding-left: 18px; font-size: 13px; line-height: 1.7; color: #334155">
            <li v-for="s in diagData.sop_steps" :key="s">{{ s }}</li>
          </ol>
          <div v-if="diagData.rag_references?.length" style="font-size: 12px; color: #64748b">
            参考手册：<span class="tag" v-for="r in diagData.rag_references" :key="r.id">《{{ r.title }}》</span>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import api, { cleanText } from '../api'

const props = defineProps({
  prefillPile: { type: Object, default: null },
})
const emit = defineEmits(['notify', 'clear-prefill'])

const mode = ref('list') // list | report
const tab = ref('all')
const keyword = ref('')
const faults = ref([])
const summary = ref({ reported_total: 0, verified_count: 0, pending_count: 0, draft_count: 0 })
const cascade = ref({ projects: [], stations: [], piles: [] })
const submitting = ref(false)

const faultCats = ['功率模块过温', '绝缘监测告警', 'BMS通信超时', '液冷压力偏低', '枪头锁止异常', '屏幕/读卡异常']
const form = reactive({
  id: undefined,
  project_id: '',
  station_id: '',
  pile_id: '',
  fault_level: '严重',
  fault_category: '功率模块过温',
  description: '',
  images: ['/uploads/demo/fault_sample.svg'],
})

const diagOpen = ref(false)
const diagLoading = ref(false)
const diagData = ref(null)
const previewUrl = ref('')

const filteredStations = computed(() =>
  cascade.value.stations.filter((s) => !form.project_id || s.project_id === form.project_id)
)
const filteredPiles = computed(() =>
  cascade.value.piles.filter((p) => !form.station_id || p.station_id === form.station_id)
)

async function loadCascade() {
  const { data } = await api.get('/faults/cascade')
  cascade.value = data
}

async function loadFaults() {
  const { data } = await api.get('/faults', { params: { tab: tab.value, keyword: keyword.value || undefined } })
  faults.value = data.items || []
  summary.value = data.summary || summary.value
}

function onProjectChange() {
  form.station_id = filteredStations.value[0]?.id || ''
  form.pile_id = filteredPiles.value[0]?.id || ''
}
function onStationChange() {
  form.pile_id = filteredPiles.value[0]?.id || ''
}

function openNewReport(pileObj) {
  form.id = undefined
  if (pileObj) {
    form.project_id = pileObj.project_id || cascade.value.projects[0]?.id || ''
    form.station_id = pileObj.station_id || filteredStations.value[0]?.id || ''
    form.pile_id = pileObj.id || filteredPiles.value[0]?.id || ''
    form.fault_level = pileObj.status === 'fault' ? '危急' : '严重'
    form.description = `${pileObj.pile_name}（${pileObj.pile_code}）现场巡检发现异常：`
  } else {
    form.project_id = cascade.value.projects[0]?.id || ''
    form.station_id = filteredStations.value[0]?.id || ''
    form.pile_id = filteredPiles.value[0]?.id || ''
    form.fault_level = '严重'
    form.description = ''
  }
  form.images = []
  mode.value = 'report'
}

function editDraft(f) {
  form.id = f.id
  form.project_id = f.project_id
  form.station_id = f.station_id
  form.pile_id = f.pile_id
  form.fault_level = f.fault_level
  form.fault_category = f.fault_category || '功率模块过温'
  form.description = f.description
  form.images = f.images?.length ? [...f.images] : ['/uploads/demo/fault_sample.svg']
  mode.value = 'report'
}

async function uploadPhoto(e) {
  const file = e.target.files?.[0]
  if (!file) return
  const fd = new FormData()
  fd.append('file', file)
  fd.append('biz_type', 'fault')
  const { data } = await api.post('/uploads', fd)
  form.images.push(data.file_url)
  emit('notify', '现场故障照片上传成功')
}

async function submitReport(saveAsDraft) {
  if (!form.station_id) return emit('notify', '请选择所属场站')
  if (!form.description.trim()) return emit('notify', '请填写故障现象描述')
  submitting.value = true
  try {
    await api.post('/faults/report', { ...form, save_as_draft: saveAsDraft })
    emit('notify', saveAsDraft ? '已暂存至草稿箱' : '故障已上报至平台管理员，等待核查转消缺')
    mode.value = 'list'
    emit('clear-prefill')
    await loadFaults()
  } finally {
    submitting.value = false
  }
}

async function openDiagnose(f) {
  diagOpen.value = true
  diagLoading.value = true
  diagData.value = null
  try {
    const { data } = await api.post('/ai/fault/diagnose', {
      fault_id: f.id,
      station_id: f.station_id,
      pile_asset_code: f.pile_asset_code,
      description: f.description,
      fault_level: f.fault_level,
    })
    diagData.value = data
  } finally {
    diagLoading.value = false
  }
}

watch(() => props.prefillPile, async (val) => {
  if (val) {
    if (!cascade.value.projects.length) await loadCascade()
    openNewReport(val)
  }
})

onMounted(async () => {
  await Promise.all([loadCascade(), loadFaults()])
  if (props.prefillPile) openNewReport(props.prefillPile)
})
</script>

<style scoped>
.lv-row { display: flex; gap: 10px; margin-top: 6px; }
.lv-btn {
  flex: 1;
  text-align: center;
  padding: 8px 0;
  border-radius: 10px;
  font-size: 13px;
  font-weight: 700;
  border: 1.5px solid #cbd5e1;
  color: #475569;
  cursor: pointer;
}
.lv-btn.on-一般 { background: #eff6ff; border-color: #2563eb; color: #2563eb; }
.lv-btn.on-严重 { background: #fff7ed; border-color: #f97316; color: #ea580c; }
.lv-btn.on-危急 { background: #fef2f2; border-color: #ef4444; color: #dc2626; }
</style>
