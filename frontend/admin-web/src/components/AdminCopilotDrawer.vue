<template>
  <!-- 右下角全局悬浮按钮 -->
  <button v-if="!open" class="admin-copilot-fab" @click="open = true">
    🤖 AI 运维助手
  </button>

  <a-drawer
    v-model:open="open"
    title="AI 运维调度 Copilot"
    placement="right"
    :width="480"
    :body-style="{ padding: 0, display: 'flex', flexDirection: 'column', height: '100%', position: 'relative', overflow: 'hidden' }"
  >
    <template #extra>
      <a-space size="small">
        <a-tooltip title="历史对话">
          <a-button size="small" :type="historyOpen ? 'primary' : 'default'" :ghost="historyOpen" @click="toggleHistory">
            <template #icon><HistoryOutlined /></template>
            <span v-if="sessions.length" class="hist-count">{{ sessions.length }}</span>
          </a-button>
        </a-tooltip>
        <a-tooltip title="开启新对话">
          <a-button size="small" type="primary" ghost @click="startNewSession">
            <template #icon><PlusOutlined /></template>
            新对话
          </a-button>
        </a-tooltip>
      </a-space>
    </template>

    <!-- 左侧滑出式历史会话侧边栏（浮层遮罩，不挤压聊天区域） -->
    <transition name="hist-slide">
      <div v-if="historyOpen" class="hist-backdrop" @click="historyOpen = false">
        <aside class="hist-sidebar" @click.stop>
          <div class="hist-side-head">
            <span class="hist-side-title">历史对话</span>
            <button type="button" class="hist-icon-btn" aria-label="关闭历史对话" @click="historyOpen = false">
              <CloseOutlined />
            </button>
          </div>
          <div class="hist-new-wrap">
            <a-button type="primary" block size="small" @click="startNewSession">
              <template #icon><PlusOutlined /></template>
              开启新对话
            </a-button>
          </div>
          <div v-if="!sessions.length" class="hist-empty">暂无历史对话记录</div>
          <div v-else class="hist-list">
            <div
              v-for="s in sessions"
              :key="s.id"
              class="hist-item"
              :class="{ active: s.id === sessionId }"
              @click="switchSession(s.id)"
            >
              <MessageOutlined class="hist-item-ico" />
              <div class="hist-item-body">
                <div class="hist-item-title">{{ s.title || '运维调度会话' }}</div>
                <div class="hist-item-time">
                  {{ formatTime(s.updated_at) }}
                  <span v-if="s.compressed_msg_count > 0" class="hist-comp-tag">已压缩 {{ s.compressed_msg_count }} 条</span>
                </div>
              </div>
              <button
                type="button"
                class="hist-del-btn"
                title="删除此会话"
                aria-label="删除会话"
                @click.stop="removeSession(s.id)"
              >
                <DeleteOutlined />
              </button>
            </div>
          </div>
          <div class="hist-side-foot">共 {{ sessions.length }} 条会话 · 仅本人可见</div>
        </aside>
      </div>
    </transition>

    <!-- 实时多轮记忆状态条：滑动窗口 + 滚动摘要上下文压缩 -->
    <div v-if="memoryState" class="mem-bar" :class="{ compressed: memoryState.compression_active }">
      <div class="mem-bar-main">
        <span class="mem-pill">
          🧠 滑动窗口 {{ memoryState.active_window_messages }}/{{ memoryState.window_size }}
        </span>
        <span v-if="memoryState.compression_active" class="mem-pill comp">
          🗜️ 已压缩 {{ memoryState.compressed_messages }} 条早期上下文
        </span>
        <span v-else class="mem-sub">持久化会话 · 超 3 轮自动滚动摘要压缩</span>
        <button
          v-if="memoryState.compression_active && memoryState.memory_summary"
          type="button"
          class="mem-toggle-btn"
          @click="showSummary = !showSummary"
        >
          {{ showSummary ? '收起摘要' : '查看压缩摘要' }}
        </button>
      </div>
      <div v-if="showSummary && memoryState.memory_summary" class="mem-summary-box">
        <div class="mem-summary-head">
          <span>上下文滚动摘要（已从窗口移出 {{ memoryState.compressed_messages }} 条 · 节省约 {{ memoryState.estimated_chars_saved }} 字上下文）</span>
        </div>
        <div class="mem-summary-text">{{ memoryState.memory_summary }}</div>
      </div>
    </div>

    <div ref="scrollEl" class="drawer-body">
      <div v-if="!messages.length" class="welcome-box">
        <div style="font-weight: 700; font-size: 14px; color: #0f172a; margin-bottom: 6px">
          欢迎使用全平台 AI 运维助手！
        </div>
        <div style="font-size: 12px; color: #64748b; line-height: 1.6; margin-bottom: 10px">
          支持多轮追问记忆，已挂载全平台风控、12人团队负荷、技能考核大盘与 5 个标准 MCP 实时工具：
        </div>
        <a-space wrap :size="[6, 8]">
          <a-tag
            v-for="q in adminPrompts"
            :key="q"
            color="blue"
            style="cursor: pointer; padding: 4px 10px; border-radius: 99px"
            @click="sendText(q)"
          >
            {{ q }}
          </a-tag>
        </a-space>
      </div>

      <div v-for="(m, idx) in messages" :key="m.id || idx" class="chat-row" :class="m.role">
        <div v-if="m.role === 'user'" class="bubble user">{{ m.content }}</div>
        <div v-else class="ai-wrap">
          <div v-if="m.tool_traces?.length" class="trace-pill" @click="m._show = !m._show">
            <span>⚡ 已调用 {{ m.tool_traces.length }} 个工具：{{ m.tool_traces.map((t: any) => t.label).join(' · ') }}</span>
            <span style="color: #2563eb">{{ m._show ? '收起' : '详情' }}</span>
          </div>
          <div v-if="m._show && m.tool_traces?.length" class="trace-box">
            <div v-for="(t, ti) in m.tool_traces" :key="ti" class="trace-item">
              <span>• {{ t.label }} (<code>{{ t.tool }}</code>)</span>
              <span style="color: #38bdf8">{{ t.data_source }} · {{ t.latency_ms }}ms</span>
            </div>
          </div>

          <div class="bubble ai">{{ m.content }}</div>

          <div v-for="(card, ci) in m.action_cards || []" :key="ci" class="ac-card">
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
              <strong style="font-size: 13px; color: #0f172a">{{ card.title }}</strong>
              <a-tag color="blue" style="margin: 0">{{ card.badge }}</a-tag>
            </div>
            <div v-if="card.subtitle" style="font-size: 12px; color: #64748b; margin-top: 3px">{{ card.subtitle }}</div>

            <div v-if="card.type === 'admin_nav'" style="margin-top: 8px">
              <a-button size="small" type="primary" @click="goPath(card.path)">立即前往 ›</a-button>
            </div>
            <div v-else-if="card.type === 'kb_citations'" class="kb-cite-list">
              <div v-for="(c, idx2) in card.citations || []" :key="idx2" class="kb-cite-row">
                <div class="kb-cite-title">
                  <span>《{{ c.title }}》</span>
                  <span class="kb-cite-ver">{{ c.version }}</span>
                  <span v-if="c.rerank_score !== null && c.rerank_score !== undefined" class="kb-cite-score">
                    精排 {{ Number(c.rerank_score).toFixed(3) }}
                  </span>
                </div>
                <div class="kb-cite-path">{{ c.section_path }}</div>
              </div>
            </div>
            <div v-else-if="card.type === 'kb_refusal'" class="kb-refusal-note">
              已拦截库外或越权问题，杜绝大模型编造回答。
            </div>
            <div v-else-if="card.type === 'push_feishu_report'" style="margin-top: 8px">
              <a-button size="small" type="primary" :loading="card._pushing" :disabled="card._pushed" @click="pushFeishu(card)">
                {{ card._pushed ? '✅ 已推送飞书' : '📤 一键推送到飞书' }}
              </a-button>
            </div>
            <div v-else-if="card.type === 'nav_route'" style="margin-top: 8px">
              <a-button size="small" type="primary" @click="openUrl(card.url)">🧭 打开高德路线</a-button>
            </div>
          </div>

          <div v-if="idx === messages.length - 1 && m.follow_ups?.length && !sending" style="margin-top: 8px">
            <a-space wrap :size="[6, 6]">
              <a-button v-for="fu in m.follow_ups" :key="fu" size="small" shape="round" @click="sendText(fu)">
                {{ fu }}
              </a-button>
            </a-space>
          </div>
        </div>
      </div>

      <div v-if="sending" class="chat-row assistant">
        <div class="bubble ai" style="color: #64748b">🤖 正在调用工具分析全平台实时数据...</div>
      </div>
    </div>

    <div class="drawer-footer">
      <a-input
        v-model:value="draft"
        placeholder="问全平台风险、团队忙闲、天气电价、全员考核、写飞书汇报..."
        @pressEnter="sendText()"
      />
      <a-button type="primary" :loading="sending" @click="sendText()">发送</a-button>
    </div>
  </a-drawer>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  CloseOutlined,
  DeleteOutlined,
  HistoryOutlined,
  MessageOutlined,
  PlusOutlined,
} from '@ant-design/icons-vue'
import api from '../api/client'

