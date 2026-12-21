<template>
  <!-- 右下角全局悬浮按钮 -->
  <button v-if="!open" class="admin-copilot-fab" @click="open = true">
    🤖 AI 运维助手
  </button>

  <a-drawer
    v-model:open="open"
    title="🤖 AI 运维调度 Copilot（多轮 ReAct + MCP）"
    placement="right"
    :width="470"
    :body-style="{ padding: 0, display: 'flex', flexDirection: 'column', height: '100%' }"
  >
    <template #extra>
      <a-button size="small" @click="startNewSession">+ 新对话</a-button>
    </template>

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
import api from '../api/client'

const router = useRouter()
const open = ref(false)
const scrollEl = ref<HTMLElement | null>(null)
const sessionId = ref('')
const messages = ref<any[]>([])
const draft = ref('')
const sending = ref(false)
const restored = ref(false)

const adminPrompts = [
  '📈 总结今天全平台最紧急的3个风险和逾期单',
  '👷 12位师傅里谁最忙、谁最空闲可派单？',
  '📝 查看全员知识库技能考核成绩和薄弱点',
  '🌤️ 上海和深圳今天实时天气与特巡预警',
  '⚡ 张江站设备健康和当前分时电价策略',
  '📤 帮我生成一份平台运营简报推到飞书',
]

function scrollToBottom() {
  nextTick(() => {
    if (scrollEl.value) scrollEl.value.scrollTop = scrollEl.value.scrollHeight
  })
}

async function restoreSession() {
  if (restored.value) return
  restored.value = true
  try {
    const { data } = await api.get('/ai/copilot/sessions', { params: { channel: 'admin' } })
    const latest = (data.items || [])[0]
    if (latest) {
      sessionId.value = latest.id
      const res = await api.get(`/ai/copilot/sessions/${latest.id}`)
      messages.value = (res.data.messages || []).map((m: any) => ({ ...m, _show: false }))
      scrollToBottom()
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
  message.success('已开启新对话')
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
    messages.value.push({
      id: data.message_id,
      role: 'assistant',
      content: data.answer,
      tool_traces: data.tool_traces || [],
      action_cards: data.action_cards || [],
      follow_ups: data.follow_ups || [],
      _show: false,
    })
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
  border-left: 4px solid #2563eb;
  border-radius: 10px;
  padding: 10px 12px;
}
.drawer-footer {
  display: flex;
  gap: 8px;
  padding: 12px 16px;
  background: #ffffff;
  border-top: 1px solid #e2e8f0;
}
</style>
