<template>
  <div class="copilot-wrap">
    <div class="copilot-topbar">
      <button class="back-btn" @click="$emit('close')">‹ 返回</button>
      <div style="flex: 1; min-width: 0">
        <div style="font-size: 14.5px; font-weight: 700; color: #0f172a">AI 运维全能助手 Copilot</div>
        <div style="font-size: 11px; color: #64748b">多轮记忆 · 排障/路线/业绩/刷题 · 飞书汇报</div>
      </div>
      <div class="topbar-actions">
        <button class="tb-icon-btn" :class="{ active: historyOpen }" title="历史对话" aria-label="历史对话" @click="toggleHistory">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
            <path d="M3 3v5h5" />
            <path d="M12 7v5l3 2" />
          </svg>
        </button>
        <button class="tb-icon-btn primary" title="开启新对话" aria-label="开启新对话" @click="startNewSession">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 5v14" />
            <path d="M5 12h14" />
          </svg>
        </button>
      </div>
    </div>

    <!-- 移动端侧滑历史会话抽屉（浮层遮罩，不挤压聊天区域） -->
    <transition name="h5-hist">
      <div v-if="historyOpen" class="h5-hist-scrim" @click="historyOpen = false">
        <aside class="h5-hist-sheet" @click.stop>
          <div class="h5-hist-head">
            <span class="h5-hist-title">历史对话</span>
            <button class="tb-icon-btn" aria-label="关闭" @click="historyOpen = false">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
                <path d="M18 6 6 18" />
                <path d="m6 6 12 12" />
              </svg>
            </button>
          </div>
          <div class="h5-hist-new">
            <button class="btn sm block" @click="startNewSession">＋ 开启新对话</button>
          </div>
          <div v-if="!sessions.length" class="h5-hist-empty">暂无历史对话记录</div>
          <div v-else class="h5-hist-list">
            <div
              v-for="s in sessions"
              :key="s.id"
              class="h5-hist-item"
              :class="{ active: s.id === sessionId }"
              @click="switchSession(s.id)"
            >
              <svg class="h5-hist-ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
              <div style="flex: 1; min-width: 0">
                <div class="h5-hist-item-title">{{ s.title || '运维咨询会话' }}</div>
                <div class="h5-hist-item-time">
                  {{ formatTime(s.updated_at) }}
                  <span v-if="s.compressed_msg_count > 0" class="h5-comp-tag">已压缩 {{ s.compressed_msg_count }} 条</span>
                </div>
              </div>
              <button class="h5-hist-del" title="删除会话" aria-label="删除会话" @click.stop="removeSession(s.id)">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M3 6h18" />
                  <path d="M8 6V4h8v2" />
                  <path d="M19 6l-1 14H6L5 6" />
                </svg>
              </button>
            </div>
          </div>
          <div class="h5-hist-foot">共 {{ sessions.length }} 条会话 · 仅本人可见</div>
        </aside>
      </div>
    </transition>

    <div v-if="memoryState" class="h5-mem-bar" :class="{ compressed: memoryState.compression_active }">
      <div class="h5-mem-row">
        <span class="h5-mem-pill">🧠 窗口 {{ memoryState.active_window_messages }}/{{ memoryState.window_size }}</span>
        <span v-if="memoryState.compression_active" class="h5-mem-pill comp">🗜️ 已压缩 {{ memoryState.compressed_messages }} 条</span>
        <span v-else style="color: #64748b; font-size: 11px">持久化多轮记忆</span>
        <button
          v-if="memoryState.compression_active && memoryState.memory_summary"
          class="h5-mem-btn"
          @click="showSummary = !showSummary"
        >
          {{ showSummary ? '收起' : '看摘要' }}
        </button>
      </div>
      <div v-if="showSummary && memoryState.memory_summary" class="h5-mem-summary">
        {{ memoryState.memory_summary }}
      </div>
    </div>

    <div ref="scrollEl" class="copilot-body">
      <div v-if="!messages.length" class="welcome-card">
        <div style="font-weight: 700; font-size: 14px; color: #0f172a; margin-bottom: 6px">
          你好，{{ user?.real_name || '运维师傅' }}！我是你的专属 AI 助理
        </div>
        <div style="font-size: 12px; color: #64748b; line-height: 1.6; margin-bottom: 10px">
          支持多轮连续对话，我已接通你的真实工单业绩、高德实时天气与多站路线规划、知识库模拟刷题和个人飞书汇报推送：
        </div>
        <div class="chip-grid">
          <button v-for="q in starterPrompts" :key="q" class="prompt-chip" @click="sendText(q)">{{ q }}</button>
        </div>
      </div>

      <div v-for="(m, idx) in messages" :key="m.id || idx" class="msg-row" :class="m.role">
        <div v-if="m.role === 'user'" class="bubble user-bubble">{{ m.content }}</div>

        <div v-else class="ai-col">
          <div v-if="m.tool_traces?.length" class="trace-bar" @click="m._showTraces = !m._showTraces">
            <span>⚡ 已调用 {{ m.tool_traces.length }} 个工具：{{ m.tool_traces.map((t) => t.label).join(' · ') }}</span>
            <span style="color: #2563eb">{{ m._showTraces ? '收起' : '详情' }}</span>
          </div>
          <div v-if="m._showTraces && m.tool_traces?.length" class="trace-detail">
            <div v-for="(t, ti) in m.tool_traces" :key="ti" class="trace-line">
              <span>• {{ t.label }}（<code>{{ t.tool }}</code>）</span>
              <span class="trace-src">{{ t.data_source }} · {{ t.latency_ms }}ms</span>
            </div>
          </div>

          <div class="bubble ai-bubble">{{ m.content }}</div>

          <div v-for="(card, ci) in m.action_cards || []" :key="ci" class="action-card">
            <template v-if="card.type === 'push_feishu_report'">
              <div class="ac-head">
                <strong class="ac-title">📤 {{ card.title }}</strong>
                <span class="ac-badge blue">{{ card.badge }}</span>
              </div>
              <div class="ac-sub">{{ card.subtitle }}</div>
              <div style="display: flex; gap: 8px; margin-top: 8px">
                <button
                  class="btn sm"
                  style="flex: 1"
                  :disabled="card._pushing || card._pushed"
                  @click="pushFeishuReport(card)"
                >
                  {{ card._pushed ? '✅ 已推送到飞书' : (card._pushing ? '推送中...' : '一键发送到我的飞书') }}
                </button>
                <button class="btn sm ghost" @click="$emit('open-feishu-binding')">飞书设置</button>
              </div>
            </template>

            <template v-else-if="card.type === 'multi_stop_route'">
              <div class="ac-head">
                <strong class="ac-title">🗺️ {{ card.title }}</strong>
                <span class="ac-badge green">{{ card.badge }}</span>
              </div>
              <div class="ac-sub">起点：{{ card.origin }}</div>
              <div v-for="leg in card.legs" :key="leg.seq" class="leg-row">
                <div style="flex: 1; min-width: 0">
                  <div style="font-weight: 700; font-size: 12.5px; color: #0f172a">
                    {{ leg.seq }}. {{ leg.station_name }}
                  </div>
                  <div style="font-size: 11px; color: #64748b; margin-top: 2px">{{ leg.reason }}</div>
                  <div style="font-size: 11px; color: #0369a1; margin-top: 2px">
                    🚗 {{ leg.route_summary || `${leg.road_km} km / ${leg.drive_minutes} 分钟` }}
                  </div>
                </div>
                <button class="btn sm" @click="openUrl(leg.amap_nav_url)">导航</button>
              </div>
            </template>

            <template v-else-if="card.type === 'nav_route'">
              <div class="ac-head">
                <strong class="ac-title">🧭 {{ card.title }}</strong>
                <span class="ac-badge green">{{ card.badge }}</span>
              </div>
              <div class="ac-sub">{{ card.subtitle }}</div>
              <button class="btn sm block" style="margin-top: 8px" @click="openUrl(card.url)">打开高德导航</button>
            </template>

            <template v-else-if="card.type === 'confirm_leave'">
              <div class="ac-head">
                <strong class="ac-title">📅 {{ card.title }}</strong>
                <span class="ac-badge orange">{{ card.badge }}</span>
              </div>
              <div class="ac-sub">{{ card.subtitle }}</div>
              <button
                class="btn sm block"
                style="margin-top: 8px"
                :disabled="card._submitted"
                @click="confirmLeaveCard(card)"
              >
                {{ card._submitted ? '✅ 已提交审批' : '确认提交请假申请' }}
              </button>
            </template>

            <template v-else-if="card.type === 'practice_quiz'">
              <div class="ac-head">
                <strong class="ac-title">📝 {{ card.title }}</strong>
                <span class="ac-badge purple">{{ card.badge }}</span>
              </div>
              <div class="ac-sub" style="margin-bottom: 8px">{{ card.subtitle }}</div>

              <div v-for="(q, qi) in card.questions" :key="q.id" class="quiz-q">
                <div class="quiz-stem">{{ qi + 1 }}. [{{ q.topic }}] {{ q.question }}</div>
                <div class="quiz-opts">
                  <button
                    v-for="opt in q.options"
                    :key="opt"
                    class="quiz-opt"
                    :class="quizOptClass(card, q, opt)"
                    :disabled="card._graded"
                    @click="selectQuizOpt(card, q.id, opt)"
                  >
                    {{ opt }}
                  </button>
                </div>
                <div v-if="card._graded" class="quiz-exp" :class="isQuizRight(card, q) ? 'ok' : 'err'">
                  {{ isQuizRight(card, q) ? '✅ 回答正确！' : `❌ 正确答案：${q.answer}。` }}{{ q.explanation }}
                  <span style="color: #64748b">（出处：《{{ q.source_doc }}》）</span>
                </div>
              </div>

              <div v-if="card._graded" class="quiz-score-bar">
                模拟自测得分：<strong>{{ card._score }} 分</strong>（答对 {{ card._correct }} / {{ card.questions.length }} 题）
              </div>
              <button v-else class="btn sm block" style="margin-top: 8px" @click="gradePracticeQuiz(card)">
                提交模拟自测 · 立刻查看解析
              </button>
            </template>

            <template v-else-if="card.type === 'kb_citations'">
              <div class="ac-head">
                <strong class="ac-title">📚 {{ card.title }}</strong>
                <span class="ac-badge" :class="card.routing_path === 'fast_exact_code' ? 'green' : 'blue'">{{ card.badge }}</span>
              </div>
              <div v-for="(c, idx2) in card.citations || []" :key="idx2" style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 6px 8px; margin-top: 6px">
                <div style="font-size: 12px; font-weight: 600; color: #0f172a">《{{ c.title }}》 {{ c.version }}</div>
                <div style="font-size: 11px; color: #475569; margin-top: 2px">{{ c.section_path }}</div>
              </div>
            </template>

            <template v-else-if="card.type === 'kb_refusal'">
              <div class="ac-head">
                <strong class="ac-title">🛡️ {{ card.title }}</strong>
                <span class="ac-badge orange">{{ card.badge }}</span>
              </div>
              <div class="ac-sub" style="color: #92400e">{{ card.subtitle }}</div>
            </template>

            <template v-else-if="card.type === 'goto_tab'">
              <div class="ac-head">
                <strong class="ac-title">📋 {{ card.title }}</strong>
                <span class="ac-badge blue">{{ card.badge }}</span>
              </div>
              <div class="ac-sub">{{ card.subtitle }}</div>
              <button class="btn sm ghost block" style="margin-top: 8px" @click="$emit('goto-tab', card.tab)">立即前往处理 ›</button>
            </template>
          </div>

          <div v-if="idx === messages.length - 1 && m.follow_ups?.length && !sending" class="followup-row">
            <button v-for="fu in m.follow_ups" :key="fu" class="fu-chip" @click="sendText(fu)">{{ fu }}</button>
          </div>
        </div>
      </div>

      <div v-if="sending" class="msg-row assistant">
        <div class="bubble ai-bubble" style="color: #64748b">🤖 正在思考并调用工具查询真实数据...</div>
      </div>
    </div>

    <div class="copilot-input-bar">
      <input
        v-model="draft"
        class="copilot-input"
        placeholder="问业绩、规划多单路线、写飞书汇报、模拟刷题..."
        @keyup.enter="sendText()"
      />
      <button class="btn" :disabled="sending || !draft.trim()" @click="sendText()">发送</button>
    </div>
  </div>