const router = useRouter()
const open = ref(false)
const scrollEl = ref<HTMLElement | null>(null)
const sessionId = ref('')
const sessions = ref<any[]>([])
const historyOpen = ref(false)
const messages = ref<any[]>([])
const memoryState = ref<any>(null)
const showSummary = ref(false)
const draft = ref('')
const sending = ref(false)
const restored = ref(false)

const adminPrompts = [
  '📈 总结今天全平台最紧急的3个风险和逾期单',
  '🛡️ 储能电池舱热失控冒烟分级预警与消防处置红线',
  '⚡ 直流桩报 DC-E104 绝缘报警的标准排查与处置步骤',
  '👷 12位师傅里谁最忙、谁最空闲可派单？',
  '📝 查看全员知识库技能考核成绩和薄弱点',
  '📤 帮我生成一份平台运营简报推到飞书',
]

function formatTime(iso?: string) {
  if (!iso) return ''
  return String(iso).replace('T', ' ').slice(5, 16)
}

async function fetchSessions() {
  try {
    const { data } = await api.get('/ai/copilot/sessions', { params: { channel: 'admin' } })
    sessions.value = data.items || []
  } catch {
    sessions.value = []
  }
}

async function toggleHistory() {
  historyOpen.value = !historyOpen.value
  if (historyOpen.value) await fetchSessions()
}

