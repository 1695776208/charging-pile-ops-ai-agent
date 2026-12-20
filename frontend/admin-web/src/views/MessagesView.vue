<template>
  <div class="page-card">
    <a-space wrap style="width: 100%; justify-content: space-between; margin-bottom: 14px">
      <a-space wrap>
        <a-radio-group v-model:value="msgType" button-style="solid" @change="loadMessages">
          <a-radio-button value="">全部消息</a-radio-button>
          <a-radio-button value="工单退回提醒">工单退回</a-radio-button>
          <a-radio-button value="紧急工单提醒">紧急工单</a-radio-button>
          <a-radio-button value="逾期工单提醒">逾期工单</a-radio-button>
          <a-radio-button value="工单取消提醒">工单取消</a-radio-button>
        </a-radio-group>
        <a-tag color="red" v-if="unreadCount">未读 {{ unreadCount }} 条</a-tag>
      </a-space>
      <a-button @click="markAllRead">全部标为已读</a-button>
    </a-space>

    <a-list :dataSource="items" bordered>
      <template #renderItem="{ item }">
        <a-list-item style="cursor: pointer" @click="openDetail(item)">
          <a-list-item-meta :description="item.content">
            <template #title>
              <a-badge :dot="!item.is_read" :offset="[6, 0]">
                <a-tag :color="typeColor(item.msg_type)">{{ item.msg_type }}</a-tag>
                <span :style="{ fontWeight: item.is_read ? 400 : 700 }">{{ item.title }}</span>
              </a-badge>
            </template>
          </a-list-item-meta>
          <template #extra>
            <span style="color: #94a3b8; font-size: 12px">{{ item.created_at?.slice(0, 19).replace('T', ' ') }}</span>
          </template>
        </a-list-item>
      </template>
    </a-list>

    <a-drawer v-model:open="detailOpen" :title="activeMsg?.title || '消息详情'" width="520px">
      <template v-if="activeMsg">
        <a-alert :message="activeMsg.content" type="info" style="margin-bottom: 14px" />
        <a-descriptions bordered size="small" :column="1" v-if="activeMsg.detail_payload">
          <a-descriptions-item label="消息类型">{{ activeMsg.msg_type }}</a-descriptions-item>
          <a-descriptions-item label="工单类型">{{ activeMsg.detail_payload.order_type || '-' }}</a-descriptions-item>
          <a-descriptions-item label="工单编号">{{ activeMsg.detail_payload.order_no || '-' }}</a-descriptions-item>
          <a-descriptions-item label="工单名称">{{ activeMsg.detail_payload.order_name || '-' }}</a-descriptions-item>
          <a-descriptions-item label="项目名称">{{ activeMsg.detail_payload.project_name || '-' }}</a-descriptions-item>
          <a-descriptions-item label="站点名称">{{ activeMsg.detail_payload.station_name || '-' }}</a-descriptions-item>
          <a-descriptions-item label="巡检人员">{{ activeMsg.detail_payload.inspector_name || '-' }}</a-descriptions-item>
          <a-descriptions-item label="巡检日期">{{ activeMsg.detail_payload.inspect_date || '-' }}</a-descriptions-item>
          <a-descriptions-item label="巡检频率/次数">{{ activeMsg.detail_payload.inspect_frequency || '-' }} / {{ activeMsg.detail_payload.inspect_count || '-' }}</a-descriptions-item>
          <a-descriptions-item label="备注">{{ activeMsg.detail_payload.remark || '-' }}</a-descriptions-item>
        </a-descriptions>
      </template>
    </a-drawer>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const msgType = ref('')
const items = ref<any[]>([])
const unreadCount = ref(0)
const detailOpen = ref(false)
const activeMsg = ref<any>(null)

function typeColor(t: string) {
  return ({ 工单退回提醒: 'volcano', 紧急工单提醒: 'orange', 逾期工单提醒: 'red', 工单取消提醒: 'default' } as any)[t] || 'blue'
}

async function loadMessages() {
  const { data } = await api.get('/messages', { params: { msg_type: msgType.value || undefined } })
  items.value = data.items || []
  unreadCount.value = data.unread_count || 0
  auth.unreadMessages = unreadCount.value
}

async function openDetail(item: any) {
  const { data } = await api.get(`/messages/${item.id}`)
  activeMsg.value = data
  detailOpen.value = true
  await loadMessages()
}

async function markAllRead() {
  await api.post('/messages/read-all')
  message.success('已全部标为已读')
  loadMessages()
}

onMounted(loadMessages)
</script>