</template>

<script setup>
import { nextTick, onMounted, ref } from 'vue'
import api from '../api'

defineProps({
  user: { type: Object, default: null },
})
const emit = defineEmits(['close', 'notify', 'goto-tab', 'open-feishu-binding'])

const scrollEl = ref(null)
const sessionId = ref('')
const sessions = ref([])
const historyOpen = ref(false)
const messages = ref([])
const memoryState = ref(null)
const showSummary = ref(false)
const draft = ref('')
const sending = ref(false)

const starterPrompts = [
  '🔧 直流桩报 DC-E104 绝缘报警的标准排查与处置步骤',
  '🛡️ 储能电池舱热失控冒烟分级预警与消防处置红线',
  '📊 我这个月业绩和排名怎么样？',
  '🗺️ 帮我规划手头工单的高德最优路线',
  '📤 帮我写一份今天工作日报推到飞书',
  '📝 出3道液冷超充知识库模拟考核题测测我',
]

function formatTime(iso) {
  if (!iso) return ''
  return String(iso).replace('T', ' ').slice(5, 16)
}

async function fetchSessions() {
  try {
    const { data } = await api.get('/ai/copilot/sessions', { params: { channel: 'h5' } })
    sessions.value = data.items || []
  } catch {
    sessions.value = []
  }
}