async function switchSession(id: string) {
  try {
    const res = await api.get(`/ai/copilot/sessions/${id}`)
    sessionId.value = id
    messages.value = (res.data.messages || []).map((m: any) => ({ ...m, _show: false }))
    memoryState.value = res.data.memory_state || null
    showSummary.value = false
    historyOpen.value = false
    scrollToBottom()
  } catch {
    message.error('加载历史对话失败')
  }
}

async function removeSession(id: string) {
  await api.delete(`/ai/copilot/sessions/${id}`)
  sessions.value = sessions.value.filter((s) => s.id !== id)
  if (sessionId.value === id) {
    sessionId.value = ''
    messages.value = []
    memoryState.value = null
    showSummary.value = false
  }
  message.success('已删除历史会话')
}

function scrollToBottom() {
  nextTick(() => {
    if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight
  })
}

async function restoreSession() {
  if (restored.value) return
  restored.value = true
  try {
    await fetchSessions()
    const latest = sessions.value[0]
    if (latest) {
      await switchSession(latest.id)
    }
  } catch {
    // ignore
  }
}

watch(open, (v) => {
  if (v) restoreSession()
})

function startNewSession() {
  sessionId.value = ''
  messages.value = []
  memoryState.value = null
  showSummary.value = false
  historyOpen.value = false
  message.success('已开启新对话（独立会话与滑动窗口已重置）')
}

