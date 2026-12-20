import { createRouter, createWebHistory } from 'vue-router'
import { message } from 'ant-design-vue'
import MainLayout from '../layout/MainLayout.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'Login', component: () => import('../views/LoginView.vue') },
    {
      path: '/',
      component: MainLayout,
      redirect: '/workbench',
      children: [
        { path: '/workbench', name: 'Workbench', component: () => import('../views/WorkbenchView.vue'), meta: { title: '工作台' } },
        { path: '/ai-schedule', name: 'AISchedule', component: () => import('../views/AIScheduleView.vue'), meta: { title: 'AI 一键派单', minScope: 'station' } },
        { path: '/work-orders', name: 'WorkOrders', component: () => import('../views/WorkOrdersView.vue'), meta: { title: '工单管理' } },
        { path: '/faults', name: 'Faults', component: () => import('../views/FaultsView.vue'), meta: { title: '故障管理' } },
        { path: '/assets', name: 'Assets', component: () => import('../views/AssetsView.vue'), meta: { title: '资产台账' } },
        { path: '/leaves', name: 'Leaves', component: () => import('../views/LeavesView.vue'), meta: { title: '请假审批' } },
        { path: '/reports-hub', name: 'ReportsHub', component: () => import('../views/ReportsHubView.vue'), meta: { title: '统计与报告', minScope: 'station' } },
        { path: '/system-hub', name: 'SystemHub', component: () => import('../views/SystemHubView.vue'), meta: { title: '系统与知识库', minScope: 'platform' } },
        { path: '/messages', name: 'Messages', component: () => import('../views/MessagesView.vue'), meta: { title: '消息中心' } },
        { path: '/ai-assistant', name: 'AIAssistant', component: () => import('../views/AIAssistantView.vue'), meta: { title: 'AI 运维问答' } },
        // Legacy compatibility redirects
        { path: '/dashboard', redirect: '/reports-hub?tab=stats' },
        { path: '/ai-reports', redirect: '/reports-hub?tab=reports' },
        { path: '/knowledge', redirect: '/system-hub?tab=kb' },
        { path: '/roles-users', redirect: '/system-hub?tab=team' },
        { path: '/system', redirect: '/system-hub?tab=rules' },
        { path: '/subtasks', redirect: '/work-orders' },
        { path: '/ai-agent', redirect: '/ai-schedule' },
      ],
    },
  ],
})

const scopeRank: Record<string, number> = { personal: 1, station: 2, project: 3, platform: 4 }

router.beforeEach((to, _from, next) => {
  const token = localStorage.getItem('ops_token')
  if (to.path !== '/login' && !token) {
    return next('/login')
  }
  const minScope = to.meta?.minScope as string | undefined
  if (minScope && token) {
    const user = JSON.parse(localStorage.getItem('ops_user') || 'null')
    const userRank = scopeRank[user?.data_scope || 'personal'] || 1
    if (userRank < (scopeRank[minScope] || 1)) {
      message.warning(minScope === 'platform' ? '仅平台管理员可访问系统与知识库管理' : '当前账号无权访问调度功能，请使用平台管理员账号')
      return next('/workbench')
    }
  }
  next()
})

export default router
