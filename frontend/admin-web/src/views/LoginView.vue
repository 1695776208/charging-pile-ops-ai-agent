<template>
  <div class="login-page">
    <div class="login-container">
      <!-- 左侧：平台管理员专属登录 -->
      <div class="login-left">
        <div style="display: flex; align-items: center; gap: 10px; margin-bottom: 22px">
          <div style="width: 40px; height: 40px; border-radius: 10px; background: #2563eb; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 20px">⚡</div>
          <div>
            <h2 style="margin: 0; font-size: 20px; color: #0f172a">充电桩运维总控平台</h2>
            <div style="font-size: 12px; color: #64748b">平台调度管理员专属后台 · AI 一键派单</div>
          </div>
        </div>

        <a-alert
          type="info"
          show-icon
          style="margin-bottom: 18px"
          message="已自动填入默认平台管理员账号（admin / Admin@123），直接点击登录即可进入总控台"
        />

        <a-form :model="form" layout="vertical" @submit.prevent="onLogin">
          <a-form-item label="管理员账号">
            <a-input v-model:value="form.username" size="large" placeholder="默认账号 admin" @pressEnter="onLogin" />
          </a-form-item>
          <a-form-item label="登录密码">
            <a-input-password v-model:value="form.password" size="large" placeholder="默认密码 Admin@123" @pressEnter="onLogin" />
          </a-form-item>
          <a-button type="primary" size="large" block :loading="loading" @click="onLogin">登 录 总 控 台</a-button>
        </a-form>

        <div style="margin-top: 22px; padding-top: 16px; border-top: 1px solid #f1f5f9">
          <div style="font-size: 12px; color: #64748b; margin-bottom: 8px">一线运维师傅无需登录此电脑后台，请直接打开手机端：</div>
          <a-button block size="large" :href="staffH5Url" target="_blank">
            📱 打开员工手机端 H5 ({{ h5PortLabel }}) →
          </a-button>
        </div>
      </div>

      <!-- 右侧：清晰的两端分工与演示说明 -->
      <div class="login-right">
        <div style="font-size: 16px; font-weight: 700; color: #0f172a; margin-bottom: 6px">两终端极简协同架构</div>
        <div style="font-size: 12px; color: #64748b; margin-bottom: 16px">管活的在电脑端总控，干活的在手机端接单，权责清晰不混乱：</div>

        <div class="role-card primary-card">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
            <strong style="color: #1d4ed8; font-size: 14px">🖥️ 电脑端：平台调度管理员（admin）</strong>
            <a-tag color="blue">总控调度</a-tag>
          </div>
          <ul class="role-list">
            <li><b>工作台主动提醒：</b>每半月周期巡检到期提醒、高温/寒潮/高峰特巡预警、待派工单提醒</li>
            <li><b>AI 一键派单：</b>从待派单池或自由选择「半月巡/周巡/消缺/特巡」，一键生成 3 套排班方案并下发给 12 人运维团队</li>
            <li><b>闭环监管：</b>查看现场 GPS 签到与巡检照片、核查故障自动转待派消缺单、批假并一键改派未完成工单</li>
            <li><b>资产与知识库：</b>站点/充电桩台账建档、维护运维手册知识库、查看统计报表与运营简报</li>
          </ul>
        </div>

        <div class="role-card staff-card">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
            <strong style="color: #047857; font-size: 14px">📱 手机端：12 名一线运维师傅（员工端 H5 / 小程序）</strong>
            <a-tag color="green">接单干活</a-tag>
          </div>
          <div style="font-size: 12px; color: #475569; line-height: 1.7; margin-bottom: 8px">
            接收平台下发的工单 → 一键接单 / 退回 → 高德导航到站 → GPS 围栏签到 → 拍照录入巡检结果 → 现场上报故障 / 问 AI 排障助手 / 提请假申请。
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 6px">
            <a-tag color="cyan">李明 staff01 · 张江/液冷</a-tag>
            <a-tag color="cyan">陈刚 staff02 · 虹桥/储能</a-tag>
            <a-tag color="cyan">周磊 staff03 · 临港/消防</a-tag>
            <a-tag color="cyan">王浩 staff04 · 嘉定/高压</a-tag>
            <a-tag color="cyan">赵阳 staff05 · 徐汇/监控</a-tag>
            <a-tag color="cyan">刘峰 staff06 · 松江高速</a-tag>
            <a-tag color="blue">孙涛 staff07 · 机动全能</a-tag>
            <a-tag color="blue">吴杰 staff08 · 机动快修</a-tag>
            <a-tag color="blue">郑凯 staff09 · 嘉定巡检</a-tag>
            <a-tag color="orange">钱伟 staff10 · 调休中</a-tag>
            <a-tag color="geekblue">张伟 staff11 · 深圳南山</a-tag>
            <a-tag color="geekblue">林鹏 staff12 · 虎门高速</a-tag>
          </div>
          <div style="font-size: 11px; color: #94a3b8; margin-top: 8px">所有演示账号统一密码：Admin@123</div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import { useAuthStore } from '../stores/auth'

import { getStaffH5PortLabel, getStaffH5Url } from '../utils/h5Url'
const staffH5Url = getStaffH5Url()
const h5PortLabel = getStaffH5PortLabel()
const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const form = reactive({ username: 'admin', password: 'Admin@123' })

async function onLogin() {
  if (!form.username) return message.warning('请输入管理员账号')
  loading.value = true
  try {
    await auth.login(form.username, form.password)
    message.success(`欢迎回来，${auth.user?.real_name || auth.user?.username}`)
    router.push('/workbench')
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  background: linear-gradient(135deg, #f0f5ff 0%, #e6f4ff 50%, #f8fafc 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.login-container {
  width: 980px;
  max-width: 100%;
  background: #ffffff;
  border-radius: 16px;
  box-shadow: 0 20px 50px rgba(15, 23, 42, 0.1);
  display: grid;
  grid-template-columns: 390px 1fr;
  overflow: hidden;
  border: 1px solid #e2e8f0;
}
.login-left {
  padding: 34px 30px;
  border-right: 1px solid #f1f5f9;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
.login-right {
  padding: 26px 28px;
  background: #f8fafc;
}
.role-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 12px;
}
.primary-card {
  border-left: 4px solid #2563eb;
}
.staff-card {
  border-left: 4px solid #10b981;
  margin-bottom: 0;
}
.role-list {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 12.5px;
  color: #334155;
  line-height: 1.75;
}
@media (max-width: 820px) {
  .login-container { grid-template-columns: 1fr; }
  .login-left { border-right: none; border-bottom: 1px solid #f1f5f9; }
}
</style>
