<template>
  <div class="page-card">
    <a-space wrap style="margin-bottom: 14px">
      <a-input-search v-model:value="q.keyword" placeholder="搜索工单编号/工单名称/站点名称" style="width: 260px" @search="loadSubtasks" allow-clear />
      <a-select v-model:value="q.status" placeholder="任务状态" allow-clear style="width: 130px" @change="loadSubtasks">
        <a-select-option value="待完成">待完成</a-select-option>
        <a-select-option value="巡检中">巡检中</a-select-option>
        <a-select-option value="已完成">已完成</a-select-option>
      </a-select>
      <a-select v-model:value="q.order_type" placeholder="任务类型" allow-clear style="width: 130px" @change="loadSubtasks">
        <a-select-option v-for="t in ['巡视','特巡','消缺','设备检查','其他']" :key="t" :value="t">{{ t }}</a-select-option>
      </a-select>
      <a-checkbox v-model:checked="q.mine_only" @change="loadSubtasks">仅看我名下作业</a-checkbox>
    </a-space>

    <a-row :gutter="14">
      <a-col :xs="24" :md="12" :xl="8" v-for="s in items" :key="s.id" style="margin-bottom: 14px">
        <a-card size="small" hoverable>
          <template #title>
            <a-tag color="blue">{{ s.order_type }}</a-tag>
            <span>#{{ s.sequence }} {{ s.order_name }}</span>
          </template>
          <template #extra>
            <a-tag :color="s.status === '已完成' ? 'green' : (s.status === '巡检中' ? 'processing' : 'orange')">{{ s.status }}</a-tag>
          </template>
          <div class="mono" style="font-size: 12px; color: #64748b">{{ s.order_no }} · 计划日期：{{ s.plan_date }}</div>
          <div style="margin: 6px 0"><b>站点：</b>{{ s.station_name }}</div>
          <div style="font-size: 12px; color: #64748b">执行人：{{ s.assignee_name || '待指派' }} ｜ 锁定状态：{{ s.is_locked ? '已锁定(不重排)' : '可调度' }}</div>
          <a-space style="margin-top: 10px">
            <a-button v-if="s.status === '待完成'" size="small" type="primary" @click="startTask(s.id)">GPS 签到开始</a-button>
            <a-button v-if="s.status === '巡检中'" size="small" type="primary" @click="quickComplete(s.id)">快捷提交正常巡检</a-button>
          </a-space>
        </a-card>
      </a-col>
    </a-row>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const q = reactive({ keyword: '', status: undefined as string | undefined, order_type: undefined as string | undefined, mine_only: false })
const items = ref<any[]>([])

async function loadSubtasks() {
  const { data } = await api.get('/subtasks', { params: q })
  items.value = data.items || []
}

async function startTask(id: string) {
  await api.post(`/subtasks/${id}/start?lat=31.2047&lng=121.5912`)
  message.success('已签到并开始作业')
  loadSubtasks()
}

async function quickComplete(id: string) {
  await api.post('/inspections', {
    subtask_id: id,
    checkin_location: '现场GPS定位签到',
    items: [
      { category: '外观与枪头', item_name: '枪头与电缆检查', check_result: '正常' },
      { category: '配电与温控', item_name: '功率模块散热检查', check_result: '正常' },
    ],
    remark: '现场设备巡检均正常，已归档留证。',
    images: ['/uploads/demo/inspection_ok.svg'],
    complete_subtask: true,
  })
  message.success('作业子任务已闭环完成')
  loadSubtasks()
}

onMounted(loadSubtasks)
</script>
