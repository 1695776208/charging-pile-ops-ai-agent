<template>
  <div :class="embedded ? '' : 'page-card'">
    <div class="section-heading" style="flex-wrap: wrap; gap: 10px">
      <div class="kb-heading-left">
        <span class="section-heading-title">运维知识库管理</span>
        <span v-if="vectorStatus" class="kb-engine-summary">
          <DatabaseOutlined />
          <span>{{ vectorStatus.ok ? `Zilliz ${vectorStatus.row_count} 子块` : '本地 BM25 模式' }}</span>
          <span class="kb-dot" aria-hidden="true">·</span>
          <span>{{ vectorStatus.rerank_enabled ? 'BGE-Reranker 已就绪' : '仅召回模式' }}</span>
          <span v-if="vectorStatus.mineru_cloud_configured" class="kb-dot" aria-hidden="true">·</span>
          <span v-if="vectorStatus.mineru_cloud_configured">MinerU 云端解析</span>
        </span>
      </div>
      <a-space wrap>
        <a-button @click="openTasksDrawer">
          <template #icon><ClockCircleOutlined /></template>
          异步入库队列
          <a-badge v-if="activeTaskCount > 0" :count="activeTaskCount" style="margin-left: 6px" />
        </a-button>
        <a-button @click="addOpen = true">
          <template #icon><PlusOutlined /></template>
          手动录入
        </a-button>
        <a-button type="primary" @click="openUploadModal">
          <template #icon><CloudUploadOutlined /></template>
          批量异步上传
        </a-button>
      </a-space>
    </div>

    <!-- RAG V3 检索工作台 -->
    <div class="kb-search-panel">
      <div class="kb-search-row">
        <a-input-search
          v-model:value="searchQuery"
          placeholder="输入精确故障码（如 DC-E104）、口语现象或规范问题，体验 RAG V3 检索..."
          enter-button="智能检索"
          :loading="searching"
          allow-clear
          class="kb-search-input"
          @search="runSearch"
          @change="handleSearchInputChange"
        >
          <template #prefix><SearchOutlined style="color: #94a3b8" /></template>
        </a-input-search>
        <div class="kb-search-controls">
          <a-tooltip title="关闭后强制走完整双路混合+精排，便于对比快慢车道延迟">
            <label class="kb-switch-item">
              <a-switch v-model:checked="adaptiveRouting" size="small" />
              <span>自适应快车道</span>
            </label>
          </a-tooltip>
          <a-tooltip title="启用硅基流动 bge-reranker-v2-m3 交叉精排与 0.15 库外拒答门禁">
            <label class="kb-switch-item">
              <a-switch v-model:checked="useRerank" size="small" />
              <span>云端精排</span>
            </label>
          </a-tooltip>
          <a-tooltip title="默认仅检索 active 生效版本；开启后可验证旧版归档隔离对比">
            <label class="kb-switch-item">
              <a-switch v-model:checked="includeArchived" size="small" />
              <span>含已归档</span>
            </label>
          </a-tooltip>
        </div>
      </div>

      <div class="kb-preset-row">
        <span class="kb-preset-label">一键实测场景：</span>
        <button
          v-for="p in presetQueries"
          :key="p.label"
          type="button"
          class="kb-preset-chip"
          :class="{ active: searchQuery === p.query }"
          @click="runPreset(p.query)"
        >
          <span class="kb-preset-tag">{{ p.tag }}</span>
          <span>{{ p.label }}</span>
        </button>
      </div>

      <!-- 检索诊断结果区 -->
      <div v-if="hasSearched" class="kb-result-panel">
        <div class="kb-diag-bar">
          <div class="kb-diag-left">
            <span class="kb-route-pill" :class="routeBadgeClass">
              <ThunderboltOutlined v-if="searchMeta.routing_path === 'fast_exact_code'" />
              <SafetyCertificateOutlined v-else-if="searchMeta.routing_path === 'empty_refusal'" />
              <ExperimentOutlined v-else />
              <span>{{ routeLabel }}</span>
            </span>
            <span class="kb-metric">
              服务端检索 <strong class="kb-num">{{ searchMeta.elapsed_ms }} ms</strong>
            </span>
            <span class="kb-dot" aria-hidden="true">·</span>
            <span class="kb-metric">
              命中 <strong class="kb-num">{{ searchHits.length }}</strong> 条父块
            </span>
            <span class="kb-dot" aria-hidden="true">·</span>
            <span class="kb-metric mono">{{ searchMeta.retrieval_mode }}</span>
          </div>
          <a-button size="small" type="text" @click="clearSearch">清空检索结果</a-button>
        </div>

        <!-- 库外安全拒答状态 -->
        <div v-if="!searchHits.length && !searching" class="kb-refusal-box">
          <SafetyCertificateOutlined class="kb-refusal-icon" />
          <div>
            <div class="kb-refusal-title">已触发库外安全拒答（返回 0 条）</div>
            <div class="kb-refusal-desc">
              当前问题超出本平台自有光储充国标运维知识库范围（Cross-Encoder 精排分低于 0.15 安全门禁或无权限命中），系统已主动拦截，防止大模型编造错误处置步骤。
            </div>
          </div>
        </div>

        <!-- 命中父块明细 -->
        <div v-else class="kb-hit-list">
          <div v-for="(h, idx) in searchHits" :key="`${h.id}-${h.chunk_id}-${idx}`" class="kb-hit-item">
            <div class="kb-hit-head">
              <div class="kb-hit-title-wrap">
                <span class="kb-hit-rank">{{ idx + 1 }}</span>
                <a-tag color="blue" style="margin: 0">{{ h.category }}</a-tag>
                <a class="kb-hit-title" @click="openReader(h.id)">{{ h.title }}</a>
                <span v-if="h.version" class="kb-ver-pill">{{ h.version }}</span>
                <span v-if="h.status === 'archived'" class="kb-arch-pill">已归档</span>
              </div>
              <div class="kb-score-strip">
                <span class="kb-score-chip primary">综合 {{ formatScore(h.score) }}</span>
                <span v-if="h.bm25_score !== null && h.bm25_score !== undefined" class="kb-score-chip">
                  BM25 {{ Number(h.bm25_score).toFixed(2) }}
                </span>
                <span v-if="h.vector_score !== null && h.vector_score !== undefined" class="kb-score-chip">
                  向量 {{ Number(h.vector_score).toFixed(3) }}
                </span>
                <span v-if="h.rerank_score !== null && h.rerank_score !== undefined" class="kb-score-chip accent">
                  精排 {{ Number(h.rerank_score).toFixed(3) }}
                </span>
              </div>
            </div>
            <div v-if="h.section_path" class="kb-breadcrumb">
              <FileTextOutlined />
              <span>父块上下文路径：{{ h.section_path }}</span>
              <span class="kb-chunk-type">{{ h.chunk_type === 'table' ? '结构化表格父块（含表头注入）' : '章节父块' }}</span>
            </div>
            <div class="kb-hit-snippet">{{ cleanText(h.snippet).slice(0, 260) }}{{ cleanText(h.snippet).length > 260 ? '…' : '' }}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 分类筛选栏 -->
    <div class="kb-filter-bar">
      <a-radio-group v-model:value="category" button-style="solid" size="small" @change="loadDocs">
        <a-radio-button value="">全部 ({{ docs.length }})</a-radio-button>
        <a-radio-button value="故障案例库">故障案例库</a-radio-button>
        <a-radio-button value="设备手册">设备手册</a-radio-button>
        <a-radio-button value="SOP知识库">SOP知识库</a-radio-button>
        <a-radio-button value="运维制度">运维制度</a-radio-button>
      </a-radio-group>
      <a-button size="small" @click="refreshAll">
        <template #icon><SyncOutlined /></template>
        刷新索引状态
      </a-button>
    </div>

    <!-- 企业级知识库台账表格 -->
    <a-table :dataSource="docs" :loading="loading" rowKey="id" size="middle" :pagination="{ pageSize: 10 }">
      <a-table-column title="文档标题与版本" dataIndex="title" width="350">
        <template #default="{ record }">
          <div class="kb-doc-title-cell">
            <a class="kb-doc-link" @click="openReader(record.id)">{{ record.title }}</a>
            <div class="kb-doc-sub">
              <span class="mono">{{ record.doc_code }}</span>
              <span>·</span>
              <span>{{ record.version || 'v1.0' }}</span>
              <a-tag v-if="record.status === 'archived'" color="default" style="margin: 0; line-height: 18px">已归档</a-tag>
              <a-tag v-else color="success" style="margin: 0; line-height: 18px">生效中</a-tag>
            </div>
          </div>
        </template>
      </a-table-column>
      <a-table-column title="所属分类" dataIndex="category" width="115">
        <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
      </a-table-column>
      <a-table-column title="解析引擎与父子切块" width="210">
        <template #default="{ record }">
          <div class="kb-parser-cell">
            <a-tag :color="parserColor(record.parser_engine)" style="margin: 0">{{ parserLabel(record.parser_engine) }}</a-tag>
            <span class="kb-chunk-meta kb-num">
              {{ record.parent_chunk_count || 0 }} 父块 / {{ record.chunk_count || 0 }} 子块
            </span>
          </div>
        </template>
      </a-table-column>
      <a-table-column title="内容简介" :ellipsis="true">
        <template #default="{ record }">
          <span
            class="kb-summary-text"
            style="display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden"
          >{{ cleanText(record.summary).slice(0, 95) }}</span>
        </template>
      </a-table-column>
      <a-table-column title="操作" width="136">
        <template #default="{ record }">
          <a-space>
            <a-button size="small" type="link" @click="openReader(record.id)">查看全文</a-button>
            <a-popconfirm title="确定删除这篇知识文档吗？删除后将同步清理向量与 BM25 缓存。" @confirm="removeDoc(record.id)">
              <a-button size="small" type="link" danger>删除</a-button>
            </a-popconfirm>
          </a-space>
        </template>
      </a-table-column>
    </a-table>

    <!-- 查看全文抽屉 -->
    <a-drawer v-model:open="readerOpen" :title="activeDoc?.title || '文档详情'" width="680px">
      <template v-if="activeDoc">
        <div class="kb-drawer-meta">
          <a-tag color="blue">{{ activeDoc.category }}</a-tag>
          <span class="mono">{{ activeDoc.doc_code }}</span>
          <span>{{ activeDoc.version }}</span>
          <span>更新时间：{{ activeDoc.created_at }}</span>
        </div>
        <div class="kb-drawer-body">{{ activeDoc.content_text }}</div>
      </template>
    </a-drawer>

    <!-- 异步入库队列抽屉 -->
    <a-drawer v-model:open="tasksDrawerOpen" title="异步并发文档解析与向量化任务队列" width="640px">
      <div class="kb-pool-banner">
        <div class="kb-pool-metrics">
          <span class="kb-pool-pill">
            <ThunderboltOutlined />
            <span>并发 Worker 池：<strong>{{ poolStats.active_workers }} / {{ poolStats.max_concurrency }}</strong> 活跃</span>
          </span>
          <span class="kb-pool-pill muted">排队 {{ poolStats.pending_count }}</span>
          <span class="kb-pool-pill muted">HTTP 202 异步解耦 · 支持扩展 Celery+Redis 分布式集群</span>
        </div>
        <a-button size="small" @click="loadIngestTasks">
          <template #icon><SyncOutlined :spin="activeTaskCount > 0" /></template>
          刷新
        </a-button>
      </div>
      <a-empty v-if="!ingestTasks.length" description="暂无异步上传记录，点击右上角「批量异步上传」即可体验多文件并发解析" />
      <div v-else class="kb-task-list">
        <div v-for="t in ingestTasks" :key="t.task_id" class="kb-task-card">
          <div class="kb-task-head">
            <div class="kb-task-title-row">
              <strong>{{ t.title }}</strong>
              <span v-if="t.batch_id" class="kb-batch-pill">{{ t.batch_id }}</span>
              <span v-if="t.worker_slot" class="kb-worker-pill">{{ t.worker_slot }}</span>
            </div>
            <a-tag :color="taskStatusColor(t.status)" style="margin: 0">{{ taskStatusLabel(t.status) }}</a-tag>
          </div>
          <div class="kb-stage-stepper">
            <span v-for="(st, si) in pipelineStages" :key="st.key" class="kb-stage-node" :class="stageNodeClass(t.status, si)">
              {{ st.label }}
            </span>
          </div>
          <div class="kb-task-stage">{{ t.stage_message }}</div>
          <a-progress
            :percent="t.progress"
            size="small"
            :status="t.status === 'failed' ? 'exception' : t.progress >= 100 ? 'success' : 'active'"
          />
          <div class="kb-task-foot">
            <span class="mono">{{ t.filename }}</span>
            <span v-if="t.file_size_kb" class="kb-num">{{ t.file_size_kb }} KB</span>
            <span v-if="t.parser_engine">{{ parserLabel(t.parser_engine) }}</span>
            <span v-if="t.chunk_count" class="kb-num">{{ t.parent_chunk_count }} 父 / {{ t.chunk_count }} 子块</span>
            <span v-if="t.table_count" class="kb-num">{{ t.table_count }} 表格</span>
            <span v-if="t.elapsed_ms !== null && t.elapsed_ms !== undefined" class="kb-num">耗时 {{ formatElapsed(t.elapsed_ms) }}</span>
          </div>
        </div>
      </div>
    </a-drawer>

    <!-- 手动录入弹窗 -->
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
        <a-form-item label="文档正文"><a-textarea v-model:value="addForm.content_text" :rows="6" placeholder="支持 Markdown 标题与表格，保存后自动父子切块并同步向量库..." /></a-form-item>
      </a-form>
    </a-modal>

    <!-- V3 批量并发异步上传与多 Worker 实时进度弹窗 -->
    <a-modal
      v-model:open="uploadOpen"
      title="批量并发异步入库（HTTP 202 + 多 Worker 并发池）"
      :footer="null"
      width="700px"
    >
      <div class="kb-arch-strip">
        <span><ThunderboltOutlined /> HTTP 202 秒级受理</span>
        <span>·</span>
        <span>并发 Worker 池 (上限 {{ poolStats.max_concurrency }})</span>
        <span>·</span>
        <span>MinerU 复杂表格还原</span>
        <span>·</span>
        <span>SHA-256 批内/库内双重幂等去重</span>
      </div>

      <div class="kb-upload-meta-row">
        <div class="kb-upload-field">
          <label>文档分类</label>
          <a-select v-model:value="uploadCat" :disabled="uploading" style="width: 100%">
            <a-select-option value="设备手册">设备手册</a-select-option>
            <a-select-option value="故障案例库">故障案例库</a-select-option>
            <a-select-option value="SOP知识库">SOP知识库</a-select-option>
            <a-select-option value="运维制度">运维制度</a-select-option>
          </a-select>
        </div>
        <div class="kb-upload-field">
          <label>权限可见范围</label>
          <a-select v-model:value="uploadScope" :disabled="uploading" style="width: 100%">
            <a-select-option value="all">全员可见（管理端 + 员工端 H5）</a-select-option>
            <a-select-option value="admin_only">仅运维管理端可见</a-select-option>
          </a-select>
        </div>
      </div>

      <!-- 拖拽多文件选择区 -->
      <div
        class="kb-dropzone"
        :class="{ dragging: isDragging, disabled: uploading }"
        @click="triggerFilePicker"
        @dragenter.prevent="onDragEnter"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="onDragLeave"
        @drop.prevent="onDropFiles"
      >
        <input
          ref="fileInputRef"
          type="file"
          multiple
          accept=".pdf,.doc,.docx,.xls,.xlsx,.md,.txt"
          style="display: none"
          @change="handleFileSelect"
        />
        <div class="kb-dropzone-icon">
          <CloudUploadOutlined />
        </div>
        <div class="kb-dropzone-title">点击选择或将多个 PDF / Word / Excel / Markdown 拖入此处</div>
        <div class="kb-dropzone-sub">
          支持单次批量上传最多 20 份文档 · 后台并发解析表格与向量化，不阻塞页面操作
        </div>
      </div>

      <!-- 待上传文件队列 -->
      <div v-if="stagedFiles.length" class="kb-staged-box">
        <div class="kb-staged-head">
          <span>
            待并发入库队列（<strong class="kb-num">{{ stagedFiles.length }}</strong> 份，共
            <strong class="kb-num">{{ formatBytes(totalStagedBytes) }}</strong>）
          </span>
          <a-button size="small" type="link" :disabled="uploading" @click="clearStagedFiles">清空队列</a-button>
        </div>
        <div class="kb-staged-list">
          <div v-for="(f, idx) in stagedFiles" :key="`${f.name}-${f.size}-${idx}`" class="kb-staged-item">
            <div class="kb-staged-left">
              <span class="kb-ext-pill" :class="extBadgeClass(f.name)">{{ fileExt(f.name) }}</span>
              <span class="kb-staged-name" :title="f.name">{{ f.name }}</span>
            </div>
            <div class="kb-staged-right">
              <span class="kb-num kb-staged-size">{{ formatBytes(f.size) }}</span>
              <button
                type="button"
                class="kb-remove-file"
                :disabled="uploading"
                title="移除文件"
                @click.stop="removeStagedFile(idx)"
              >
                ×
              </button>
            </div>
          </div>
        </div>
        <div class="kb-staged-actions">
          <a-button type="primary" size="large" block :loading="uploading" @click="submitBatchUpload">
            <template #icon><ThunderboltOutlined /></template>
            立即批量并发异步入库（{{ stagedFiles.length }} 份文档）
          </a-button>
        </div>
      </div>

      <!-- 实时多 Worker 并发流水线面板 -->
      <div v-if="batchTasks.length" class="kb-batch-monitor">
        <div class="kb-batch-summary">
          <div class="kb-batch-kpi">
            <span class="k">HTTP 202 受理</span>
            <strong class="v ok kb-num">{{ uploadAckMs ?? 0 }} ms</strong>
          </div>
          <div class="kb-batch-kpi">
            <span class="k">并发批次号</span>
            <strong class="v mono">{{ currentBatchId || '-' }}</strong>
          </div>
          <div class="kb-batch-kpi">
            <span class="k">活跃 Worker</span>
            <strong class="v blue kb-num">{{ poolStats.active_workers }} / {{ poolStats.max_concurrency }}</strong>
          </div>
          <div class="kb-batch-kpi">
            <span class="k">入库进度</span>
            <strong class="v kb-num">{{ batchDoneCount }} / {{ batchTasks.length }}</strong>
          </div>
        </div>

        <div class="kb-batch-list">
          <div v-for="t in batchTasks" :key="t.task_id" class="kb-upload-progress">
            <div class="kb-task-head">
              <div class="kb-task-title-row">
                <CheckCircleOutlined
                  v-if="t.status === 'active' || t.status === 'deduplicated'"
                  style="color: #16a34a"
                />
                <CloseCircleOutlined v-else-if="t.status === 'failed'" style="color: #dc2626" />
                <SyncOutlined v-else spin style="color: #2563eb" />
                <strong class="kb-task-name">{{ t.title }}</strong>
                <span v-if="t.worker_slot" class="kb-worker-pill">{{ t.worker_slot }}</span>
              </div>
              <a-tag :color="taskStatusColor(t.status)" style="margin: 0">
                {{ taskStatusLabel(t.status) }}
              </a-tag>
            </div>
            <div class="kb-stage-stepper">
              <span
                v-for="(st, si) in pipelineStages"
                :key="st.key"
                class="kb-stage-node"
                :class="stageNodeClass(t.status, si)"
              >
                {{ st.label }}
              </span>
            </div>
            <a-progress
              :percent="t.progress"
              size="small"
              :status="t.status === 'failed' ? 'exception' : t.progress >= 100 ? 'success' : 'active'"
            />
            <div class="kb-task-stage">{{ t.stage_message }}</div>
            <div class="kb-task-foot">
              <span v-if="t.file_size_kb" class="kb-num">{{ t.file_size_kb }} KB</span>
              <span v-if="t.parser_engine">{{ parserLabel(t.parser_engine) }}</span>
              <span v-if="t.chunk_count" class="kb-num">{{ t.parent_chunk_count }} 父 / {{ t.chunk_count }} 子块</span>
              <span v-if="t.table_count" class="kb-num">{{ t.table_count }} 表格</span>
              <span v-if="t.doc_code" class="mono">{{ t.doc_code }}</span>
              <span v-if="t.elapsed_ms !== null && t.elapsed_ms !== undefined" class="kb-num">
                {{ formatElapsed(t.elapsed_ms) }}
              </span>
            </div>
          </div>
        </div>

        <div class="kb-batch-footer-actions">
          <a-button @click="resetUploadSession">继续上传下一批</a-button>
          <a-button type="primary" ghost @click="minimizeToQueue">最小化至后台队列</a-button>
        </div>
      </div>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import {
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
  CloudUploadOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  PlusOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  SyncOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons-vue'
import api from '../api/client'

const props = defineProps<{ embedded?: boolean }>()
void props

const loading = ref(false)
const searching = ref(false)
const hasSearched = ref(false)
const category = ref('')
const searchQuery = ref('')
const adaptiveRouting = ref(true)
const useRerank = ref(true)
const includeArchived = ref(false)

const docs = ref<any[]>([])
const searchHits = ref<any[]>([])
const searchMeta = reactive({
  elapsed_ms: 0,
  retrieval_mode: '',
  routing_path: '',
})
const vectorStatus = ref<any>(null)

const readerOpen = ref(false)
const activeDoc = ref<any>(null)
const addOpen = ref(false)
const addForm = reactive({ title: '', category: 'SOP知识库', content_text: '' })

const uploadOpen = ref(false)
const uploadCat = ref('设备手册')
const uploadScope = ref('all')
const uploading = ref(false)
const isDragging = ref(false)
const stagedFiles = ref<File[]>([])
const uploadAckMs = ref<number | null>(null)
const currentBatchId = ref('')
const batchTasks = ref<any[]>([])
const fileInputRef = ref<HTMLInputElement | null>(null)

const tasksDrawerOpen = ref(false)
const ingestTasks = ref<any[]>([])
const poolStats = reactive({
  max_concurrency: 4,
  active_workers: 0,
  pending_count: 0,
})
let pollTimer: number | null = null

const pipelineStages = [
  { key: 'queued', label: '1.入队' },
  { key: 'parsing', label: '2.表格解析' },
  { key: 'chunking', label: '3.父子切块' },
  { key: 'indexing', label: '4.向量同步' },
  { key: 'active', label: '5.生效' },
]

const totalStagedBytes = computed(() => stagedFiles.value.reduce((acc, f) => acc + f.size, 0))
const batchDoneCount = computed(
  () => batchTasks.value.filter((t) => ['active', 'deduplicated', 'failed'].includes(t.status)).length
)

const presetQueries = [
  { tag: '快车道 4ms', label: '精确故障码 DC-E104', query: '直流桩报 DC-E104 怎么处理？' },
  { tag: '语义精排', label: '零术语口语提问', query: '大电池柜子冒黑烟了，我能不能先把门撬开拿灭火器喷一下？' },
  { tag: '库外拒答', label: '特斯拉 V4 陷阱题', query: '特斯拉 V4 超充桩北美 NACS 枪头和国内转接头通信协议怎么配置？' },
  { tag: '版本隔离', label: '现行巡检周期', query: '现行场站巡检周期和单人每日子任务上限是多少？' },
  { tag: 'RBAC 权限', label: '管理员采购底价', query: '40kW液冷充电功率模块年度集采协议底价多少元？' },
]

const activeTaskCount = computed(
  () => ingestTasks.value.filter((t) => ['queued', 'parsing', 'chunking', 'indexing'].includes(t.status)).length
)

const routeBadgeClass = computed(() => {
  if (searchMeta.routing_path === 'fast_exact_code') return 'fast'
  if (searchMeta.routing_path === 'empty_refusal') return 'refusal'
  return 'slow'
})

const routeLabel = computed(() => {
  switch (searchMeta.routing_path) {
    case 'fast_exact_code':
      return '自适应快车道 · 精确码内存直出'
    case 'slow_hybrid_rerank':
      return '慢车道 · 并发混合召回 + BGE 精排'
    case 'slow_hybrid_rrf':
      return '慢车道 · 并发 BM25 + Milvus RRF'
    case 'empty_refusal':
      return '安全门禁 · 库外拒答'
    default:
      return '内存 BM25 父块检索'
  }
})

function cleanText(raw?: string) {
  return String(raw || '')
    .replace(/&gt;/g, '>')
    .replace(/&lt;/g, '<')
    .replace(/&amp;/g, '&')
    .replace(/&nbsp;/g, ' ')
    .replace(/[#*`|]/g, '')
    .replace(/---+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function formatScore(val: unknown) {
  const n = Number(val)
  return Number.isFinite(n) ? n.toFixed(3) : '-'
}

function parserLabel(engine?: string) {
  const map: Record<string, string> = {
    mineru_cloud_v4: 'MinerU 云端 VLM',
    python_docx_structured: 'Word 表格还原',
    openpyxl_table_md: 'Excel 多表还原',
    pdfplumber_table_md: 'PDFPlumber 表格',
    native_markdown: 'Markdown 结构树',
  }
  return map[engine || ''] || engine || 'Markdown'
}

function parserColor(engine?: string) {
  if (engine === 'mineru_cloud_v4') return 'purple'
  if (engine === 'python_docx_structured') return 'geekblue'
  if (engine === 'openpyxl_table_md') return 'cyan'
  return 'default'
}

function taskStatusLabel(status?: string) {
  const map: Record<string, string> = {
    queued: '已入队',
    parsing: 'MinerU/表格解析中',
    chunking: '父子切块中',
    indexing: '同步向量库中',
    active: '入库已生效',
    deduplicated: 'SHA-256 幂等去重',
    failed: '入库失败',
  }
  return map[status || ''] || status || '处理中'
}

function taskStatusColor(status?: string) {
  if (status === 'active') return 'success'
  if (status === 'deduplicated') return 'cyan'
  if (status === 'failed') return 'error'
  return 'processing'
}

async function loadVectorStatus() {
  try {
    const { data } = await api.get('/ai/knowledge/vector-status')
    vectorStatus.value = data
  } catch {
    // ignore optional status banner error
  }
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

function formatElapsed(ms?: number | null) {
  if (ms === null || ms === undefined) return '-'
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(1)} s`
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function fileExt(name: string) {
  const seg = name.split('.').pop() || 'FILE'
  return seg.toUpperCase().slice(0, 5)
}

function extBadgeClass(name: string) {
  const ext = fileExt(name)
  if (ext === 'PDF') return 'pdf'
  if (ext === 'DOC' || ext === 'DOCX') return 'doc'
  if (ext === 'XLS' || ext === 'XLSX') return 'xls'
  return 'md'
}

function stageNodeClass(status: string, idx: number) {
  if (status === 'deduplicated' || status === 'active') return 'done'
  if (status === 'failed') return idx === 4 ? 'fail' : 'done'
  const order: Record<string, number> = { queued: 0, parsing: 1, chunking: 2, indexing: 3, active: 4 }
  const cur = order[status] ?? 0
  if (idx < cur) return 'done'
  if (idx === cur) return 'current'
  return 'pending'
}

async function loadIngestTasks() {
  try {
    const { data } = await api.get('/ai/knowledge/tasks', { params: { limit: 30 } })
    ingestTasks.value = data.items || []
    if (data.pool_stats) {
      poolStats.max_concurrency = data.pool_stats.max_concurrency ?? 4
      poolStats.active_workers = data.pool_stats.active_workers ?? 0
      poolStats.pending_count = data.pool_stats.pending_count ?? 0
    }
  } catch {
    // ignore
  }
}

async function refreshAll() {
  await Promise.all([loadDocs(), loadVectorStatus(), loadIngestTasks()])
}

function handleSearchInputChange() {
  if (!searchQuery.value.trim()) {
    clearSearch()
  }
}

function clearSearch() {
  searchQuery.value = ''
  searchHits.value = []
  hasSearched.value = false
}

async function runPreset(q: string) {
  searchQuery.value = q
  await runSearch()
}

async function runSearch() {
  const q = searchQuery.value.trim()
  if (!q) {
    clearSearch()
    return
  }
  searching.value = true
  const t0 = performance.now()
  try {
    const { data } = await api.get('/ai/knowledge/search', {
      params: {
        query: q,
        category: category.value || undefined,
        use_rerank: useRerank.value,
        adaptive_routing: adaptiveRouting.value,
        include_archived: includeArchived.value,
      },
    })
    searchHits.value = data.hits || []
    searchMeta.elapsed_ms = typeof data.elapsed_ms === 'number' ? data.elapsed_ms : Math.round(performance.now() - t0)
    searchMeta.retrieval_mode = data.retrieval_mode || 'empty_refusal'
    searchMeta.routing_path = data.routing_path || 'empty_refusal'
    hasSearched.value = true
  } finally {
    searching.value = false
  }
}

async function openReader(id: string) {
  const { data } = await api.get(`/ai/knowledge/${id}`)
  activeDoc.value = data
  readerOpen.value = true
}

async function submitAdd() {
  if (!addForm.title.trim() || !addForm.content_text.trim()) return message.warning('请填写标题和正文')
  const { data } = await api.post('/ai/knowledge', addForm)
  message.success(data.deduplicated ? '命中 SHA-256 去重，已复用现有知识文档' : '知识文档已保存入库并刷新索引')
  addOpen.value = false
  addForm.title = ''
  addForm.content_text = ''
  refreshAll()
}

function openUploadModal() {
  if (!activeTaskCount.value) {
    batchTasks.value = []
    currentBatchId.value = ''
    uploadAckMs.value = null
  }
  stagedFiles.value = []
  if (fileInputRef.value) fileInputRef.value.value = ''
  uploadOpen.value = true
}

function resetUploadSession() {
  stagedFiles.value = []
  batchTasks.value = []
  currentBatchId.value = ''
  uploadAckMs.value = null
  if (fileInputRef.value) fileInputRef.value.value = ''
}

function minimizeToQueue() {
  uploadOpen.value = false
  tasksDrawerOpen.value = true
  loadIngestTasks()
}

function openTasksDrawer() {
  tasksDrawerOpen.value = true
  loadIngestTasks()
}

function triggerFilePicker() {
  if (uploading.value) return
  fileInputRef.value?.click()
}

function appendFiles(fileList: FileList | File[]) {
  const incoming = Array.from(fileList || [])
  const existingKeys = new Set(stagedFiles.value.map((f) => `${f.name}::${f.size}`))
  for (const f of incoming) {
    if (stagedFiles.value.length >= 20) {
      message.warning('单次批量上传最多选择 20 份文件')
      break
    }
    const key = `${f.name}::${f.size}`
    if (!existingKeys.has(key)) {
      stagedFiles.value.push(f)
      existingKeys.add(key)
    }
  }
}

function handleFileSelect(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files?.length) {
    appendFiles(input.files)
  }
  input.value = ''
}

function onDragEnter() {
  if (!uploading.value) isDragging.value = true
}

function onDragOver() {
  if (!uploading.value) isDragging.value = true
}

function onDragLeave() {
  isDragging.value = false
}

function onDropFiles(e: DragEvent) {
  isDragging.value = false
  if (uploading.value) return
  if (e.dataTransfer?.files?.length) {
    appendFiles(e.dataTransfer.files)
  }
}

function removeStagedFile(idx: number) {
  stagedFiles.value.splice(idx, 1)
}

function clearStagedFiles() {
  stagedFiles.value = []
}

function stopPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function startBatchPolling(batchId: string) {
  stopPolling()
  pollTimer = window.setInterval(async () => {
    try {
      const { data } = await api.get('/ai/knowledge/tasks', { params: { limit: 40 } })
      const allItems = data.items || []
      ingestTasks.value = allItems
      if (data.pool_stats) {
        poolStats.max_concurrency = data.pool_stats.max_concurrency ?? 4
        poolStats.active_workers = data.pool_stats.active_workers ?? 0
        poolStats.pending_count = data.pool_stats.pending_count ?? 0
      }
      if (batchId) {
        const matched = allItems.filter((t: any) => t.batch_id === batchId)
        if (matched.length) {
          // Preserve initial display order by task_id
          const byId = new Map(matched.map((t: any) => [t.task_id, t]))
          batchTasks.value = batchTasks.value.map((prev) => byId.get(prev.task_id) || prev)
        }
      }
      const stillRunning = allItems.some((t: any) => ['queued', 'parsing', 'chunking', 'indexing'].includes(t.status))
      if (!stillRunning) {
        stopPolling()
        uploading.value = false
        const activeCnt = batchTasks.value.filter((t) => t.status === 'active').length
        const dedupCnt = batchTasks.value.filter((t) => t.status === 'deduplicated').length
        const failCnt = batchTasks.value.filter((t) => t.status === 'failed').length
        if (activeCnt > 0 || dedupCnt > 0) {
          message.success(
            `批量并发入库完成：新增生效 ${activeCnt} 份` +
              (dedupCnt ? `，SHA-256 幂等去重 ${dedupCnt} 份` : '') +
              (failCnt ? `，失败 ${failCnt} 份` : '')
          )
        } else if (failCnt > 0) {
          message.error(`批次入库失败 ${failCnt} 份，请查看任务详情`)
        }
        refreshAll()
      }
    } catch {
      stopPolling()
      uploading.value = false
    }
  }, 650)
}

async function submitBatchUpload() {
  if (!stagedFiles.value.length) return message.warning('请先选择或拖拽至少一个文件')
  uploading.value = true
  uploadAckMs.value = null
  const fd = new FormData()
  for (const f of stagedFiles.value) {
    fd.append('files', f)
  }
  fd.append('category', uploadCat.value)
  fd.append('dept_scope', uploadScope.value)
  const t0 = performance.now()
  try {
    const { data } = await api.post('/ai/knowledge/upload-batch-async', fd)
    uploadAckMs.value = typeof data.ack_ms === 'number' ? data.ack_ms : Math.round(performance.now() - t0)
    currentBatchId.value = data.batch_id || ''
    batchTasks.value = data.items || []
    if (data.pool_stats) {
      poolStats.max_concurrency = data.pool_stats.max_concurrency ?? 4
      poolStats.active_workers = data.pool_stats.active_workers ?? 0
      poolStats.pending_count = data.pool_stats.pending_count ?? 0
    }
    stagedFiles.value = []

    const hasRunning = batchTasks.value.some((t) => ['queued', 'parsing', 'chunking', 'indexing'].includes(t.status))
    if (!hasRunning) {
      uploading.value = false
      message.info(`秒级完成：命中 SHA-256 幂等去重 ${data.deduplicated_count || batchTasks.value.length} 份`)
      refreshAll()
      return
    }
    message.success(`HTTP 202 秒级受理（${uploadAckMs.value} ms）：${data.queued_count} 份已进入多 Worker 并发解析池`)
    startBatchPolling(currentBatchId.value)
  } catch {
    uploading.value = false
  }
}

async function removeDoc(id: string) {
  await api.delete(`/ai/knowledge/${id}`)
  message.success('文档已删除并同步清理缓存与向量索引')
  refreshAll()
}

onMounted(refreshAll)
onBeforeUnmount(stopPolling)
</script>

<style scoped>
.kb-heading-left {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.kb-engine-summary {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #475569;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 3px 10px;
  white-space: nowrap;
}

.kb-dot {
  color: #cbd5e1;
}

.kb-search-panel {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 16px;
}

.kb-search-row {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.kb-search-input {
  flex: 1;
  min-width: 300px;
}

.kb-search-controls {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.kb-switch-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: #334155;
  cursor: pointer;
  user-select: none;
}

.kb-preset-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 10px;
}

.kb-preset-label {
  font-size: 12px;
  color: #64748b;
  font-weight: 500;
}

.kb-preset-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: #ffffff;
  border: 1px solid #dbe2ea;
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 12px;
  color: #1e293b;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease, color 0.16s ease;
}

.kb-preset-chip:hover {
  border-color: #2563eb;
  color: #1d4ed8;
  background: #eff6ff;
}

.kb-preset-chip.active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.kb-preset-tag {
  font-size: 11px;
  color: #475569;
  background: #f1f5f9;
  border-radius: 4px;
  padding: 1px 5px;
  font-variant-numeric: tabular-nums;
}

.kb-result-panel {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid #e2e8f0;
}

.kb-diag-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.kb-diag-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12.5px;
  color: #334155;
}

.kb-route-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  border: 1px solid transparent;
}

.kb-route-pill.fast {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.kb-route-pill.slow {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.kb-route-pill.refusal {
  background: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.kb-num {
  font-variant-numeric: tabular-nums;
}

.kb-refusal-box {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  background: #fffbeb;
  border: 1px solid #fcd34d;
  border-radius: 8px;
  padding: 14px 16px;
}

.kb-refusal-icon {
  font-size: 20px;
  color: #d97706;
  margin-top: 2px;
}

.kb-refusal-title {
  font-size: 14px;
  font-weight: 600;
  color: #92400e;
}

.kb-refusal-desc {
  font-size: 13px;
  color: #78350f;
  margin-top: 4px;
  line-height: 1.6;
}

.kb-hit-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.kb-hit-item {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px 14px;
}

.kb-hit-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.kb-hit-title-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.kb-hit-rank {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #1e293b;
  color: #ffffff;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.kb-hit-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
}

.kb-ver-pill,
.kb-arch-pill {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.kb-ver-pill {
  background: #f1f5f9;
  color: #475569;
}

.kb-arch-pill {
  background: #fef2f2;
  color: #b91c1c;
}

.kb-score-strip {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.kb-score-chip {
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  padding: 2px 7px;
  border-radius: 5px;
  background: #f1f5f9;
  color: #334155;
}

.kb-score-chip.primary {
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}

.kb-score-chip.accent {
  background: #f5f3ff;
  color: #6d28d9;
  font-weight: 600;
}

.kb-breadcrumb {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 7px;
  font-size: 12px;
  color: #475569;
}

.kb-chunk-type {
  font-size: 11px;
  color: #0369a1;
  background: #f0f9ff;
  border: 1px solid #bae6fd;
  border-radius: 4px;
  padding: 0 6px;
}

.kb-hit-snippet {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.65;
  color: #334155;
  max-width: 78ch;
}

.kb-filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.kb-doc-title-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.kb-doc-link {
  font-weight: 600;
  color: #0f172a;
}

.kb-doc-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #64748b;
  white-space: nowrap;
}

.kb-parser-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
}

.kb-chunk-meta {
  font-size: 12px;
  color: #64748b;
}

.kb-summary-text {
  color: #475569;
  font-size: 13px;
  line-height: 1.55;
}

.kb-drawer-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 12px;
  font-size: 12.5px;
  color: #64748b;
}

.kb-drawer-body {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 16px;
  line-height: 1.75;
  white-space: pre-wrap;
  font-size: 13.5px;
  color: #1e293b;
}

.kb-task-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.kb-task-hint {
  font-size: 12.5px;
  color: #64748b;
}

.kb-task-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.kb-task-card,
.kb-upload-progress {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px 14px;
}

.kb-task-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.kb-task-stage {
  font-size: 12.5px;
  color: #475569;
  margin-bottom: 6px;
}

.kb-task-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #64748b;
  margin-top: 6px;
}

.kb-arch-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  background: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12px;
  color: #334155;
  font-weight: 500;
  margin-bottom: 14px;
}

.kb-upload-meta-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: 14px;
}

.kb-upload-field label {
  display: block;
  font-size: 12.5px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 5px;
}

.kb-dropzone {
  border: 1.5px dashed #94a3b8;
  border-radius: 10px;
  background: #f8fafc;
  padding: 26px 20px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease;
}

.kb-dropzone:hover:not(.disabled),
.kb-dropzone.dragging {
  border-color: #2563eb;
  background: #eff6ff;
}

.kb-dropzone.disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.kb-dropzone-icon {
  font-size: 32px;
  color: #2563eb;
  margin-bottom: 8px;
}

.kb-dropzone-title {
  font-size: 14px;
  font-weight: 600;
  color: #0f172a;
}

.kb-dropzone-sub {
  margin-top: 4px;
  font-size: 12px;
  color: #64748b;
}

.kb-staged-box {
  margin-top: 14px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 12px 14px;
}

.kb-staged-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12.5px;
  color: #334155;
  margin-bottom: 8px;
}

.kb-staged-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 190px;
  overflow-y: auto;
}

.kb-staged-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  padding: 7px 10px;
}

.kb-staged-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.kb-staged-name {
  font-size: 13px;
  font-weight: 500;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-staged-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.kb-staged-size {
  font-size: 12px;
  color: #64748b;
}

.kb-ext-pill {
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 4px;
  letter-spacing: 0.03em;
  flex-shrink: 0;
}

.kb-ext-pill.pdf {
  background: #fef2f2;
  color: #b91c1c;
  border: 1px solid #fecaca;
}

.kb-ext-pill.doc {
  background: #eff6ff;
  color: #1d4ed8;
  border: 1px solid #bfdbfe;
}

.kb-ext-pill.xls {
  background: #ecfdf5;
  color: #047857;
  border: 1px solid #a7f3d0;
}

.kb-ext-pill.md {
  background: #f5f3ff;
  color: #6d28d9;
  border: 1px solid #ddd6fe;
}

.kb-remove-file {
  border: none;
  background: transparent;
  color: #94a3b8;
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
  padding: 2px 4px;
  border-radius: 4px;
}

.kb-remove-file:hover:not(:disabled) {
  background: #fee2e2;
  color: #dc2626;
}

.kb-staged-actions {
  margin-top: 12px;
}

.kb-batch-monitor {
  margin-top: 14px;
}

.kb-batch-summary {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
  margin-bottom: 12px;
}

.kb-batch-kpi {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.kb-batch-kpi .k {
  font-size: 11px;
  color: #64748b;
}

.kb-batch-kpi .v {
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}

.kb-batch-kpi .v.ok {
  color: #047857;
}

.kb-batch-kpi .v.blue {
  color: #1d4ed8;
}

.kb-batch-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 330px;
  overflow-y: auto;
}

.kb-task-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-wrap: wrap;
}

.kb-task-name {
  font-size: 13px;
  color: #0f172a;
}

.kb-worker-pill {
  font-size: 11px;
  font-weight: 600;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  background: #eff6ff;
  color: #1d4ed8;
  border: 1px solid #bfdbfe;
  border-radius: 4px;
  padding: 0 6px;
}

.kb-batch-pill {
  font-size: 10.5px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  background: #f5f3ff;
  color: #6d28d9;
  border: 1px solid #ddd6fe;
  border-radius: 4px;
  padding: 0 6px;
}

.kb-stage-stepper {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}

.kb-stage-node {
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 4px;
  border: 1px solid #e2e8f0;
  background: #ffffff;
  color: #94a3b8;
}

.kb-stage-node.done {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
  font-weight: 600;
}

.kb-stage-node.current {
  background: #eff6ff;
  border-color: #93c5fd;
  color: #1d4ed8;
  font-weight: 600;
}

.kb-stage-node.fail {
  background: #fef2f2;
  border-color: #fecaca;
  color: #b91c1c;
  font-weight: 600;
}

.kb-batch-footer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}

.kb-pool-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 14px;
}

.kb-pool-metrics {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.kb-pool-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #1d4ed8;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 5px;
  padding: 2px 8px;
}

.kb-pool-pill.muted {
  color: #475569;
  background: #ffffff;
  border-color: #e2e8f0;
}
</style>
