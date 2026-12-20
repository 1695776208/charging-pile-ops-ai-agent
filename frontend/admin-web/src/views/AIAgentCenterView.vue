<template>
  <div>
    <div class="ai-banner">
      <h3 style="color: #fff; margin: 0 0 6px">🤖 LangGraph 多 Agent 协同编排中心（硬约束代码化 · 多方案比选 · 中断恢复人工确认 · 异常局部重排）</h3>
      <div style="font-size: 13px; opacity: 0.9">
        工作流：load_task → data_perception → constraint_parse → rule_validation → work_order_generation(CP-SAT) → task_scheduling → inspection_processing → fault_diagnosis(RAG) → report_generation → human_confirmation(interrupt) → dispatch_execution
      </div>
    </div>

    <div class="page-card">
      <a-tabs v-model:activeKey="activeTab">
        <!-- Tab 1: LangGraph 有状态编排与人工确认 -->
        <a-tab-pane key="workflow" tab="LangGraph 工作流与人工确认">
          <a-space wrap style="margin-bottom: 16px">
            <a-select v-model:value="wfForm.order_type" style="width: 130px">
              <a-select-option v-for="t in ['巡视','特巡','消缺','设备检查','其他']" :key="t" :value="t">{{ t }}</a-select-option>
            </a-select>
            <a-select v-model:value="wfForm.inspect_frequency" style="width: 100px">
              <a-select-option value="日">按日</a-select-option>
              <a-select-option value="周">按周</a-select-option>
              <a-select-option value="月">按月</a-select-option>
            </a-select>
            <a-input-number v-model:value="wfForm.inspect_cycle_count" :min="1" addon-before="周期" style="width: 130px" />
            <a-input-number v-model:value="wfForm.inspect_count" :min="1" addon-before="频次" style="width: 130px" />
            <a-button type="primary" :loading="wfLoading" @click="createAndRunWorkflow">🚀 创建并启动 LangGraph 编排</a-button>
            <a-button @click="loadTasks">刷新任务列表</a-button>
          </a-space>

          <a-row :gutter="16">
            <a-col :xs="24" :lg="8">
              <h4>Agent 编排任务记录</h4>
              <a-list :dataSource="tasks" bordered size="small">
                <template #renderItem="{ item }">
                  <a-list-item style="cursor: pointer" :style="{ background: activeTask?.task_id === item.id ? '#eff6ff' : '' }" @click="inspectTask(item.id)">
                    <a-list-item-meta :title="`任务 ${item.id.slice(0, 8)} (${item.rule_version})`" :description="`节点: ${item.current_node} · 重排 ${item.replan_count} 次`" />
                    <a-tag :color="taskColor(item.status)">{{ item.status }}</a-tag>
                  </a-list-item>
                </template>
              </a-list>
            </a-col>

            <a-col :xs="24" :lg="16">
              <a-empty v-if="!activeTask" description="请选择左侧任务或点击上方启动新的 LangGraph 编排工作流" />
              <template v-else>
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
                  <div>
                    <strong>任务 ID：</strong><span class="mono">{{ activeTask.task_id }}</span>
                    <a-tag :color="taskColor(activeTask.status)" style="margin-left: 8px">{{ activeTask.status }}</a-tag>
                    <a-tag color="purple">规则版本 {{ activeTask.rule_version }}</a-tag>
                    <a-tag v-if="activeTask.replan_count" color="volcano">已重排 {{ activeTask.replan_count }} 次</a-tag>
                  </div>
                  <a-button v-if="activeTask.status === 'completed'" danger size="small" @click="replanOpen = true">⚠ 模拟突发异常触发重排</a-button>
                </div>

                <a-progress :percent="activeTask.progress" :status="activeTask.status === 'failed' ? 'exception' : (activeTask.status === 'completed' ? 'success' : 'active')" />

                <!-- LLM 方案解释与人工确认中断区 -->
                <a-alert v-if="activeTask.plan_explanation" type="info" show-icon :message="activeTask.plan_explanation" style="margin: 12px 0" />

                <template v-if="activeTask.scored_plans?.length">
                  <h4>多方案比选（OR-Tools CP-SAT + 启发式混合求解）</h4>
                  <a-row :gutter="12" style="margin-bottom: 14px">
                    <a-col :span="8" v-for="p in activeTask.scored_plans" :key="p.plan_id">
                      <a-card size="small" :style="{ borderColor: selectedPlanId === p.plan_id ? '#1677ff' : '#e2e8f0', borderWidth: selectedPlanId === p.plan_id ? '2px' : '1px' }" hoverable @click="selectedPlanId = p.plan_id">
                        <template #title>{{ p.plan_name }}</template>
                        <template #extra><a-tag color="blue">{{ p.scores.total_score }} 分</a-tag></template>
                        <div style="font-size: 12px; color: #475569; margin-bottom: 6px">{{ p.strategy }}</div>
                        <div style="font-size: 12px">子任务数：<b>{{ p.total_subtasks }}</b> ｜ 预计里程：<b>{{ p.estimated_total_km }} km</b></div>
                        <div style="font-size: 12px; margin-top: 4px">
                          公平 {{ p.scores.fairness_score }} · 里程 {{ p.scores.distance_score }} · 技能 {{ p.scores.skill_match_score }}
                        </div>
                        <div style="font-size: 12px; color: #64748b; margin-top: 4px">引擎：{{ p.solver_engine }}</div>
                      </a-card>
                    </a-col>
                  </a-row>

                  <div v-if="activeTask.status === 'waiting_confirmation'" style="background: #fffbeb; border: 1px solid #fcd34d; border-radius: 8px; padding: 14px; margin-bottom: 14px">
                    <strong>⏸ LangGraph 已在 human_confirmation 节点中断，等待人工确认：</strong>
                    <div style="margin-top: 10px">
                      <a-space>
                        <span>已选定方案：<b>方案 {{ selectedPlanId }}</b></span>
                        <a-button type="primary" :loading="confirming" @click="confirmPlan(true)">✅ 批准方案 {{ selectedPlanId }} 并幂等下发员工端</a-button>
                      </a-space>
                    </div>
                  </div>
                </template>

                <a-alert
                  v-if="activeTask.dispatch_result"
                  type="success"
                  show-icon
                  :message="`已幂等下发方案 ${activeTask.dispatch_result.approved_plan_id}，生成工单：${activeTask.dispatch_result.work_order_no}（分配 ${activeTask.dispatch_result.dispatched_assignments} 个子任务）`"
                  style="margin-bottom: 12px"
                />

                <h4>LangGraph 节点执行轨迹与 WebSocket 实时事件</h4>
                <a-timeline style="margin-top: 10px">
                  <a-timeline-item v-for="tr in activeTask.traces" :key="tr.id" :color="tr.status === 'failed' ? 'red' : 'blue'">
                    <b>{{ tr.node_name }}</b> ({{ tr.agent_name }}) — {{ tr.duration_ms }}ms
                    <span style="color: #64748b; font-size: 12px; margin-left: 8px">{{ JSON.stringify(tr.output_summary) }}</span>
                  </a-timeline-item>
                </a-timeline>
              </template>
            </a-col>
          </a-row>
        </a-tab-pane>

        <!-- Tab 2: 多 Agent 专项能力工作台 -->
        <a-tab-pane key="agents" tab="专项 Agent 工具台（诊断/建议/风控）">
          <a-row :gutter="16">
            <a-col :xs="24" :lg="12">
              <a-card title="🔧 智能故障诊断 & 运维建议 Agent" size="small">
                <a-textarea v-model:value="diagDesc" :rows="3" placeholder="输入设备告警或故障现象，例如：张江2#桩功率模块82℃过温降额" />
                <a-space style="margin-top: 10px">
                  <a-button type="primary" @click="runQuickDiag">执行 RAG 根因诊断</a-button>
                  <a-button @click="runQuickSuggest">生成可执行运维建议</a-button>
                </a-space>
                <pre v-if="agentOut" style="margin-top: 12px; background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; max-height: 300px; overflow: auto; font-size: 12px">{{ JSON.stringify(agentOut, null, 2) }}</pre>
              </a-card>
            </a-col>
            <a-col :xs="24" :lg="12">
              <a-card title="🛡 智能风控 Agent（异常工单/故障/巡检/核销/消防检查）" size="small">
                <a-button type="primary" danger @click="runRiskCheck">一键全平台风控扫描</a-button>
                <div v-if="riskOut" style="margin-top: 12px">
                  <a-tag color="blue">健康风控分：{{ riskOut.risk_score }}</a-tag>
                  <a-tag :color="riskOut.risk_level === '高' ? 'red' : 'orange'">风险等级：{{ riskOut.risk_level }}</a-tag>
                  <a-list :dataSource="riskOut.findings" size="small" style="margin-top: 10px">
                    <template #renderItem="{ item }">
                      <a-list-item>
                        <a-tag color="red">{{ item.risk_type }}</a-tag>
                        <span><b>{{ item.target }}</b>：{{ item.detail }}</span>
                      </a-list-item>
                    </template>
                  </a-list>
                </div>
              </a-card>
            </a-col>
          </a-row>
        </a-tab-pane>

        <!-- Tab 3: MCP 运营平台统一工具调用 -->
        <a-tab-pane key="mcp" tab="MCP 运营平台数据工具集">
          <a-table :dataSource="mcpTools" rowKey="name" size="small" :pagination="false">
            <a-table-column title="MCP Tool 名称" dataIndex="name"><template #default="{ text }"><code class="mono">{{ text }}</code></template></a-table-column>
            <a-table-column title="能力说明" dataIndex="description" />
            <a-table-column title="测试调用" width="120">
              <template #default="{ record }"><a-button size="small" type="primary" @click="invokeMcp(record.name)">实时调用</a-button></template>
            </a-table-column>
          </a-table>
          <pre v-if="mcpOut" style="margin-top: 12px; background: #0f172a; color: #86efac; padding: 12px; border-radius: 8px; max-height: 280px; overflow: auto; font-size: 12px">{{ JSON.stringify(mcpOut, null, 2) }}</pre>
        </a-tab-pane>
      </a-tabs>
    </div>

    <!-- 异常重排弹窗 -->
    <a-modal v-model:open="replanOpen" title="触发异常重排（锁定已执行任务 · 局部修复优先 · 防死循环保护）" @ok="submitReplan">
      <a-form layout="vertical">
        <a-form-item label="异常来源">
          <a-select v-model:value="replanForm.event_type">
            <a-select-option value="人员缺勤">人员缺勤</a-select-option>
            <a-select-option value="工单逾期">工单逾期</a-select-option>
            <a-select-option value="车辆故障">车辆故障</a-select-option>
            <a-select-option value="极端天气变化">极端天气变化</a-select-option>
            <a-select-option value="定位异常">巡检定位异常</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="异常说明"><a-textarea v-model:value="replanForm.description" :rows="3" /></a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const activeTab = ref('workflow')
