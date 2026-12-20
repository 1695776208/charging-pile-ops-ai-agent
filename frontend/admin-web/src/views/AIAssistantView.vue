<template>
  <a-row :gutter="16">
    <!-- 左栏：故障智能诊断（纯中文卡片，无任何 JSON 黑框） -->
    <a-col :xs="24" :lg="12">
      <div class="page-card">
        <div class="section-heading">
          <span class="section-heading-title">故障智能根因诊断</span>
          <span class="section-heading-sub">自动检索设备手册与历史故障案例</span>
        </div>

        <a-form layout="vertical">
          <a-form-item label="快捷填入常见故障现象">
            <a-space wrap>
              <a-button size="small" @click="diagInput = '张江2#直流快充桩满载输出降功率至30kW，报功率模块82℃过温保护'">功率模块过温</a-button>
              <a-button size="small" @click="diagInput = '南山1#液冷超充桩启动充电前报直流母线绝缘阻抗偏低(85kΩ)'">液冷绝缘告警</a-button>
              <a-button size="small" @click="diagInput = '天府重卡直流桩握手阶段报BMS通信超时错误码E204'">BMS通信超时</a-button>
            </a-space>
          </a-form-item>
          <a-form-item label="故障现象描述">
            <a-textarea v-model:value="diagInput" :rows="3" placeholder="请输入现场看到的故障现象、告警代码或异常温度..." />
          </a-form-item>
          <a-button type="primary" :loading="diagLoading" @click="runDiagnose">开始智能诊断</a-button>
        </a-form>

        <template v-if="diagResult">
          <a-divider />
          <a-alert type="info" show-icon :message="diagResult.diagnosis_text" style="margin-bottom: 14px" />
          <div style="margin-bottom: 12px">
            <strong>最可能原因：</strong>
            <ul style="margin: 6px 0 0; padding-left: 20px; color: #334155">
              <li v-for="c in diagResult.root_causes" :key="c">{{ c }}</li>
            </ul>
          </div>
          <div style="margin-bottom: 12px">
            <strong>现场标准排查步骤：</strong>
            <ol style="margin: 6px 0 0; padding-left: 20px; color: #334155">
              <li v-for="s in diagResult.sop_steps" :key="s" style="margin-bottom: 4px">{{ s }}</li>
            </ol>
          </div>
          <div v-if="diagResult.rag_references?.length">
            <strong>参考运维文档：</strong>
            <div style="margin-top: 6px">
              <a-tag v-for="r in diagResult.rag_references" :key="r.id" color="blue" style="margin-bottom: 6px">《{{ r.title }}》</a-tag>
            </div>
          </div>
        </template>
      </div>
    </a-col>

    <!-- 右栏：运维知识问答助手 -->
    <a-col :xs="24" :lg="12">
      <div class="page-card">
        <div class="section-heading">
          <span class="section-heading-title">运维知识问答助手</span>
          <span class="section-heading-sub">直接用大白话提问，获取可执行操作指引</span>
        </div>

        <div class="chat-box">
          <div v-if="!chatList.length" style="color: #94a3b8; text-align: center; padding: 48px 16px">
            你可以直接问我：<br />
            「寒潮天气特巡需要重点检查哪几项？」<br />
            「灭火器压力表怎么看才算合格？」
          </div>
          <div v-for="(msg, idx) in chatList" :key="idx" class="chat-item" :class="msg.role">
            <div class="chat-bubble">{{ msg.text }}</div>
          </div>
        </div>

        <div style="display: flex; gap: 8px; margin-top: 12px">
          <a-input v-model:value="question" placeholder="输入你的运维问题..." @pressEnter="askQuestion" />
          <a-button type="primary" :loading="askLoading" @click="askQuestion">发送</a-button>
        </div>
      </div>
    </a-col>
  </a-row>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const diagInput = ref('张江2#直流快充桩满载输出降功率至30kW，报功率模块82℃过温保护')
const diagLoading = ref(false)
const diagResult = ref<any>(null)

const question = ref('')
const askLoading = ref(false)
const chatList = ref<{ role: 'user' | 'ai'; text: string }[]>([])

async function runDiagnose() {
  if (!diagInput.value.trim()) return message.warning('请先输入故障现象描述')
  diagLoading.value = true
  try {
    const { data } = await api.post('/ai/fault/diagnose', { description: diagInput.value, fault_level: '严重' })
    diagResult.value = data
  } finally {
    diagLoading.value = false
  }
}

async function askQuestion() {
  const q = question.value.trim()
  if (!q) return
  chatList.value.push({ role: 'user', text: q })
  question.value = ''
  askLoading.value = true
  try {
    const { data } = await api.post('/ai/assistant/ask', { question: q })
    chatList.value.push({ role: 'ai', text: data.answer })
  } finally {
    askLoading.value = false
  }
}
</script>

<style scoped>
.chat-box {
  height: 360px;
  overflow-y: auto;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px;
}
.chat-item {
  display: flex;
  margin-bottom: 12px;
}
.chat-item.user { justify-content: flex-end; }
.chat-item.ai { justify-content: flex-start; }
.chat-bubble {
  max-width: 82%;
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
}
.chat-item.user .chat-bubble {
  background: #2563eb;
  color: #ffffff;
}
.chat-item.ai .chat-bubble {
  background: #ffffff;
  color: #1e293b;
  border: 1px solid #e2e8f0;
}
</style>
