<template>
  <a-layout style="min-height: 100vh">
    <a-layout-sider
      v-model:collapsed="collapsed"
      :trigger="null"
      collapsible
      width="220"
      style="background: #1d2636"
    >
      <div class="brand-bar" @click="router.push('/workbench')">
        <div class="brand-icon">⚡</div>
        <span v-if="!collapsed" class="brand-name">充电桩运维平台</span>
      </div>

      <a-menu
        theme="dark"
        mode="inline"
        style="background: #1d2636; border-right: none"
        :selectedKeys="[activeMenuKey]"
        @click="onMenuClick"
      >
        <a-menu-item key="/workbench">
          <DashboardOutlined /><span>工作台</span>
        </a-menu-item>

        <a-menu-item key="/ai-schedule">
          <ThunderboltOutlined /><span>AI 一键派单</span>
        </a-menu-item>

        <a-menu-item key="/work-orders">
          <FileTextOutlined /><span>工单管理</span>
        </a-menu-item>

        <a-menu-item key="/faults">
          <WarningOutlined /><span>故障管理</span>
        </a-menu-item>

        <a-menu-item key="/assets">
          <DatabaseOutlined /><span>资产台账</span>
        </a-menu-item>

        <a-menu-item key="/leaves">
          <CalendarOutlined /><span>请假审批</span>
        </a-menu-item>

        <a-menu-item key="/reports-hub">
          <BarChartOutlined /><span>统计与报告</span>
        </a-menu-item>

        <a-menu-item v-if="isPlatformAdmin" key="/system-hub">
          <SettingOutlined /><span>系统与知识库</span>
        </a-menu-item>
      </a-menu>
    </a-layout-sider>

    <a-layout>
      <a-layout-header class="top-navbar">
        <div style="display: flex; align-items: center; gap: 14px">
          <MenuUnfoldOutlined v-if="collapsed" class="trigger-icon" @click="collapsed = false" />
          <MenuFoldOutlined v-else class="trigger-icon" @click="collapsed = true" />
          <a-breadcrumb>
            <a-breadcrumb-item><a @click="router.push('/workbench')">总控台</a></a-breadcrumb-item>
            <a-breadcrumb-item>{{ currentTitle }}</a-breadcrumb-item>
          </a-breadcrumb>
        </div>

        <div style="display: flex; align-items: center; gap: 14px">
          <a-button size="small" type="default" @click="openStaffH5">📱 打开员工端 H5 ({{ h5PortLabel }})</a-button>

          <span class="scope-pill">{{ scopeLabel }}</span>

          <a-tooltip title="消息中心">
            <button type="button" class="bell-btn" aria-label="打开消息中心" @click="router.push('/messages')">
              <a-badge :count="auth.unreadMessages" :offset="[2, -2]" size="small">
                <BellOutlined style="font-size: 18px; color: #475569" />
              </a-badge>
            </button>
          </a-tooltip>

          <a-dropdown placement="bottomRight">
            <div class="user-trigger">
              <a-avatar :size="30" style="background: #2563eb; font-size: 13px">
                {{ (auth.user?.real_name || '管').slice(0, 1) }}
              </a-avatar>
              <span style="font-size: 14px; color: #1e293b; font-weight: 500">
                {{ auth.user?.real_name || auth.user?.username }}
              </span>
            </div>
            <template #overlay>
              <a-menu>
                <a-menu-item disabled>
                  <div style="font-size: 12px; color: #64748b">
                    {{ auth.user?.role_name }} · {{ auth.user?.station_name || auth.user?.project_name || '全平台总控' }}
                  </div>
                </a-menu-item>
                <a-menu-divider />
                <a-menu-item @click="router.push('/messages')">消息中心 ({{ auth.unreadMessages }} 未读)</a-menu-item>
                <a-menu-item @click="openStaffH5">打开员工手机端 H5 ({{ h5PortLabel }})</a-menu-item>
                <a-menu-item danger @click="handleLogout">退出登录</a-menu-item>
              </a-menu>
            </template>
          </a-dropdown>
        </div>
      </a-layout-header>

      <a-layout-content style="padding: 16px 20px; overflow-y: auto">
        <a-alert
          v-if="!isPlatformAdmin"
          type="warning"
          show-icon
          style="margin-bottom: 14px"
          :message="`提示：当前 Web 后台为平台调度管理员总控中心；一线运维师傅请前往员工端 H5 (${staffH5Url}) 或微信小程序接单、签到与上报故障。`"
        >
          <template #action>
            <a-button size="small" type="primary" @click="openStaffH5">前往员工端</a-button>
          </template>
        </a-alert>
        <router-view />
      </a-layout-content>
    </a-layout>
    <AdminCopilotDrawer />
  </a-layout>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  BarChartOutlined,
  BellOutlined,
  CalendarOutlined,
  DashboardOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SettingOutlined,
  ThunderboltOutlined,
  WarningOutlined,
} from '@ant-design/icons-vue'
import { useAuthStore } from '../stores/auth'
import AdminCopilotDrawer from '../components/AdminCopilotDrawer.vue'
import { getStaffH5PortLabel, getStaffH5Url } from '../utils/h5Url'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const collapsed = ref(false)

const isPlatformAdmin = computed(() => auth.user?.data_scope === 'platform')

const scopeLabels: Record<string, string> = {
  platform: '平台总控权限',
  project: '片区项目权限',
  station: '站点级权限',
  personal: '一线员工',
}
const scopeLabel = computed(() => scopeLabels[auth.user?.data_scope || 'personal'] || '一线员工')
const currentTitle = computed(() => String(route.meta?.title || '工作台'))

const activeMenuKey = computed(() => {
  if (['/dashboard', '/ai-reports', '/reports-hub'].includes(route.path)) return '/reports-hub'
  if (['/knowledge', '/roles-users', '/system', '/system-hub'].includes(route.path)) return '/system-hub'
  return route.path
})

function onMenuClick({ key }: { key: string }) {
  router.push(String(key))
}

const staffH5Url = getStaffH5Url()
const h5PortLabel = getStaffH5PortLabel()

function openStaffH5() {
  window.open(staffH5Url, '_blank')
}

function handleLogout() {
  auth.logout()
  router.push('/login')
}

onMounted(() => {
  auth.refreshUnread()
})
</script>

<style scoped>
.brand-bar {
  height: 58px;
  display: flex;
  align-items: center;
  padding: 0 18px;
  gap: 10px;
  cursor: pointer;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}
.brand-icon {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: #2563eb;
  color: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  flex-shrink: 0;
}
.brand-name {
  color: #ffffff;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.5px;
  white-space: nowrap;
}
.top-navbar {
  background: #ffffff;
  height: 58px;
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid #edf0f5;
}
.trigger-icon {
  font-size: 18px;
  color: #475569;
  cursor: pointer;
}
.scope-pill {
  background: #eff6ff;
  color: #2563eb;
  border: 1px solid #bfdbfe;
  padding: 3px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  line-height: 20px;
}
.user-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}
.bell-btn {
  width: 36px;
  height: 36px;
  border: none;
  border-radius: 8px;
  background: transparent;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
.bell-btn:hover {
  background: #f1f5f9;
}
</style>
