<template>
  <div class="phone-shell" :class="{ 'map-mode': token && tab === 'map' }">
    <div v-if="toast" class="toast-banner">{{ toast }}</div>

    <!-- 登录页 -->
    <div v-if="!token" style="padding: 24px 16px">
      <div style="text-align: center; margin-bottom: 18px">
        <div style="width: 56px; height: 56px; border-radius: 16px; background: linear-gradient(135deg, #2563eb, #1d4ed8); color: #fff; font-size: 28px; display: inline-flex; align-items: center; justify-content: center; box-shadow: 0 8px 20px rgba(37,99,235,0.28)">⚡</div>
        <h2 style="margin: 10px 0 4px; font-size: 20px">充电桩运维 · 员工端 H5</h2>
        <p style="color: #64748b; margin: 0; font-size: 12.5px">实景桩点地图 · 接单巡检 · 故障上报 · 知识库 · AI排障</p>
      </div>
      <div class="card">
        <label class="field-label">师傅账号 / 手机号</label>
        <input v-model="loginForm.username" class="input" placeholder="staff01 ~ staff12" @keyup.enter="doLogin" />
        <label class="field-label">登录密码（演示统一密码 Admin@123）</label>
        <input v-model="loginForm.password" type="password" class="input" placeholder="Admin@123" @keyup.enter="doLogin" />
        <button class="btn block" :disabled="loggingIn" @click="doLogin">{{ loggingIn ? '登录中...' : '登 录 员 工 工 作 台' }}</button>
        <button class="btn green block" style="margin-top: 10px" @click="doWechatLogin">微信授权手机号一键登录</button>

        <div style="margin-top: 14px; padding-top: 12px; border-top: 1px solid #f1f5f9">
          <div style="font-size: 12px; color: #64748b; margin-bottom: 8px">点击快速选择一线运维师傅体验（默认密码 Admin@123）：</div>
          <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px">
            <button
              v-for="s in quickStaff"
              :key="s.u"
              class="btn ghost"
              :style="{
                fontSize: '12px',
                padding: '7px 8px',
                textAlign: 'left',
                borderColor: loginForm.username === s.u ? '#2563eb' : '#e2e8f0',
                background: loginForm.username === s.u ? '#eff6ff' : '#ffffff',
              }"
              @click="loginForm.username = s.u"
            >
              <div style="font-weight: 700; color: #0f172a">{{ s.name }} ({{ s.u }})</div>
              <div style="font-size: 11px; color: #64748b; font-weight: 400">{{ s.tag }}</div>
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 5-Tab 原生风格主工作台 -->
    <template v-else>
      <div v-if="tab !== 'map' && tab !== 'mine'" class="header-bar">
        <div style="display: flex; justify-content: space-between; align-items: center">
          <div>
            <div style="font-size: 16px; font-weight: 700">{{ headerTitle }}</div>
            <div style="font-size: 11.5px; opacity: 0.9">{{ user?.real_name }} · {{ user?.station_name || '一线运维师傅' }}</div>
          </div>
          <button class="btn sm ghost" style="background: rgba(255,255,255,0.18); color: #fff; border: none" @click="tab = 'mine'">我的 / 换人</button>
        </div>
      </div>

      <!-- TAB 1: 真实互动桩点地图 -->
      <PileMapView
        v-if="tab === 'map'"
        :user="user"
        :focus-pile-id="mapFocusPileId"
        @notify="notify"
        @report-pile="jumpReportPile"
        @view-station-orders="jumpStationOrders"
      />

      <!-- TAB 2: 我的工单 + 工单详情 + 专业巡检录入 -->
      <WorkOrdersTab
        v-else-if="tab === 'orders'"
        :initial-keyword="orderKeyword"
        :open-order-id="openOrderId"
        @notify="notify"
        @locate-station-map="jumpLocateStation"
        @orders-updated="(s) => (orderSummary = s)"
      />

      <!-- TAB 3: 故障列表 + 独立故障上报页 + AI 诊断 -->
      <FaultsTab
        v-else-if="tab === 'faults'"
        :prefill-pile="reportPrefillPile"
        @notify="notify"
        @clear-prefill="reportPrefillPile = null"
      />

      <!-- TAB 4: 消息中心 -->
      <MessagesTab
        v-else-if="tab === 'messages'"
        @notify="notify"
        @unread-change="(n) => (unreadCount = n)"
        @open-order="jumpOpenOrder"
      />

      <!-- TAB 5: 我的（台账 / 知识库 / AI全能助手 / 技能考核 / 个人飞书 / 请假 / 切换师傅） -->
      <MineTab
        v-else-if="tab === 'mine'"
        :user="user"
        :order-summary="orderSummary"
        @notify="notify"
        @logout="logout"
        @switch-staff="switchToStaff"
        @locate-pile="jumpLocatePile"
        @report-pile="jumpReportPile"
        @goto-tab="(t) => (tab = t)"
      />

      <!-- 全局悬浮 AI Copilot 快捷入口 + 弹层 -->
      <button v-if="!copilotOpen" class="fab-ai" @click="copilotOpen = true" title="打开 AI 运维全能助手">🤖 AI</button>
      <div v-if="copilotOpen" class="copilot-modal">
        <CopilotChat
          :user="user"
          @close="copilotOpen = false"
          @notify="notify"
          @goto-tab="(t) => { copilotOpen = false; tab = t }"
          @open-feishu-binding="copilotOpen = false; tab = 'mine'"
        />
      </div>

      <!-- 底部 5 Tab 导航栏（参考商业小程序：地图 / 工单 / 故障 / 消息 / 我的） -->
      <div class="tabbar">
        <div class="tab-item" :class="{ active: tab === 'map' }" @click="tab = 'map'">
          <span class="tab-ico">🗺️</span><span>地图</span>
        </div>
        <div class="tab-item" :class="{ active: tab === 'orders' }" @click="openOrderId = ''; tab = 'orders'">
          <span class="tab-ico">📋</span><span>工单</span>
          <span v-if="orderSummary.pending" class="tab-badge">{{ orderSummary.pending }}</span>
        </div>
        <div class="tab-item" :class="{ active: tab === 'faults' }" @click="tab = 'faults'">
          <span class="tab-ico">🚨</span><span>故障</span>
        </div>
        <div class="tab-item" :class="{ active: tab === 'messages' }" @click="tab = 'messages'">
          <span class="tab-ico">🔔</span><span>消息</span>
          <span v-if="unreadCount" class="tab-badge">{{ unreadCount }}</span>
        </div>
        <div class="tab-item" :class="{ active: tab === 'mine' }" @click="tab = 'mine'">
          <span class="tab-ico">👤</span><span>我的</span>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import api from './api'
