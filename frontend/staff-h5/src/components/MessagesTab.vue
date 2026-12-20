<template>
  <div>
    <div style="display: flex; justify-content: space-between; align-items: center; padding: 10px 12px 2px">
      <div style="display: flex; gap: 6px">
        <span class="pill" :class="{ active: !unreadOnly }" @click="unreadOnly = false; loadMessages()">全部消息 ({{ total }})</span>
        <span class="pill" :class="{ active: unreadOnly }" @click="unreadOnly = true; loadMessages()">仅看未读 ({{ unreadCount }})</span>
      </div>
      <button v-if="unreadCount > 0" class="btn sm ghost" @click="markAllRead">全部已读</button>
    </div>

    <div v-if="!messages.length" class="card" style="text-align: center; color: #64748b; padding: 36px 16px">
      <div style="font-size: 28px; margin-bottom: 8px">🔔</div>
      <div>{{ unreadOnly ? '所有消息都已读完啦' : '暂无新消息通知' }}</div>
    </div>

    <div
      class="card msg-card"
      :class="{ unread: !m.is_read }"
      v-for="m in messages"
      :key="m.id"
      @click="openMsg(m)"
    >
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 5px">
        <span class="tag" :class="msgColor(m.msg_type)">{{ m.msg_type }}</span>
        <div style="display: flex; align-items: center; gap: 6px">
          <span style="font-size: 11px; color: #94a3b8">{{ (m.created_at || '').slice(5, 16).replace('T', ' ') }}</span>
          <span v-if="!m.is_read" class="red-dot"></span>
        </div>
      </div>
      <div style="font-weight: 700; font-size: 14px; color: #0f172a">{{ m.title }}</div>
      <div style="font-size: 12.5px; color: #475569; margin-top: 4px; line-height: 1.6">{{ m.content }}</div>

      <div v-if="expandedId === m.id" class="msg-detail">
        <div v-if="m.detail_payload?.order_no">工单号：{{ m.detail_payload.order_no }} · {{ m.detail_payload.order_type }}</div>
        <div v-if="m.detail_payload?.station_name">目标站点：{{ m.detail_payload.station_name }}</div>
        <div v-if="m.detail_payload?.inspect_date">计划时间：{{ m.detail_payload.inspect_date }}</div>
        <button
          v-if="m.work_order_id"
          class="btn sm"
          style="margin-top: 8px"
          @click.stop="$emit('open-order', m.work_order_id)"
        >
          📋 立即查看关联工单 ›
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import api from '../api'

const emit = defineEmits(['notify', 'unread-change', 'open-order'])

const unreadOnly = ref(false)
const messages = ref([])
const total = ref(0)
const unreadCount = ref(0)
const expandedId = ref('')

function msgColor(t) {
  if ((t || '').includes('逾期') || (t || '').includes('退回')) return 'red'
  if ((t || '').includes('紧急') || (t || '').includes('新派')) return 'orange'
  return ''
}

async function loadMessages() {
  const { data } = await api.get('/messages', { params: { unread_only: unreadOnly.value } })
  messages.value = data.items || []
  total.value = data.total || 0
  unreadCount.value = data.unread_count || 0
  emit('unread-change', unreadCount.value)
}

async function openMsg(m) {
  expandedId.value = expandedId.value === m.id ? '' : m.id
  if (!m.is_read) {
    await api.post(`/messages/${m.id}/read`)
    m.is_read = true
    unreadCount.value = Math.max(0, unreadCount.value - 1)
    emit('unread-change', unreadCount.value)
  }
}

async function markAllRead() {
  await api.post('/messages/read-all')
  emit('notify', '已将全部消息标记为已读')
  loadMessages()
}

onMounted(loadMessages)
</script>

<style scoped>
.msg-card { cursor: pointer; }
.msg-card.unread { border-left: 4px solid #2563eb; background: #fafdff; }
.red-dot { width: 8px; height: 8px; border-radius: 50%; background: #ef4444; display: inline-block; }
.msg-detail {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #e2e8f0;
  font-size: 12px;
  color: #475569;
  line-height: 1.7;
}
</style>
