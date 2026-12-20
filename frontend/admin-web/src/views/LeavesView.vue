<template>
  <div>
    <div class="page-card">
      <div class="section-heading">
        <div>
          <span class="section-heading-title">员工请假审批与未完成工单改派</span>
          <span class="section-heading-sub" style="margin-left: 10px">一线师傅在手机员工端提交请假，平台管理员在此审批并一键交接其手头未完成工单</span>
        </div>
        <a-space>
          <a-radio-group v-model:value="statusFilter" button-style="solid" size="small" @change="loadLeaves">
            <a-radio-button value="">全部</a-radio-button>
            <a-radio-button value="待审批">待审批</a-radio-button>
            <a-radio-button value="已批准">已批准</a-radio-button>
            <a-radio-button value="已驳回">已驳回</a-radio-button>
          </a-radio-group>
          <a-button size="small" @click="loadLeaves">刷新</a-button>
        </a-space>
      </div>

      <a-table :dataSource="items" :loading="loading" rowKey="id" size="middle">
        <a-table-column title="请假师傅" width="170">
          <template #default="{ record }">
            <strong>{{ record.user_name }}</strong>
            <div style="font-size: 12px; color: #64748b">{{ record.station_name || record.project_name || '-' }}</div>
          </template>
        </a-table-column>
        <a-table-column title="请假类型" dataIndex="leave_type" width="95">
          <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
        </a-table-column>
        <a-table-column title="请假时间" width="210">
          <template #default="{ record }">{{ record.start_date }} 至 {{ record.end_date }}</template>
        </a-table-column>
        <a-table-column title="请假事由" dataIndex="reason" />
        <a-table-column title="手头未完成工单" width="145">
          <template #default="{ record }">
            <a-tag :color="record.unfinished_count > 0 ? 'orange' : 'green'">
              {{ record.unfinished_count > 0 ? `${record.unfinished_count} 单待交接` : '无未完成单' }}
            </a-tag>
          </template>
        </a-table-column>
        <a-table-column title="审批状态" width="100">
          <template #default="{ record }">
            <a-tag :color="record.status === '已批准' ? 'green' : (record.status === '已驳回' ? 'red' : 'gold')">{{ record.status }}</a-tag>
          </template>
        </a-table-column>
        <a-table-column title="审批操作" width="220">
          <template #default="{ record }">
            <a-space size="small">
              <a-button v-if="record.status === '待审批'" size="small" type="primary" @click="reviewLeave(record, '已批准')">批准</a-button>
              <a-button v-if="record.status === '待审批'" size="small" danger @click="reviewLeave(record, '已驳回')">驳回</a-button>
              <a-button
                v-if="record.status === '已批准' && record.unfinished_count > 0"
                size="small"
                type="primary"
                style="background: #d97706; border-color: #d97706"
                @click="openReassignModal(record)"
              >
                一键改派工单
              </a-button>
              <a-tag v-if="record.reassigned" color="cyan">已改派</a-tag>
            </a-space>
          </template>
        </a-table-column>
      </a-table>
    </div>

    <!-- 批假后未完成工单一键改派弹窗 -->
    <a-modal v-model:open="reassignOpen" title="批准请假：未完成工单一键改派" @ok="doReassign" ok-text="确认一键改派">
      <template v-if="reassignTarget">
        <a-alert
          type="warning"
          show-icon
          style="margin-bottom: 14px"
          :message="`${reassignTarget.user_name} 请假已批准，名下有 ${reassignOrders.length} 条未完成工单需要交接（已完成子任务自动锁定不动）`"
        />
        <div style="margin-bottom: 12px">
          <div v-for="wo in reassignOrders" :key="wo.id" style="padding: 6px 10px; background: #f8fafc; border-radius: 6px; margin-bottom: 6px; font-size: 13px">
            <strong>{{ wo.order_name }}</strong>（{{ wo.station_name }} · {{ wo.status }}）
          </div>
        </div>
        <a-form layout="vertical">
          <a-form-item label="选择替班接单的在岗师傅">
            <a-select v-model:value="replacementUserId" placeholder="系统自动推荐同片区在岗师傅">
              <a-select-option v-for="c in candidateStaff" :key="c.id" :value="c.id">
                {{ c.real_name }}（{{ c.station_name || '本片区' }} · 在手 {{ c.active_order_count ?? 0 }} 单）
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-form>
      </template>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const loading = ref(false)
const statusFilter = ref('')
const items = ref<any[]>([])

const reassignOpen = ref(false)
const reassignTarget = ref<any>(null)
const reassignOrders = ref<any[]>([])
const candidateStaff = ref<any[]>([])
const replacementUserId = ref<string | undefined>(undefined)

async function loadLeaves() {
  loading.value = true
  try {
    const { data } = await api.get('/leaves', { params: { status: statusFilter.value || undefined } })
    items.value = data.items || []
  } finally {
    loading.value = false
  }
}

async function reviewLeave(record: any, status: string) {
  const { data } = await api.post(`/leaves/${record.id}/review`, { status })
  message.success(status === '已批准' ? '请假已批准' : '请假已驳回')
  await loadLeaves()
  if (status === '已批准' && data.affected_orders?.length) {
    reassignTarget.value = record
    reassignOrders.value = data.affected_orders
    candidateStaff.value = data.candidate_replacements || []
    replacementUserId.value = candidateStaff.value[0]?.id
    reassignOpen.value = true
  }
}

async function openReassignModal(record: any) {
  reassignTarget.value = record
  reassignOrders.value = record.unfinished_orders || []
  const { data } = await api.get('/admin/staff-options', { params: { project_id: record.project_id || undefined } })
  candidateStaff.value = (data.items || []).filter((u: any) => u.id !== record.user_id && u.shift_status === 'on_duty')
  replacementUserId.value = candidateStaff.value[0]?.id
  reassignOpen.value = true
}

async function doReassign() {
  if (!reassignTarget.value) return
  const { data } = await api.post(`/leaves/${reassignTarget.value.id}/reassign`, { replacement_user_id: replacementUserId.value })
  message.success(`已将 ${data.reassigned_count} 条未完成工单改派给 ${data.replacement_name}`)
  reassignOpen.value = false
  loadLeaves()
}

onMounted(loadLeaves)
</script>