const wfLoading = ref(false)
const confirming = ref(false)
const wfForm = reactive({ order_type: '巡视', inspect_frequency: '日', inspect_cycle_count: 2, inspect_count: 1 })
const tasks = ref<any[]>([])
const activeTask = ref<any>(null)
const selectedPlanId = ref('A')

const replanOpen = ref(false)
const replanForm = reactive({ event_type: '人员缺勤', severity: 'high', description: '现场运维人员突发请假，触发局部优先重排' })

const diagDesc = ref('张江2#直流快充桩B枪满载输出降额至30kW，报功率模块82℃过温保护')
const agentOut = ref<any>(null)
const riskOut = ref<any>(null)
const mcpTools = ref<any[]>([])
const mcpOut = ref<any>(null)

function taskColor(s: string) {
  return ({ completed: 'green', waiting_confirmation: 'orange', running: 'blue', replanning: 'purple', failed: 'red' } as any)[s] || 'default'
}

async function loadTasks() {
  const { data } = await api.get('/ai/agent/tasks')
  tasks.value = data.items || []
}

async function inspectTask(id: string) {
  const { data } = await api.get(`/ai/agent/tasks/${id}`)
  activeTask.value = data
  selectedPlanId.value = data.scored_plans?.[0]?.plan_id || 'A'
}

