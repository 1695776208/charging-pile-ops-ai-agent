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
          <div v-if="m.router_decision" class="router-pill" :class="routerPillClass(m.router_decision)">
            <span>{{ routerPillText(m.router_decision) }}</span>
            <span class="router-lat">{{ m.router_decision.latency_ms }}ms</span>
          </div>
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

          <div class="bubble ai">{{ m.content }}<span v-if="m._streaming" class="stream-cursor">▍</span><span v-if="m._streaming && !m.content" class="stream-status">{{ m._statusText || '正在思考...' }}</span></div>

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

      <div v-if="sending && !messages.some((x) => x._streaming)" class="chat-row assistant">
        <div class="bubble ai" style="color: #64748b">🤖 正在建立 SSE 流式通道...</div>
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
  '刚才打开柜门一股焦糊味，里面线皮都发黑了',
  '不是查工单，就问今天上海天气怎么样',
  '总结今天全平台最紧急的3个风险和逾期单',
  '不用查我个人业绩，我要看12位师傅里谁最空闲',
  '看看今天上海天气怎么样，顺便规划我手头工单路线，再写份日报推飞书',
  'DC-E104 绝缘报警标准排查与处置步骤',
]

const DOMAIN_LABELS: Record<string, string> = {
  kb_troubleshoot: '故障规范/知识库',
  personal_ops: '个人工单/业绩',
  route_and_env: '路线/天气/电价',
  report_and_quiz: '汇报/刷题',
  admin_analytics: '全平台管理大盘',
  chitchat: '寒暄闲聊',
  multi_domain: '跨多域复合',
}

function routerPillClass(rd: any) {
  if (!rd) return ''
  if (rd.rbac_blocked) return 'blocked'
  if (rd.fast_chitchat) return 'fast'
  if (rd.source === 'l0_rule') return 'l0'
  if (rd.source === 'l2_escalated') return 'escalate'
  return 'onnx'
}