import PileMapView from './components/PileMapView.vue'
import WorkOrdersTab from './components/WorkOrdersTab.vue'
import FaultsTab from './components/FaultsTab.vue'
import MessagesTab from './components/MessagesTab.vue'
import MineTab from './components/MineTab.vue'
import CopilotChat from './components/CopilotChat.vue'

const token = ref(localStorage.getItem('staff_h5_token') || '')
const user = ref(JSON.parse(localStorage.getItem('staff_h5_user') || 'null'))
const tab = ref('map') // 登录后默认直达真实桩点地图（与商业小程序一致！）
const toast = ref('')
const loggingIn = ref(false)
const loginForm = reactive({ username: 'staff01', password: 'Admin@123' })

const orderSummary = ref({ total: 0, pending: 0, completed: 0 })
const unreadCount = ref(0)
const orderKeyword = ref('')
const openOrderId = ref('')
const mapFocusPileId = ref('')
const reportPrefillPile = ref(null)
const copilotOpen = ref(false)

const quickStaff = [
  { u: 'staff01', name: '李明', tag: '张江站 · 高压/液冷' },
  { u: 'staff02', name: '陈刚', tag: '虹桥站 · 储能/高压' },
  { u: 'staff03', name: '周磊', tag: '临港站 · 直流/消防' },
  { u: 'staff04', name: '王浩', tag: '嘉定站 · 高压/快充' },
  { u: 'staff05', name: '赵阳', tag: '徐汇站 · 监控/消防' },
  { u: 'staff06', name: '刘峰', tag: '松江高速 · 液冷急修' },
  { u: 'staff07', name: '孙涛', tag: '上海机动 · 全能专家' },
  { u: 'staff11', name: '张伟', tag: '深圳南山 · 液冷超充' },
]

const headerTitle = computed(() => ({
  map: '桩点地图',
  orders: '我的运维工单',
  faults: '故障上报与排障',
  messages: '消息中心',
  mine: '个人工作台',
}[tab.value]))

let toastTimer = null
function notify(msg) {
  toast.value = msg
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 3200)
}

async function refreshBadges() {
  try {
    const [woRes, msgRes] = await Promise.all([api.get('/work-orders'), api.get('/messages')])
    orderSummary.value = woRes.data.summary || orderSummary.value
    unreadCount.value = msgRes.data.unread_count || 0
  } catch { /* ignore */ }
}

async function doLogin() {
  loggingIn.value = true
  try {
    const { data } = await api.post('/auth/login', loginForm)
    token.value = data.access_token
    user.value = data.user
    localStorage.setItem('staff_h5_token', token.value)
    localStorage.setItem('staff_h5_user', JSON.stringify(user.value))
    tab.value = 'map'
    await refreshBadges()
    notify(`欢迎回来，${user.value.real_name}`)
  } catch (err) {
    notify(err?.response?.data?.detail || '登录失败，请检查账号和密码')
  } finally {
    loggingIn.value = false
  }
}

async function doWechatLogin() {
  const { data } = await api.post('/auth/wechat-login', { code: 'demo_staff', phone: '13900000101' })
  if (data.status === 'approved') {
    token.value = data.access_token
    user.value = data.user
    localStorage.setItem('staff_h5_token', token.value)
    localStorage.setItem('staff_h5_user', JSON.stringify(user.value))
    tab.value = 'map'
    await refreshBadges()
    notify(`微信授权登录成功：${user.value.real_name}`)
  } else {
    notify(data.message)
  }
}

async function switchToStaff(username) {
  loginForm.username = username
  loginForm.password = 'Admin@123'
  await doLogin()
}

function logout() {
  token.value = ''
  user.value = null
  localStorage.removeItem('staff_h5_token')
  localStorage.removeItem('staff_h5_user')
}

function jumpReportPile(pile) {
  reportPrefillPile.value = pile
  tab.value = 'faults'
}

function jumpStationOrders(stationName) {
  orderKeyword.value = stationName
  openOrderId.value = ''
  tab.value = 'orders'
}

function jumpOpenOrder(woId) {
  openOrderId.value = woId
  tab.value = 'orders'
}

function jumpLocatePile(pileId) {
  mapFocusPileId.value = pileId
  tab.value = 'map'
}

async function jumpLocateStation(stationId) {
  const { data } = await api.get('/assets/map-data', { params: { all_projects: true } })
  const hit = (data.items || []).find((p) => p.station_id === stationId)
  if (hit) mapFocusPileId.value = hit.id
  tab.value = 'map'
}

onMounted(() => {
  if (token.value) refreshBadges()
})
</script>