async function createAndRunWorkflow() {
  wfLoading.value = true
  try {
    const { data: created } = await api.post('/ai/agent/tasks', wfForm)
    const { data: running } = await api.post(`/ai/agent/tasks/${created.task_id}/start?sync=true`)
    activeTask.value = running
    selectedPlanId.value = running.scored_plans?.[0]?.plan_id || 'A'
    message.success('LangGraph 编排已到达人工确认中断点，请比选 A/B/C 方案')
    await loadTasks()
  } finally {
    wfLoading.value = false
  }
}

async function confirmPlan(approved: boolean) {
  if (!activeTask.value) return
  confirming.value = true
  try {
    const { data } = await api.post(`/ai/agent/tasks/${activeTask.value.task_id}/confirm`, {
      approved,
      plan_id: selectedPlanId.value,
      adjustments: [],
    })
    activeTask.value = data.task
    message.success('人工确认恢复执行完成，已幂等下发工单')
    await loadTasks()
  } finally {
    confirming.value = false
  }
}

async function submitReplan() {
  if (!activeTask.value) return
  const { data } = await api.post(`/ai/agent/tasks/${activeTask.value.task_id}/replan`, replanForm)
  activeTask.value = data.task
  replanOpen.value = false
  message.warning('异常重排已生成修复方案并暂停等待人工确认')
  await loadTasks()
}

async function runQuickDiag() {
  const { data } = await api.post('/ai/fault/diagnose', { description: diagDesc.value, fault_level: '危急' })
  agentOut.value = data
}
async function runQuickSuggest() {
  const { data } = await api.post('/ai/maintenance/suggest', { diagnosis_summary: diagDesc.value })
  agentOut.value = data
}
async function runRiskCheck() {
  const { data } = await api.post('/ai/risk/check', { scope: 'all' })
  riskOut.value = data
}
async function invokeMcp(toolName: string) {
  const { data } = await api.post(`/ai/mcp/call?tool_name=${encodeURIComponent(toolName)}`, {})
  mcpOut.value = data
}

onMounted(async () => {
  await loadTasks()
  const { data } = await api.get('/ai/mcp/tools')
  mcpTools.value = data.tools || []
  if (tasks.value.length) await inspectTask(tasks.value[0].id)
})
</script>
