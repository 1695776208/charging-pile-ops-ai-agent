<template>
  <div class="page-card">
    <a-tabs v-model:activeKey="activeTab">
      <a-tab-pane key="team" tab="👷 运维团队与账号管理">
        <RolesUsersView embedded section="users" />
      </a-tab-pane>
      <a-tab-pane key="templates" tab="📋 巡检模板配置">
        <InspectionTemplatesView />
      </a-tab-pane>
      <a-tab-pane key="kb" tab="📚 运维知识库手册">
        <KnowledgeView embedded />
      </a-tab-pane>
      <a-tab-pane key="exams" tab="📝 员工技能考核">
        <ExamsManageView />
      </a-tab-pane>
      <a-tab-pane key="rules" tab="⚙️ 周期巡检与预警规则">
        <SystemMonitorView embedded section="rules" />
      </a-tab-pane>
      <a-tab-pane key="roles" tab="🔐 角色权限与操作日志">
        <RolesUsersView embedded section="roles" />
        <a-divider>系统操作日志</a-divider>
        <SystemMonitorView embedded section="logs" />
      </a-tab-pane>
    </a-tabs>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import RolesUsersView from './RolesUsersView.vue'
import InspectionTemplatesView from './InspectionTemplatesView.vue'
import KnowledgeView from './KnowledgeView.vue'
import ExamsManageView from './ExamsManageView.vue'
import SystemMonitorView from './SystemMonitorView.vue'

const route = useRoute()
const activeTab = ref(String(route.query.tab || 'team'))

watch(() => route.query.tab, (val) => {
  if (val) activeTab.value = String(val)
})
</script>