async function toggleHistory() {
  historyOpen.value = !historyOpen.value
  if (historyOpen.value) await fetchSessions()
}

async function switchSession(id) {
  try {
    const res = await api.get(`/ai/copilot/sessions/${id}`)
    sessionId.value = id
    messages.value = (res.data.messages || []).map((m) => ({ ...m, _showTraces: false }))
    memoryState.value = res.data.memory_state || null
    showSummary.value = false
    historyOpen.value = false
    scrollToBottom()
  } catch {
    emit('notify', '加载历史对话失败')
  }
}

async function removeSession(id) {
  try {
    await api.delete(`/ai/copilot/sessions/${id}`)
    sessions.value = sessions.value.filter((s) => s.id !== id)
    if (sessionId.value === id) {
      sessionId.value = ''
      messages.value = []
      memoryState.value = null
      showSummary.value = false
    }
    emit('notify', '已删除该历史会话')
  } catch {
    emit('notify', '删除失败')
  }
}

function scrollToBottom() {
  nextTick(() => {
    if (scrollEl.value) {
      scrollEl.value.scrollTop = scrollEl.value.scrollHeight
    }
  })
}

async function restoreLatestSession() {
  try {
    await fetchSessions()
    const latest = sessions.value[0]
    if (latest) {
      await switchSession(latest.id)
    }
  } catch {
    // fresh session
  }
}

