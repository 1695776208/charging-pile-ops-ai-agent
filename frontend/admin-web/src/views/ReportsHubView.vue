<template>
  <div>
    <div class="page-card" style="padding: 12px 20px 4px; margin-bottom: 14px">
      <a-tabs v-model:activeKey="activeTab">
        <a-tab-pane key="stats" tab="📊 运维统计分析看板" />
        <a-tab-pane key="reports" tab="📄 运营分析建议报告（含历史对比与飞书推送）" />
        <a-tab-pane key="ai_insights" tab="🤖 员工 AI 高频提问洞察" />
      </a-tabs>
    </div>
    <DashboardView v-if="activeTab === 'stats'" />
    <AIReportsView v-else-if="activeTab === 'reports'" />
    <AIInsightsView v-else />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import DashboardView from './DashboardView.vue'
import AIReportsView from './AIReportsView.vue'
import AIInsightsView from './AIInsightsView.vue'

const route = useRoute()
const activeTab = ref(String(route.query.tab || 'stats'))

watch(() => route.query.tab, (val) => {
  if (val) activeTab.value = String(val)
})
</script>