function routerPillText(rd: any) {
  if (!rd) return ''
  const dom = DOMAIN_LABELS[rd.domain] || rd.domain
  const pct = Math.round(Number(rd.confidence || 0) * 100)
  if (rd.rbac_blocked) return `🛡️ 本地 INT8 ONNX · 越权秒拦（${pct}%）· 0 Token`
  if (rd.fast_chitchat) return `⚡ 本地路由 · 寒暄直答 · 0 Token`
  if (rd.source === 'l0_rule') {
    const cnt = rd.allowed_tools_count
    return `⚡ L0 规则快车道 · ${dom}${cnt >= 0 ? ` · 工具裁剪至 ${cnt} 个` : ''}`
  }
  if (rd.source === 'l2_escalated') return `🔀 本地 INT8 ONNX · ${dom} · 升级全量 ReAct`
  if (rd.source === 'rule_fallback') return `⚙️ 规则兜底 · ${dom}`
  const cnt = rd.allowed_tools_count
  const extra = rd.force_kb_grounding ? ' · 强绑RAG' : ''
  return `🧠 本地 INT8 ONNX · ${dom} · 置信度 ${pct}%${cnt >= 0 ? ` · 工具裁剪至 ${cnt} 个` : ''}${extra}`
}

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
  const aiEntry: any = {
    id: `stream-${Date.now()}`,
    role: 'assistant',
    content: '',
    tool_traces: [],
    action_cards: [],
    follow_ups: [],
    router_decision: null,
    _show: false,
    _streaming: true,
    _statusText: '正在识别意图...',
  }
  messages.value.push(aiEntry)
  const reactiveAi = messages.value[messages.value.length - 1]
  scrollToBottom()
  sending.value = true
  try {
    const token = localStorage.getItem('ops_token')
    const resp = await fetch('/api/v1/ai/copilot/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        message: txt,
        session_id: sessionId.value || null,
        channel: 'admin',
      }),
    })
    if (resp.status === 401) {
      localStorage.removeItem('ops_token')
      localStorage.removeItem('ops_user')
      window.location.href = '/login'
      return
    }
    if (!resp.ok || !resp.body) {
      throw new Error(`HTTP ${resp.status}`)
    }
    const reader = resp.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''

    const handleFrame = (raw: string) => {
      const normalized = raw.replace(/\r\n/g, '\n')
      let evName = 'message'
      const dataLines: string[] = []
      for (const line of normalized.split('\n')) {
        if (line.startsWith('event:')) evName = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      }
      if (!dataLines.length) return
      let payload: any = {}
      try {
        payload = JSON.parse(dataLines.join('\n'))
      } catch {
        return
      }
      if (evName === 'router') {
        reactiveAi.router_decision = payload
        reactiveAi._statusText = '正在分析并调用工具...'
      } else if (evName === 'status') {
        reactiveAi._statusText = payload.text || '正在生成...'
      } else if (evName === 'tool_start') {
        reactiveAi._statusText = `正在调用 ${payload.label || payload.tool}...`
      } else if (evName === 'tool_done') {
        if (payload.trace) reactiveAi.tool_traces.push(payload.trace)
        if (Array.isArray(payload.new_cards) && payload.new_cards.length) {
          reactiveAi.action_cards.push(...payload.new_cards)
        }
      } else if (evName === 'cards') {
        if (Array.isArray(payload.action_cards)) {
          reactiveAi.action_cards = payload.action_cards
        }
      } else if (evName === 'token') {
        reactiveAi.content += String(payload.delta || '')
      } else if (evName === 'done') {
        sessionId.value = payload.session_id || sessionId.value
        if (payload.memory_state) memoryState.value = payload.memory_state
        reactiveAi.id = payload.message_id || reactiveAi.id
        if (payload.answer) reactiveAi.content = payload.answer
        if (Array.isArray(payload.tool_traces)) reactiveAi.tool_traces = payload.tool_traces
        if (Array.isArray(payload.action_cards)) reactiveAi.action_cards = payload.action_cards
        if (Array.isArray(payload.follow_ups)) reactiveAi.follow_ups = payload.follow_ups
        if (payload.router_decision) reactiveAi.router_decision = payload.router_decision
        reactiveAi._streaming = false
      } else if (evName === 'error') {
        throw new Error(payload.detail || '流式响应异常')
      }
      scrollToBottom()
    }

    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let sepIdx = buffer.search(/\r?\n\r?\n/)
      while (sepIdx >= 0) {
        const sepLen = buffer.slice(sepIdx).startsWith('\r\n\r\n') ? 4 : 2
        const block = buffer.slice(0, sepIdx)
        buffer = buffer.slice(sepIdx + sepLen)
        if (block.trim()) handleFrame(block)
        sepIdx = buffer.search(/\r?\n\r?\n/)
      }
    }
    if (buffer.trim()) handleFrame(buffer)
    reactiveAi._streaming = false
    fetchSessions()
    scrollToBottom()
  } catch {
    reactiveAi._streaming = false
    if (!reactiveAi.content) {
      reactiveAi.content = 'AI 助手流式响应失败，请稍后重试。'
    }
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
.router-pill {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 8px;
  margin-bottom: 5px;
  border: 1px solid transparent;
}
.router-pill.onnx { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.router-pill.l0 { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
.router-pill.fast { background: #f0fdf4; color: #15803d; border-color: #bbf7d0; }
.router-pill.escalate { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.router-pill.blocked { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }
.router-lat {
  font-variant-numeric: tabular-nums;
  opacity: 0.85;
  flex-shrink: 0;
}
.stream-cursor {
  display: inline-block;
  color: #2563eb;
  margin-left: 2px;
  animation: curBlink 0.9s steps(2, start) infinite;
}
.stream-status {
  color: #64748b;
  font-size: 12px;
  margin-left: 4px;
}
@keyframes curBlink {
  to { visibility: hidden; }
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
