<template>
  <div>
    <a-alert
      type="info"
      show-icon
      style="margin-bottom: 14px"
      message="热更新说明：这里为 5 类工单分别配置现场必检项、判定标准与异常必拍照规则；保存后，一线师傅在手机员工端 H5 点「去巡检」时将实时拉取最新检查单。"
    />

    <!-- 五类工单切换栏 -->
    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 16px">
      <a-radio-group v-model:value="activeType" button-style="solid" @change="syncEditing">
        <a-radio-button v-for="tpl in templates" :key="tpl.order_type" :value="tpl.order_type">
          {{ typeDisplay(tpl.order_type) }}（{{ tpl.items?.length || 0 }}项）
        </a-radio-button>
      </a-radio-group>
      <span style="font-size: 12px; color: #94a3b8">模板规则版本：{{ ruleVersion }}</span>
    </div>

    <template v-if="editing">
      <div style="background: #f8fafc; border: 1px solid #edf0f5; border-radius: 10px; padding: 14px 16px; margin-bottom: 14px">
        <a-row :gutter="12">
          <a-col :xs="24" :md="10">
            <div class="tpl-lbl">模板名称</div>
            <a-input v-model:value="editing.template_name" placeholder="请输入检查单名称" />
          </a-col>
          <a-col :xs="24" :md="14">
            <div class="tpl-lbl">适用场景与作业说明（同步显示在师傅手机端顶部）</div>
            <a-input v-model:value="editing.description" placeholder="说明该类型工单的适用场景与关注重点" />
          </a-col>
        </a-row>
      </div>

      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
        <strong style="font-size: 14px; color: #0f172a">
          「{{ editing.order_type }}」现场必检项清单（共 {{ editing.items.length }} 项）
        </strong>
        <a-space>
          <a-button @click="openItemModal()">＋ 新增检查项</a-button>
          <a-popconfirm title="确定将当前类型恢复为系统内置专业默认模板吗？" @confirm="resetDefault">
            <a-button>恢复默认项</a-button>
          </a-popconfirm>
          <a-button type="primary" :loading="saving" @click="saveTemplate">💾 保存并实时同步手机端</a-button>
        </a-space>
      </div>

      <a-table :dataSource="editing.items" :pagination="false" size="middle" rowKey="item_name" bordered>
        <a-table-column title="序号" width="60">
          <template #default="{ index }">{{ index + 1 }}</template>
        </a-table-column>
        <a-table-column title="检查分类" dataIndex="category" width="120">
          <template #default="{ text }"><a-tag color="blue">{{ text }}</a-tag></template>
        </a-table-column>
        <a-table-column title="检查项名称" dataIndex="item_name" width="210">
          <template #default="{ text }"><strong>{{ text }}</strong></template>
        </a-table-column>
        <a-table-column title="现场判定标准" dataIndex="check_standard" />
        <a-table-column title="异常必须拍照" width="120">
          <template #default="{ record }">
            <a-switch v-model:checked="record.require_photo" checked-children="必拍" un-checked-children="选拍" size="small" />
          </template>
        </a-table-column>
        <a-table-column title="操作" width="210">
          <template #default="{ record, index }">
            <a-space size="small">
              <a-button size="small" type="link" :disabled="index === 0" @click="moveItem(index, -1)">上移</a-button>
              <a-button size="small" type="link" :disabled="index === editing.items.length - 1" @click="moveItem(index, 1)">下移</a-button>
              <a-button size="small" type="link" @click="openItemModal(record, index)">编辑</a-button>
              <a-button size="small" type="link" danger @click="removeItem(index)">删除</a-button>
            </a-space>
          </template>
        </a-table-column>
      </a-table>
    </template>

    <!-- 新增 / 编辑单条检查项弹窗 -->
    <a-modal v-model:open="itemModal.open" :title="itemModal.editIdx >= 0 ? '编辑巡检检查项' : '新增巡检检查项'" @ok="confirmItem">
      <a-form layout="vertical">
        <a-row :gutter="12">
          <a-col :span="10">
            <a-form-item label="检查分类">
              <a-input v-model:value="itemModal.category" placeholder="如：枪头与枪线 / 液冷系统" />
            </a-form-item>
          </a-col>
          <a-col :span="14">
            <a-form-item label="检查项名称">
              <a-input v-model:value="itemModal.item_name" placeholder="如：充电枪头插针及温感检测" />
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="现场合格判定标准">
          <a-textarea v-model:value="itemModal.check_standard" :rows="3" placeholder="写明师傅在现场按什么标准判定为正常或异常，例如温度阈值、绝缘阻值等..." />
        </a-form-item>
        <a-form-item label="发现异常时是否要求师傅必传现场照片">
          <a-switch v-model:checked="itemModal.require_photo" checked-children="异常必拍" un-checked-children="选拍" />
        </a-form-item>
      </a-form>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { message } from 'ant-design-vue'
