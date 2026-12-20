<template>
  <div :class="embedded ? '' : 'page-card'">
    <div class="section-heading">
      <span class="section-heading-title">运维知识库管理</span>
      <a-space>
        <a-button @click="addOpen = true">＋ 手动录入</a-button>
        <a-button type="primary" @click="uploadOpen = true">⬆ 上传文档（PDF / Word / Excel / 图片）</a-button>
      </a-space>
    </div>

    <a-space wrap style="margin-bottom: 14px">
      <a-radio-group v-model:value="category" button-style="solid" size="small" @change="loadDocs">
        <a-radio-button value="">全部</a-radio-button>
        <a-radio-button value="故障案例库">故障案例库</a-radio-button>
        <a-radio-button value="设备手册">设备手册</a-radio-button>
        <a-radio-button value="SOP知识库">SOP知识库</a-radio-button>
        <a-radio-button value="运维制度">运维制度</a-radio-button>
      </a-radio-group>
      <a-input-search v-model:value="searchQuery" placeholder="输入关键词搜索故障处理经验..." style="width: 280px" @search="runSearch" allow-clear />
    </a-space>

    <a-alert v-if="searchHits.length" type="info" style="margin-bottom: 14px" closable @close="searchHits = []">
      <template #message>
        <div><strong>检索到 {{ searchHits.length }} 篇相关文档：</strong></div>
        <div v-for="h in searchHits" :key="h.id" style="margin-top: 6px; font-size: 13px">
          <a-tag color="blue">{{ h.category }}</a-tag>
          <a @click="openReader(h.id)"><strong>《{{ h.title }}》</strong></a> — {{ cleanText(h.snippet).slice(0, 110) }}
        </div>
      </template>
    </a-alert>

    <!-- 干净 4 列：去掉重算摘要和分片数 -->
    <a-table :dataSource="docs" :loading="loading" rowKey="id" size="middle">
      <a-table-column title="文档标题" dataIndex="title" width="280">
        <template #default="{ record }">
          <a style="font-weight: 600" @click="openReader(record.id)">{{ record.title }}</a>
        </template>
      </a-table-column>
      <a-table-column title="所属分类" dataIndex="category" width="120">
        <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
      </a-table-column>
      <a-table-column title="内容简介">
        <template #default="{ record }">
          <span style="color: #475569; font-size: 13px">{{ cleanText(record.summary).slice(0, 100) }}</span>
        </template>
      </a-table-column>
      <a-table-column title="操作" width="150">
        <template #default="{ record }">
          <a-space>
            <a-button size="small" type="link" @click="openReader(record.id)">查看全文</a-button>
            <a-popconfirm title="确定删除这篇知识文档吗？" @confirm="removeDoc(record.id)">
              <a-button size="small" type="link" danger>删除</a-button>
            </a-popconfirm>
          </a-space>
        </template>
      </a-table-column>
    </a-table>

    <!-- 查看全文抽屉 -->
    <a-drawer v-model:open="readerOpen" :title="activeDoc?.title || '文档详情'" width="620px">
      <template v-if="activeDoc">
        <div style="margin-bottom: 12px">
          <a-tag color="blue">{{ activeDoc.category }}</a-tag>
          <span style="font-size: 12px; color: #94a3b8; margin-left: 8px">更新时间：{{ activeDoc.created_at }}</span>
        </div>
        <div style="background: #f8fafc; border: 1px solid #edf0f5; border-radius: 8px; padding: 16px; line-height: 1.8; white-space: pre-wrap; font-size: 14px; color: #1e293b">
          {{ activeDoc.content_text }}
        </div>
      </template>
    </a-drawer>

    <a-modal v-model:open="addOpen" title="手动录入运维知识" @ok="submitAdd">
      <a-form layout="vertical">
        <a-form-item label="文档标题"><a-input v-model:value="addForm.title" placeholder="例如：液冷充电枪头防冻维护指南" /></a-form-item>
        <a-form-item label="所属分类">
          <a-select v-model:value="addForm.category">
            <a-select-option value="故障案例库">故障案例库</a-select-option>
            <a-select-option value="设备手册">设备手册</a-select-option>
            <a-select-option value="SOP知识库">SOP知识库</a-select-option>
            <a-select-option value="运维制度">运维制度</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="文档正文"><a-textarea v-model:value="addForm.content_text" :rows="6" placeholder="请输入故障现象、排查步骤或作业规范..." /></a-form-item>
      </a-form>
    </a-modal>

    <a-modal v-model:open="uploadOpen" title="上传文档自动入库" :footer="null">
      <a-form layout="vertical">
        <a-form-item label="选择文档分类">
          <a-select v-model:value="uploadCat">
            <a-select-option value="设备手册">设备手册</a-select-option>
            <a-select-option value="故障案例库">故障案例库</a-select-option>
            <a-select-option value="SOP知识库">SOP知识库</a-select-option>
            <a-select-option value="运维制度">运维制度</a-select-option>
          </a-select>
        </a-form-item>
        <a-form-item label="选择本地文件（支持 PDF / Word / Excel / PPT / 图片 / TXT）">
          <input type="file" @change="handleFileUpload" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const props = defineProps<{ embedded?: boolean }>()
void props
const loading = ref(false)
const category = ref('')
const searchQuery = ref('')
const docs = ref<any[]>([])
const searchHits = ref<any[]>([])

const readerOpen = ref(false)
const activeDoc = ref<any>(null)
const addOpen = ref(false)
const addForm = reactive({ title: '', category: 'SOP知识库', content_text: '' })
const uploadOpen = ref(false)
const uploadCat = ref('设备手册')

function cleanText(raw?: string) {
  return String(raw || '').replace(/[#*`|]/g, '').replace(/---+/g, ' ').replace(/\s+/g, ' ').trim()
}

async function loadDocs() {
  loading.value = true
  try {
    const { data } = await api.get('/ai/knowledge', { params: { category: category.value || undefined } })
    docs.value = data.items || []
  } finally {
    loading.value = false
  }
}

async function runSearch() {
  if (!searchQuery.value.trim()) {
    searchHits.value = []
    return
  }
  const { data } = await api.get('/ai/knowledge/search', { params: { query: searchQuery.value, category: category.value || undefined } })
  searchHits.value = data.hits || []
}

async function openReader(id: string) {
  const { data } = await api.get(`/ai/knowledge/${id}`)
  activeDoc.value = data
  readerOpen.value = true
}

async function submitAdd() {
  if (!addForm.title.trim() || !addForm.content_text.trim()) return message.warning('请填写标题和正文')
  await api.post('/ai/knowledge', addForm)
  message.success('知识文档已保存入库')
  addOpen.value = false
  addForm.title = ''
  addForm.content_text = ''
  loadDocs()
}

async function handleFileUpload(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  const fd = new FormData()
  fd.append('file', file)
  fd.append('category', uploadCat.value)
  await api.post('/ai/knowledge/upload', fd)
  message.success('文档上传并解析入库成功')
  uploadOpen.value = false
  loadDocs()
}

async function removeDoc(id: string) {
  await api.delete(`/ai/knowledge/${id}`)
  message.success('文档已删除')
  loadDocs()
}

onMounted(loadDocs)
</script>
