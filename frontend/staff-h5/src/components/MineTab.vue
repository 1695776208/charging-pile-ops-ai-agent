<template>
  <div>
    <!-- Sub-page 1: 充电桩台账（支持按站筛选 + 点击直达地图定位） -->
    <template v-if="subPage === 'ledger'">
      <div class="sub-header">
        <button class="back-btn" @click="subPage = ''">‹ 返回我的</button>
        <strong style="font-size: 15px">充电桩设备台账（{{ piles.length }} 台）</strong>
      </div>
      <div class="card" style="padding: 10px; display: flex; gap: 8px">
        <input v-model="pileKey" class="input" style="margin: 0; flex: 1" placeholder="搜索资产码 / 充电桩 / 站点..." />
        <select v-model="pileStatus" class="select" style="margin: 0; width: 92px">
          <option value="">全部</option>
          <option value="online">正常</option>
          <option value="fault">故障</option>
        </select>
      </div>
      <div class="card" v-for="p in filteredPiles" :key="p.id" style="display: flex; gap: 12px; align-items: center">
        <img :src="(p.images && p.images[0]) || '/uploads/demo/pile_dc.svg'" style="width: 82px; height: 68px; object-fit: cover; border-radius: 8px; flex-shrink: 0" />
        <div style="flex: 1; min-width: 0">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 6px">
            <strong style="font-size: 13.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">{{ p.pile_name }}</strong>
            <span class="tag" :class="p.status === 'online' ? 'green' : 'red'" style="margin: 0">{{ p.status === 'online' ? '正常' : '故障' }}</span>
          </div>
          <div style="font-size: 11.5px; color: #64748b; margin-top: 2px">{{ p.pile_code }} · {{ p.station_name }}</div>
          <div style="font-size: 11.5px; color: #2563eb; margin-top: 3px">{{ p.pile_type }} · {{ p.power_kw }}kW · {{ p.gun_count }}枪</div>
          <div style="margin-top: 6px; display: flex; gap: 6px">
            <button class="btn sm ghost" @click="$emit('locate-pile', p.id)">🗺️ 地图定位</button>
            <button class="btn sm danger" @click="$emit('report-pile', p)">🚨 报修</button>
          </div>
        </div>
      </div>
    </template>

    <!-- Sub-page 2: 运维知识库与 SOP 手册（参考商业小程序 knowledge.vue） -->
    <template v-else-if="subPage === 'kb'">
      <div class="sub-header">
        <button class="back-btn" @click="subPage = ''">‹ 返回我的</button>
        <strong style="font-size: 15px">运维知识库与 SOP 手册</strong>
      </div>
      <div class="card" style="padding: 10px; display: flex; gap: 8px">
        <input v-model="kbQuery" class="input" style="margin: 0; flex: 1" placeholder="输入故障关键词，如：过温 / 绝缘 / E204..." @keyup.enter="searchKb" />
        <button class="btn sm" @click="searchKb">检索</button>
      </div>
      <div class="pill-row" style="padding-top: 0">
        <span v-for="c in ['', '故障案例库', '设备手册', 'SOP知识库', '运维制度']" :key="c" class="pill" :class="{ active: kbCat === c }" @click="kbCat = c; loadKb()">
          {{ c || '全部' }}
        </span>
      </div>
      <div class="card" v-for="d in kbDocs" :key="d.id" style="cursor: pointer" @click="toggleDoc(d.id)">
        <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px">
          <div>
            <span class="tag">{{ d.category }}</span>
            <strong style="font-size: 14px">{{ d.title }}</strong>
          </div>
          <span style="font-size: 12px; color: #2563eb; white-space: nowrap">{{ expandedDocId === d.id ? '收起 ▲' : '全文 ▼' }}</span>
        </div>
        <div style="font-size: 12.5px; color: #64748b; margin-top: 6px">{{ cleanText(d.summary) }}</div>
        <div v-if="expandedDocId === d.id && docFullMap[d.id]" class="kb-full">
          {{ cleanText(docFullMap[d.id]) }}
        </div>
      </div>
    </template>

    <!-- Sub-page 3: AI 现场排障问答助手 -->
    <template v-else-if="subPage === 'ai'">
      <div class="sub-header">
        <button class="back-btn" @click="subPage = ''">‹ 返回我的</button>
        <strong style="font-size: 15px">🤖 AI 现场排障问答助手</strong>
      </div>
      <div class="card">
        <div style="font-size: 12px; color: #64748b; margin-bottom: 8px">常见现场问题（点击立即提问）：</div>
        <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px">
          <span v-for="q in presetQuestions" :key="q" class="pill" @click="aiInput = q; askAi()">{{ q }}</span>
        </div>
        <div style="display: flex; gap: 8px">
          <input v-model="aiInput" class="input" style="margin: 0; flex: 1" placeholder="描述现场告警代码或故障现象..." @keyup.enter="askAi" />
          <button class="btn" :disabled="aiLoading" @click="askAi">{{ aiLoading ? '思考中' : '提问' }}</button>
        </div>
      </div>

      <div class="card" v-for="(item, idx) in chatLog" :key="idx">
        <div style="font-weight: 700; font-size: 13.5px; color: #1d4ed8; margin-bottom: 6px">🙋 {{ item.q }}</div>
        <div style="font-size: 13px; color: #1e293b; line-height: 1.75; white-space: pre-wrap; background: #f8fafc; padding: 10px; border-radius: 8px">{{ item.a }}</div>
        <div v-if="item.refs?.length" style="margin-top: 6px; font-size: 11.5px; color: #64748b">
          依据：<span class="tag" v-for="r in item.refs" :key="r.id">《{{ r.title }}》</span>
        </div>
      </div>
    </template>

    <!-- Sub-page 4: 我的请假申请与审批进度 -->
    <template v-else-if="subPage === 'leave'">
      <div class="sub-header">
        <button class="back-btn" @click="subPage = ''">‹ 返回我的</button>
        <strong style="font-size: 15px">📅 请假申请与审批记录</strong>
      </div>
      <div class="card">
        <div class="card-title"><span>提交新请假申请</span></div>
        <label class="field-label">请假类型</label>
        <select v-model="leaveForm.leave_type" class="select">
          <option value="事假">事假</option>
          <option value="病假">病假</option>
          <option value="调休">调休</option>
          <option value="年假">年假</option>
        </select>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px">
          <div>
            <label class="field-label">开始日期</label>
            <input v-model="leaveForm.start_date" type="date" class="input" />
          </div>
          <div>
            <label class="field-label">结束日期</label>
            <input v-model="leaveForm.end_date" type="date" class="input" />
          </div>
        </div>
        <label class="field-label">请假原因</label>
        <textarea v-model="leaveForm.reason" class="textarea" rows="3" placeholder="说明请假事由，审批通过后管理员可一键交接您手头的未完成工单..."></textarea>
        <button class="btn block" @click="submitLeave">提交给平台管理员审批</button>
      </div>

      <div class="card">
        <div class="card-title"><span>我的请假记录（{{ myLeaves.length }}）</span></div>
        <div v-if="!myLeaves.length" style="text-align: center; color: #94a3b8; padding: 16px; font-size: 13px">暂无请假记录</div>
        <div v-for="lv in myLeaves" :key="lv.id" style="padding: 10px 0; border-bottom: 1px solid #f1f5f9">
          <div style="display: flex; justify-content: space-between; align-items: center">
            <span><span class="tag">{{ lv.leave_type }}</span><strong>{{ lv.start_date }} 至 {{ lv.end_date }}</strong></span>
            <span class="tag" :class="lv.status === '已批准' ? 'green' : (lv.status === '已驳回' ? 'red' : 'orange')" style="margin: 0">{{ lv.status }}</span>
          </div>
          <div style="font-size: 12.5px; color: #475569; margin-top: 4px">{{ lv.reason }}</div>
        </div>
      </div>
    </template>

    <!-- 主「我的」页面（参考商业小程序 mine.vue 并升级为丰富个人中心） -->
    <template v-else>
      <div class="profile-hero">
        <div style="display: flex; align-items: center; gap: 14px">
          <div class="avatar-circle">{{ (user?.real_name || '师').slice(0, 1) }}</div>
          <div style="flex: 1">
            <div style="font-size: 18px; font-weight: 700; display: flex; align-items: center; gap: 8px">
              {{ user?.real_name }}
              <span class="duty-badge">{{ user?.shift_status === 'leave' ? '休假中' : '在岗接单' }}</span>
            </div>
            <div style="font-size: 12.5px; opacity: 0.9; margin-top: 3px">{{ user?.role_name }} · {{ user?.phone || user?.username }}</div>
            <div style="font-size: 12px; opacity: 0.85; margin-top: 2px">📍 驻点：{{ user?.station_name || '华东片区机动组' }}</div>
          </div>
        </div>
        <div v-if="user?.skills?.length" style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 12px">
          <span v-for="sk in user.skills" :key="sk" class="skill-chip">🏅 {{ sk }}</span>
        </div>
      </div>

      <div class="kpi-row" style="grid-template-columns: repeat(3, 1fr); margin-top: -16px; position: relative; z-index: 5">
        <div class="kpi-box"><div class="kpi-num" style="color: #d97706">{{ orderSummary.pending || 0 }}</div><div class="kpi-label">在手待办单</div></div>
        <div class="kpi-box"><div class="kpi-num" style="color: #16a34a">{{ orderSummary.completed || 0 }}</div><div class="kpi-label">累计已完工</div></div>
        <div class="kpi-box"><div class="kpi-num" style="color: #2563eb">{{ piles.length || 32 }}</div><div class="kpi-label">片区联网桩</div></div>
      </div>

      <div class="card" style="padding: 4px 14px">
        <div class="menu-row" @click="openSub('ledger')">
          <span>🔌 充电桩设备台账（查参数/定位）</span><span class="arrow">›</span>
        </div>
        <div class="menu-row" @click="openSub('kb')">
          <span>📚 运维知识库与 SOP 手册</span><span class="arrow">›</span>
        </div>
        <div class="menu-row" @click="openSub('ai')">
          <span>🤖 AI 现场排障问答助手</span><span class="arrow">›</span>
        </div>
        <div class="menu-row" @click="openSub('leave')">
          <span>📅 我的请假申请与审批进度</span><span class="arrow">›</span>
        </div>
        <div class="menu-row" @click="switchOpen = true" style="border-bottom: none">
          <span>🔄 快速切换其他一线师傅体验（12人）</span><span class="arrow">›</span>
        </div>
      </div>

      <div style="padding: 4px 12px 20px">
        <button class="btn danger block" @click="$emit('logout')">退出登录</button>
      </div>
    </template>

    <!-- 12 名师傅快速切换抽屉 -->
    <div class="sheet-mask" v-if="switchOpen" @click="switchOpen = false">
      <div class="sheet-body" @click.stop>
        <div class="card-title">
          <span>🔄 切换一线运维师傅账号</span>
          <button class="btn sm ghost" @click="switchOpen = false">关闭</button>
        </div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 8px">
          <div
            v-for="s in allStaff"
            :key="s.u"
            class="staff-tile"
            :class="{ current: user?.username === s.u }"
            @click="switchOpen = false; $emit('switch-staff', s.u)"
          >
            <div style="font-weight: 700; font-size: 13.5px">{{ s.name }} <span style="font-weight: 400; font-size: 11px; color: #64748b">({{ s.u }})</span></div>
            <div style="font-size: 11.5px; color: #475569; margin-top: 2px">{{ s.tag }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import api, { cleanText } from '../api'

defineProps({
  user: { type: Object, default: null },
  orderSummary: { type: Object, default: () => ({ total: 0, pending: 0, completed: 0 }) },
})
const emit = defineEmits(['notify', 'logout', 'switch-staff', 'locate-pile', 'report-pile'])

const subPage = ref('') // '' | ledger | kb | ai | leave
const switchOpen = ref(false)

const allStaff = [
  { u: 'staff01', name: '李明', tag: '张江站 · 高压/液冷' },
  { u: 'staff02', name: '陈刚', tag: '虹桥站 · 储能/高压' },
  { u: 'staff03', name: '周磊', tag: '临港站 · 直流/消防' },
  { u: 'staff04', name: '王浩', tag: '嘉定站 · 高压/快充' },
  { u: 'staff05', name: '赵阳', tag: '徐汇站 · 监控/消防' },
  { u: 'staff06', name: '刘峰', tag: '松江高速 · 液冷急修' },
  { u: 'staff07', name: '孙涛', tag: '张江机动 · 全能专家' },
  { u: 'staff08', name: '吴杰', tag: '虹桥机动 · BMS快修' },
  { u: 'staff09', name: '郑凯', tag: '嘉定巡检 · 监控维修' },
  { u: 'staff10', name: '钱伟', tag: '临港站 · 调休中' },
  { u: 'staff11', name: '张伟', tag: '深圳南山 · 液冷超充' },
  { u: 'staff12', name: '林鹏', tag: '虎门高速 · 直流消防' },
]

// Ledger
const piles = ref([])
const pileKey = ref('')
const pileStatus = ref('')
const filteredPiles = computed(() => {
  const kw = pileKey.value.trim().toLowerCase()
  return piles.value.filter((p) => {
    if (pileStatus.value && p.status !== pileStatus.value) return false
    if (kw && !`${p.pile_code} ${p.pile_name} ${p.station_name}`.toLowerCase().includes(kw)) return false
    return true
  })
})

// Knowledge Base
const kbDocs = ref([])
const kbCat = ref('')
const kbQuery = ref('')
const expandedDocId = ref('')
const docFullMap = reactive({})

// AI Assistant
const presetQuestions = [
  '直流快充桩模块82℃过温怎么排查？',
  '液冷桩报绝缘阻抗偏低怎么查？',
  'BMS握手超时E204处理步骤？',
  '高温/寒潮特巡重点查什么？',
]
const aiInput = ref('')
const aiLoading = ref(false)
const chatLog = ref([])

// Leaves
const today = new Date().toISOString().slice(0, 10)
const leaveForm = reactive({ leave_type: '事假', start_date: today, end_date: today, reason: '' })
const myLeaves = ref([])

async function loadPiles() {
  const { data } = await api.get('/assets/map-data', { params: { all_projects: true } })
  piles.value = data.items || []
}

async function loadKb() {
  const { data } = await api.get('/ai/knowledge', { params: { category: kbCat.value || undefined } })
  kbDocs.value = data.items || []
}

async function searchKb() {
  if (!kbQuery.value.trim()) return loadKb()
  const { data } = await api.get('/ai/knowledge/search', { params: { query: kbQuery.value, category: kbCat.value || undefined } })
  kbDocs.value = (data.hits || []).map((h) => ({ id: h.id, title: h.title, category: h.category, summary: h.snippet }))
}

async function toggleDoc(id) {
  if (expandedDocId.value === id) {
    expandedDocId.value = ''
    return
  }
  expandedDocId.value = id
  if (!docFullMap[id]) {
    const { data } = await api.get(`/ai/knowledge/${id}`)
    docFullMap[id] = data.content_text
  }
}

async function askAi() {
  if (!aiInput.value.trim()) return
  const q = aiInput.value.trim()
  aiInput.value = ''
  aiLoading.value = true
  try {
    const { data } = await api.post('/ai/assistant/ask', { question: q })
    chatLog.value.unshift({ q, a: cleanText(data.answer), refs: data.references || [] })
  } finally {
    aiLoading.value = false
  }
}

async function loadLeaves() {
  const { data } = await api.get('/leaves')
  myLeaves.value = data.items || []
}

async function submitLeave() {
  if (!leaveForm.reason.trim()) return emit('notify', '请填写请假原因')
  await api.post('/leaves', leaveForm)
  emit('notify', '请假申请已提交给平台调度管理员审批')
  leaveForm.reason = ''
  loadLeaves()
}

function openSub(name) {
  subPage.value = name
  if (name === 'ledger') loadPiles()
  if (name === 'kb') loadKb()
  if (name === 'leave') loadLeaves()
}

onMounted(loadPiles)
</script>

<style scoped>
.profile-hero {
  background: linear-gradient(135deg, #102a5c 0%, #2563eb 100%);
  color: #fff;
  padding: 20px 16px 32px;
}
.avatar-circle {
  width: 56px;
  height: 56px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.22);
  border: 2px solid rgba(255, 255, 255, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 700;
}
.duty-badge {
  font-size: 11px;
  background: #16a34a;
  color: #fff;
  padding: 2px 8px;
  border-radius: 99px;
}
.skill-chip {
  font-size: 11px;
  background: rgba(255, 255, 255, 0.18);
  padding: 3px 9px;
  border-radius: 99px;
}
.menu-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 15px 4px;
  border-bottom: 1px solid #f1f5f9;
  font-size: 14px;
  font-weight: 500;
  color: #1e293b;
  cursor: pointer;
}
.arrow { color: #94a3b8; font-size: 18px; }
.kb-full {
  margin-top: 10px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  font-size: 13px;
  color: #1e293b;
  line-height: 1.75;
  white-space: pre-wrap;
}
.staff-tile {
  padding: 10px;
  border-radius: 10px;
  border: 1.5px solid #e2e8f0;
  background: #f8fafc;
  cursor: pointer;
}
.staff-tile.current { border-color: #2563eb; background: #eff6ff; }
</style>