function startNewSession() {
  sessionId.value = ''
  messages.value = []
  memoryState.value = null
  showSummary.value = false
  historyOpen.value = false
  emit('notify', '已开启全新多轮对话')
}

async function sendText(customText) {
  const text = (customText ?? draft.value).trim()
  if (!text || sending.value) return
  if (!customText) draft.value = ''

  messages.value.push({ role: 'user', content: text })
  scrollToBottom()
  sending.value = true
  try {
    const { data } = await api.post('/ai/copilot/chat', {
      message: text,
      session_id: sessionId.value || null,
      channel: 'h5',
    })
    sessionId.value = data.session_id
    if (data.memory_state) {
      memoryState.value = data.memory_state
    }
    messages.value.push({
      id: data.message_id,
      role: 'assistant',
      content: data.answer,
      tool_traces: data.tool_traces || [],
      action_cards: data.action_cards || [],
      follow_ups: data.follow_ups || [],
      _showTraces: false,
    })
    fetchSessions()
    scrollToBottom()
  } catch (err) {
    const isAuth = err?.response?.status === 401
    messages.value.push({
      role: 'assistant',
      content: isAuth ? '登录凭证已过期，正在自动返回登录页，请重新点击登录。' : '网络开小差了，请稍后重试。',
    })
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

async function pushFeishuReport(card) {
  card._pushing = true
  try {
    const { data } = await api.post('/ai/copilot/feishu-push', {
      title: card.report_title || card.title,
      content: card.report_content || '',
      header_color: 'blue',
    })
    if (data.status === 'sent') {
      card._pushed = true
      emit('notify', `已实时推送工作汇报到「${data.binding?.alias || '个人飞书'}」！`)
    } else if (data.status === 'not_configured') {
      emit('notify', '尚未绑定飞书，请点击右侧「飞书设置」完成绑定')
    } else {
      emit('notify', `推送反馈：${data.error || data.status}`)
    }
  } finally {
    card._pushing = false
  }
}

async function confirmLeaveCard(card) {
  try {
    await api.post('/leaves', card.payload)
    card._submitted = true
    emit('notify', '请假申请已正式提交给平台管理员审批')
  } catch {
    emit('notify', '提交请假失败，请稍后重试')
  }
}

function selectQuizOpt(card, qid, opt) {
  if (!card._picked) card._picked = {}
  card._picked[qid] = opt.slice(0, 1).toUpperCase()
}

function isQuizRight(card, q) {
  const ans = (card._picked || {})[q.id] || ''
  return ans === String(q.answer || '').slice(0, 1).toUpperCase()
}

function quizOptClass(card, q, opt) {
  const letter = opt.slice(0, 1).toUpperCase()
  const picked = (card._picked || {})[q.id]
  const std = String(q.answer || '').slice(0, 1).toUpperCase()
  if (!card._graded) return { selected: picked === letter }
  if (letter === std) return { correct: true }
  if (picked === letter && letter !== std) return { wrong: true }
  return {}
}

function gradePracticeQuiz(card) {
  let right = 0
  for (const q of card.questions || []) {
    if (isQuizRight(card, q)) right += 1
  }
  card._correct = right
  card._score = Math.round((right / Math.max(1, card.questions.length)) * 100)
  card._graded = true
  emit('notify', `模拟自测得分 ${card._score} 分（答对 ${right}/${card.questions.length} 题）`)
}

function openUrl(url) {
  if (url) window.open(url, '_blank')
}

onMounted(restoreLatestSession)
</script>

<style scoped>
.copilot-wrap {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: calc(100vh - 64px);
  background: #f1f5f9;
  overflow: hidden;
}
.copilot-topbar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: #ffffff;
  border-bottom: 1px solid #e2e8f0;
}
.topbar-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}
.tb-icon-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #475569;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.tb-icon-btn:hover,
.tb-icon-btn.active {
  background: #eff6ff;
  border-color: #93c5fd;
  color: #1d4ed8;
}
.tb-icon-btn.primary {
  background: #2563eb;
  border-color: #2563eb;
  color: #ffffff;
}
.h5-hist-scrim {
  position: absolute;
  inset: 0;
  z-index: 40;
  background: rgba(15, 23, 42, 0.32);
  display: flex;
  justify-content: flex-start;
}
.h5-hist-sheet {
  width: 78%;
  max-width: 310px;
  height: 100%;
  background: #ffffff;
  box-shadow: 8px 0 28px rgba(15, 23, 42, 0.18);
  display: flex;
  flex-direction: column;
}
.h5-hist-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 10px;
  border-bottom: 1px solid #f1f5f9;
}
.h5-hist-title {
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}
.h5-hist-new {
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
}
.h5-hist-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12.5px;
  color: #94a3b8;
}
.h5-hist-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.h5-hist-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid transparent;
  cursor: pointer;
}
.h5-hist-item.active {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.h5-hist-ico {
  color: #64748b;
  flex-shrink: 0;
}
.h5-hist-item.active .h5-hist-ico {
  color: #2563eb;
}
.h5-hist-item-title {
  font-size: 13px;
  font-weight: 500;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.h5-hist-item.active .h5-hist-item-title {
  font-weight: 600;
  color: #1d4ed8;
}
.h5-hist-item-time {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.h5-hist-del {
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: #94a3b8;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}
.h5-hist-del:hover {
  background: #fee2e2;
  color: #dc2626;
}
.h5-hist-foot {
  padding: 10px 14px;
  font-size: 11px;
  color: #94a3b8;
  border-top: 1px solid #f1f5f9;
  font-variant-numeric: tabular-nums;
}
.h5-hist-enter-active,
.h5-hist-leave-active {
  transition: opacity 0.18s ease;
}
.h5-hist-enter-active .h5-hist-sheet,
.h5-hist-leave-active .h5-hist-sheet {
  transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1);
}
.h5-hist-enter-from,
.h5-hist-leave-to {
  opacity: 0;
}
.h5-hist-enter-from .h5-hist-sheet,
.h5-hist-leave-to .h5-hist-sheet {
  transform: translateX(-100%);
}
.copilot-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
}
.welcome-card {
  background: #ffffff;
  border-radius: 14px;
  padding: 14px;
  border: 1px solid #e2e8f0;
  margin-bottom: 12px;
}
.chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.prompt-chip {
  border: 1px solid #dbeafe;
  background: #eff6ff;
  color: #1d4ed8;
  border-radius: 99px;
  padding: 6px 11px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  text-align: left;
}
.msg-row {
  display: flex;
  margin-bottom: 12px;
}
.msg-row.user { justify-content: flex-end; }
.msg-row.assistant { justify-content: flex-start; }
.ai-col { width: 94%; }
.bubble {
  padding: 10px 13px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}
.user-bubble {
  max-width: 82%;
  background: linear-gradient(135deg, #2563eb, #1d4ed8);
  color: #ffffff;
  border-bottom-right-radius: 4px;
}
.ai-bubble {
  background: #ffffff;
  color: #0f172a;
  border: 1px solid #e2e8f0;
  border-bottom-left-radius: 4px;
}
.trace-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: #475569;
  background: #e2e8f0;
  padding: 4px 10px;
  border-radius: 8px;
  margin-bottom: 6px;
  cursor: pointer;
}
.trace-detail {
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 8px;
  padding: 7px 10px;
  font-size: 11px;
  margin-bottom: 6px;
}
.trace-line {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  padding: 2px 0;
}
.trace-src { color: #38bdf8; flex-shrink: 0; }
.action-card {
  margin-top: 8px;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-left: 4px solid #2563eb;
  border-radius: 12px;
  padding: 10px 12px;
  box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06);
}
.ac-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}
.ac-title { font-size: 13px; color: #0f172a; }
.ac-sub { font-size: 11.5px; color: #64748b; margin-top: 3px; }
.ac-badge {
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 99px;
  color: #fff;
  flex-shrink: 0;
}
.ac-badge.blue { background: #2563eb; }
.ac-badge.green { background: #16a34a; }
.ac-badge.orange { background: #d97706; }
.ac-badge.purple { background: #7c3aed; }
.leg-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px dashed #e2e8f0;
}
.leg-row:last-child { border-bottom: none; }
.quiz-q {
  padding: 8px 0;
  border-top: 1px solid #f1f5f9;
}
.quiz-stem {
  font-size: 12.5px;
  font-weight: 600;
  color: #0f172a;
  margin-bottom: 6px;
}
.quiz-opts {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.quiz-opt {
  text-align: left;
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  font-size: 12px;
  color: #1e293b;
  cursor: pointer;
}
.quiz-opt.selected { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.quiz-opt.correct { border-color: #16a34a; background: #dcfce7; color: #166534; font-weight: 600; }
.quiz-opt.wrong { border-color: #dc2626; background: #fee2e2; color: #991b1b; }
.quiz-exp {
  margin-top: 6px;
  font-size: 11.5px;
  padding: 6px 8px;
  border-radius: 6px;
  line-height: 1.5;
}
.quiz-exp.ok { background: #f0fdf4; color: #166534; }
.quiz-exp.err { background: #fef2f2; color: #991b1b; }
.quiz-score-bar {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #eff6ff;
  color: #1e40af;
  font-size: 12.5px;
  text-align: center;
}
.followup-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.fu-chip {
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  border-radius: 99px;
  padding: 4px 10px;
  font-size: 11.5px;
  cursor: pointer;
}
.copilot-input-bar {
  display: flex;
  gap: 8px;
  padding: 10px 12px;
  background: #ffffff;
  border-top: 1px solid #e2e8f0;
}
.copilot-input {
  flex: 1;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 13px;
  outline: none;
}
.copilot-input:focus { border-color: #2563eb; }
.h5-mem-bar {
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  padding: 6px 12px;
  font-size: 11px;
}
.h5-mem-bar.compressed {
  background: linear-gradient(90deg, #eff6ff 0%, #f5f3ff 100%);
  border-bottom-color: #c7d2fe;
}
.h5-mem-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.h5-mem-pill {
  padding: 2px 7px;
  border-radius: 99px;
  background: #e2e8f0;
  color: #1e293b;
  font-weight: 600;
}
.h5-mem-pill.comp {
  background: #ede9fe;
  color: #6d28d9;
}
.h5-mem-btn {
  margin-left: auto;
  border: 1px solid #93c5fd;
  background: #ffffff;
  color: #2563eb;
  border-radius: 99px;
  padding: 1px 8px;
  font-size: 11px;
  font-weight: 600;
}
.h5-mem-summary {
  margin-top: 6px;
  padding: 6px 8px;
  border-radius: 6px;
  background: #ffffff;
  border: 1px solid #c7d2fe;
  color: #334155;
  line-height: 1.5;
  white-space: pre-wrap;
}
.h5-comp-tag {
  margin-left: 5px;
  padding: 0 4px;
  border-radius: 4px;
  background: #ede9fe;
  color: #6d28d9;
  font-size: 10px;
}
</style>