import api from '../api/client'

const templates = ref<any[]>([])
const activeType = ref('巡视')
const ruleVersion = ref('v1.0.0')
const editing = ref<any>(null)
const saving = ref(false)

const itemModal = reactive({
  open: false,
  editIdx: -1,
  category: '',
  item_name: '',
  check_standard: '',
  require_photo: true,
})

function typeDisplay(t: string) {
  return ({ 巡视: '半月日常巡视', 特巡: '高温/高峰特巡', 消缺: '故障消缺验收', 设备检查: '专项设备检查', 其他: '其他工单' } as any)[t] || t
}

function syncEditing() {
  const hit = templates.value.find((x) => x.order_type === activeType.value) || templates.value[0]
  if (hit) editing.value = JSON.parse(JSON.stringify(hit))
}

async function loadTemplates() {
  const { data } = await api.get('/admin/inspection-templates')
  templates.value = data.items || []
  ruleVersion.value = data.rule_version || 'v1.0.0'
  syncEditing()
}

function openItemModal(row?: any, idx = -1) {
  itemModal.editIdx = idx
  if (row) {
    itemModal.category = row.category
    itemModal.item_name = row.item_name
    itemModal.check_standard = row.check_standard
    itemModal.require_photo = !!row.require_photo
  } else {
    itemModal.category = '电气安全'
    itemModal.item_name = ''
    itemModal.check_standard = ''
    itemModal.require_photo = true
  }
  itemModal.open = true
}

function confirmItem() {
  if (!itemModal.item_name.trim()) return message.warning('请填写检查项名称')
  const entry = {
    category: itemModal.category.trim() || '通用检查',
    item_name: itemModal.item_name.trim(),
    check_standard: itemModal.check_standard.trim() || '符合现场安全与运维规范',
    require_photo: itemModal.require_photo,
  }
  if (itemModal.editIdx >= 0) {
    editing.value.items.splice(itemModal.editIdx, 1, entry)
  } else {
    editing.value.items.push(entry)
  }
  itemModal.open = false
}

function moveItem(idx: number, delta: number) {
  const target = idx + delta
  if (target < 0 || target >= editing.value.items.length) return
  const arr = editing.value.items
  ;[arr[idx], arr[target]] = [arr[target], arr[idx]]
}

function removeItem(idx: number) {
  if (editing.value.items.length <= 1) return message.warning('每个模板至少需保留 1 条检查项')
  editing.value.items.splice(idx, 1)
}

async function saveTemplate() {
  if (!editing.value) return
  saving.value = true
  try {
    const { data } = await api.put(`/admin/inspection-templates/${encodeURIComponent(editing.value.order_type)}`, {
      template_name: editing.value.template_name,
      description: editing.value.description,
      items: editing.value.items,
    })
    ruleVersion.value = data.rule_version
    message.success(`「${editing.value.order_type}」巡检模板已保存（版本 ${data.rule_version}），员工端实时生效！`)
    await loadTemplates()
  } finally {
    saving.value = false
  }
}

async function resetDefault() {
  if (!editing.value) return
  const { data } = await api.post(`/admin/inspection-templates/${encodeURIComponent(editing.value.order_type)}/reset`)
  ruleVersion.value = data.rule_version
  message.success(`已恢复「${editing.value.order_type}」专业默认检查清单`)
  await loadTemplates()
}

onMounted(loadTemplates)
</script>

<style scoped>
.tpl-lbl {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 5px;
}
</style>