async function sendText(custom?: string) {
  const txt = (custom ?? draft.value).trim()
  if (!txt || sending.value) return
  if (!custom) draft.value = ''
  messages.value.push({ role: 'user', content: txt })
  scrollToBottom()
  sending.value = true
  try {
    const { data } = await api.post('/ai/copilot/chat', {
      message: txt,
      session_id: sessionId.value || null,
      channel: 'admin',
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
      _show: false,
    })
    fetchSessions()
    scrollToBottom()
  } catch {
    message.error('AI 助手响应失败，请稍后重试')
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

async function pushFeishu(card: any) {
  card._pushing = true
  try {
    const { data } = await api.post('/ai/copilot/feishu-push', {
      title: card.report_title || card.title,
      content: card.report_content || '',
      header_color: 'blue',
    })
    if (data.status === 'sent') {
      card._pushed = true
      message.success('已实时推送到飞书！')
    } else {
      message.warning(`推送结果：${data.error || data.status}`)
    }
  } finally {
    card._pushing = false
  }
}

function goPath(path: string) {
  open.value = false
  router.push(path)
}

function openUrl(url: string) {
  if (url) window.open(url, '_blank')
}
</script>

<style scoped>
.admin-copilot-fab {
  position: fixed;
  right: 26px;
  bottom: 26px;
  z-index: 999;
  border: none;
  border-radius: 999px;
  padding: 12px 20px;
  font-size: 14px;
  font-weight: 700;
  color: #ffffff;
  background: linear-gradient(135deg, #2563eb 0%, #7c3aed 100%);
  box-shadow: 0 10px 26px rgba(37, 99, 235, 0.36);
  cursor: pointer;
  transition: transform 0.15s ease;
}
.admin-copilot-fab:hover {
  transform: translateY(-2px);
}
.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  background: #f8fafc;
}
.hist-count {
  margin-left: 4px;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.hist-backdrop {
  position: absolute;
  inset: 0;
  z-index: 25;
  background: rgba(15, 23, 42, 0.24);
  display: flex;
  justify-content: flex-start;
}
.hist-sidebar {
  width: 280px;
  max-width: 82%;
  height: 100%;
  background: #ffffff;
  border-right: 1px solid #e2e8f0;
  box-shadow: 8px 0 24px rgba(15, 23, 42, 0.12);
  display: flex;
  flex-direction: column;
}
.hist-side-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 10px;
  border-bottom: 1px solid #f1f5f9;
}
.hist-side-title {
  font-size: 13.5px;
  font-weight: 600;
  color: #0f172a;
}
.hist-icon-btn {
  width: 26px;
  height: 26px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: #64748b;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.15s ease, color 0.15s ease;
}
.hist-icon-btn:hover {
  background: #f1f5f9;
  color: #0f172a;
}
.hist-new-wrap {
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
}
.hist-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12.5px;
  color: #94a3b8;
}
.hist-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.hist-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid transparent;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}
.hist-item:hover {
  background: #f8fafc;
}
.hist-item.active {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.hist-item-ico {
  font-size: 13px;
  color: #64748b;
  flex-shrink: 0;
}
.hist-item.active .hist-item-ico {
  color: #2563eb;
}
.hist-item-body {
  flex: 1;
  min-width: 0;
}
.hist-item-title {
  font-size: 12.5px;
  font-weight: 500;
  color: #0f172a;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hist-item.active .hist-item-title {
  font-weight: 600;
  color: #1d4ed8;
}
.hist-item-time {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.hist-del-btn {
  opacity: 0;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: #94a3b8;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: opacity 0.15s ease, background-color 0.15s ease, color 0.15s ease;
}
.hist-item:hover .hist-del-btn,
.hist-item.active .hist-del-btn {
  opacity: 1;
}
.hist-del-btn:hover {
  background: #fee2e2;
  color: #dc2626;
}
.hist-side-foot {
  padding: 9px 14px;
  font-size: 11px;
  color: #94a3b8;
  border-top: 1px solid #f1f5f9;
  font-variant-numeric: tabular-nums;
}
.hist-slide-enter-active,
.hist-slide-leave-active {
  transition: opacity 0.18s ease;
}
.hist-slide-enter-active .hist-sidebar,
.hist-slide-leave-active .hist-sidebar {
  transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1);
}
.hist-slide-enter-from,
.hist-slide-leave-to {
  opacity: 0;
}
.hist-slide-enter-from .hist-sidebar,
.hist-slide-leave-to .hist-sidebar {
  transform: translateX(-100%);
}
.welcome-box {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 14px;
}
.chat-row {
  display: flex;
  margin-bottom: 14px;
}
.chat-row.user { justify-content: flex-end; }
.chat-row.assistant { justify-content: flex-start; }
.ai-wrap { width: 92%; }
.bubble {
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}
.bubble.user {
  max-width: 82%;
  background: #2563eb;
  color: #ffffff;
}
.bubble.ai {
  background: #ffffff;
  color: #1e293b;
  border: 1px solid #e2e8f0;
}
.trace-pill {
  display: flex;
  justify-content: space-between;
  font-size: 11.5px;
  color: #475569;
  background: #e2e8f0;
  padding: 4px 10px;
  border-radius: 8px;
  margin-bottom: 6px;
  cursor: pointer;
}
.trace-box {
  background: #0f172a;
  color: #e2e8f0;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 11.5px;
  margin-bottom: 6px;
}
.trace-item {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 2px 0;
}
.ac-card {
  margin-top: 8px;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  padding: 10px 12px;
}
.kb-cite-list {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.kb-cite-row {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 6px 8px;
}
.kb-cite-title {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 12px;
  font-weight: 600;
  color: #0f172a;
}
.kb-cite-ver {
  font-size: 11px;
  color: #475569;
  background: #e2e8f0;
  border-radius: 4px;
  padding: 0 5px;
}
.kb-cite-score {
  font-size: 11px;
  color: #6d28d9;
  background: #f5f3ff;
  border-radius: 4px;
  padding: 0 5px;
  font-variant-numeric: tabular-nums;
}
.kb-cite-path {
  font-size: 11px;
  color: #475569;
  margin-top: 3px;
}
.kb-refusal-note {
  margin-top: 6px;
  font-size: 12px;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 6px;
  padding: 6px 8px;
}
.drawer-footer {
  display: flex;
  gap: 8px;
  padding: 12px 16px;
  background: #ffffff;
  border-top: 1px solid #e2e8f0;
}
.mem-bar {
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  padding: 8px 14px;
  font-size: 11.5px;
}
.mem-bar.compressed {
  background: linear-gradient(90deg, #eff6ff 0%, #f5f3ff 100%);
  border-bottom-color: #c7d2fe;
}
.mem-bar-main {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.mem-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 99px;
  background: #e2e8f0;
  color: #1e293b;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.mem-pill.comp {
  background: #ede9fe;
  color: #6d28d9;
  border: 1px solid #c4b5fd;
}
.mem-sub {
  color: #64748b;
  font-size: 11px;
}
.mem-toggle-btn {
  margin-left: auto;
  border: 1px solid #93c5fd;
  background: #ffffff;
  color: #2563eb;
  border-radius: 99px;
  padding: 2px 10px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}
.mem-toggle-btn:hover {
  background: #eff6ff;
}
.mem-summary-box {
  margin-top: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #ffffff;
  border: 1px solid #c7d2fe;
}
.mem-summary-head {
  font-size: 11px;
  font-weight: 600;
  color: #4f46e5;
  margin-bottom: 4px;
}
.mem-summary-text {
  font-size: 11.5px;
  line-height: 1.55;
  color: #334155;
  white-space: pre-wrap;
}
.hist-comp-tag {
  display: inline-block;
  margin-left: 6px;
  padding: 0 5px;
  border-radius: 4px;
  background: #ede9fe;
  color: #6d28d9;
  font-size: 10.5px;
  font-weight: 600;
}
</style>
