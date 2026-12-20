<template>
  <div>
    <!-- Level 3: 专业巡检录入页（GPS打卡 + 6项标准清单 + 单项异常拍照 + 9图网格 + 异常就地报修） -->
    <template v-if="viewMode === 'inspect' && activeOrder && activeSubtask">
      <div class="sub-header">
        <button class="back-btn" @click="viewMode = 'detail'">‹ 返回工单</button>
        <strong style="font-size: 15px">现场巡检录入</strong>
      </div>

      <div class="card">
        <div style="display: flex; align-items: center; gap: 12px; background: #f0f7ff; padding: 12px; border-radius: 10px">
          <div class="circle-badge">{{ activeOrder.order_type }}</div>
          <div style="flex: 1">
            <div style="font-weight: 700; font-size: 14px">{{ activeSubtask.station_name }}（第 #{{ activeSubtask.sequence }} 项）</div>
            <div style="font-size: 12px; color: #475569; margin-top: 2px">{{ activeOrder.order_no }} · {{ activeOrder.order_name }}</div>
            <div style="font-size: 11.5px; color: #2563eb; margin-top: 3px">{{ checklistTemplateName }}</div>
            <div v-if="checklistDescription" style="font-size: 11px; color: #64748b; margin-top: 2px">{{ checklistDescription }}</div>
          </div>
        </div>
      </div>

      <!-- GPS 定位打卡 & 扫码 -->
      <div class="card">
        <div class="card-title">
          <span>📍 现场 GPS 定位打卡</span>
          <span v-if="gpsChecked" class="tag green">已签到</span>
        </div>
        <input v-model="inspForm.checkin_location" class="input" placeholder="点击下方定位打卡或手动填写位置" />
        <div style="display: flex; gap: 8px">
          <button class="btn" style="flex: 1" @click="doGpsCheckin">📍 GPS 围栏定位打卡</button>
          <button class="btn ghost" style="flex: 1" @click="mockScanPile">🔍 扫码核验桩资产码</button>
        </div>
      </div>

      <!-- 标准检查清单（正常 / 异常 / 不适用 + 异常自动展开描述与拍照） -->
      <div class="card">
        <div class="card-title">
          <span>📋 标准检查项（共 {{ inspForm.items.length }} 项）</span>
          <span class="tag" :class="abnormalCount > 0 ? 'red' : 'green'">异常 {{ abnormalCount }} 项</span>
        </div>
        <div v-for="(it, idx) in inspForm.items" :key="idx" class="check-row">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
            <strong style="font-size: 13.5px">{{ idx + 1 }}. {{ it.item_name }}</strong>
            <span style="display: flex; align-items: center; gap: 4px; flex-shrink: 0">
              <span v-if="it.require_photo" class="tag red" style="margin: 0">异常必拍</span>
              <span class="tag gray" style="margin: 0">{{ it.category }}</span>
            </span>
          </div>
          <div style="font-size: 11.5px; color: #64748b; margin: 4px 0 8px">标准：{{ it.check_standard }}</div>
          <div class="opt-row">
            <span class="opt-pill" :class="{ ok: it.check_result === '正常' }" @click="setCheckResult(it, '正常')">✓ 正常</span>
            <span class="opt-pill" :class="{ bad: it.check_result === '异常' }" @click="setCheckResult(it, '异常')">✕ 异常</span>
            <span class="opt-pill" :class="{ na: it.check_result === '不适用' }" @click="setCheckResult(it, '不适用')">不适用</span>
          </div>

          <div v-if="it.check_result === '异常'" class="abnormal-box">
            <input v-model="it.remark" class="input" style="margin-top: 0" placeholder="请填写具体异常现象（必填）" />
            <div style="font-size: 11.5px; color: #b91c1c; margin-bottom: 4px">
              异常部位现场照片 {{ it.require_photo ? '（必填）' : '（建议上传）' }}
            </div>
            <div class="img-grid">
              <div class="img-item" v-for="(img, i) in it.images" :key="i">
                <img :src="img" />
                <span class="img-del" @click="it.images.splice(i, 1)">×</span>
              </div>
              <label class="img-add-box">
                <span>+</span>
                <span style="font-size: 10px">拍照</span>
                <input type="file" accept="image/*" style="display: none" @change="(e) => uploadItemPhoto(e, it)" />
              </label>
            </div>
          </div>
        </div>
      </div>

      <!-- 整站/整桩现场照片（最多 9 张） -->
      <div class="card">
        <div class="card-title">
          <span>📷 现场留档照片（{{ inspForm.images.length }}/9）</span>
          <span style="font-size: 11px; color: #64748b">同步回传至平台后台</span>
        </div>
        <div class="img-grid">
          <div class="img-item" v-for="(img, i) in inspForm.images" :key="i">
            <img :src="img" />
            <span class="img-del" @click="inspForm.images.splice(i, 1)">×</span>
          </div>
          <label v-if="inspForm.images.length < 9" class="img-add-box">
            <span>+</span>
            <span style="font-size: 10px">添加照片</span>
            <input type="file" accept="image/*" style="display: none" @change="uploadWholePhoto" />
          </label>
        </div>
      </div>

      <!-- 巡检备注 + 异常就地转故障上报 -->
      <div class="card">
        <div class="card-title"><span>📝 巡检总结与备注（限200字）</span></div>
        <textarea
          v-model="inspForm.remark"
          class="textarea"
          rows="3"
          maxlength="200"
          placeholder="记录现场检查整体情况、处理结果或备件需求..."
        ></textarea>
        <div style="text-align: right; font-size: 11px; color: #94a3b8; margin-top: -6px">{{ inspForm.remark.length }} / 200</div>
      </div>

      <div class="card" v-if="abnormalCount > 0" style="background: #fffbeb; border-color: #fde68a">
        <div class="card-title" style="margin-bottom: 6px">
          <span>🚨 异常就地联动上报故障</span>
          <button class="btn sm" :class="autoReportFault ? 'warn' : 'ghost'" @click="autoReportFault = !autoReportFault">
            {{ autoReportFault ? '已开启联动' : '点击开启' }}
          </button>
        </div>
        <div v-if="autoReportFault">
          <div style="font-size: 12px; color: #92400e; margin-bottom: 8px">提交巡检后将自动把异常上报至平台管理员核查转消缺：</div>
          <div style="display: flex; gap: 8px">
            <span v-for="lv in ['一般', '严重', '危急']" :key="lv" class="opt-pill" :class="{ bad: autoFaultLevel === lv }" @click="autoFaultLevel = lv">{{ lv }}</span>
          </div>
        </div>
      </div>

      <div style="padding: 4px 12px 24px">
        <button class="btn green block" :disabled="submitting" @click="submitInspection">
          {{ submitting ? '提交归档中...' : '✅ 提交巡检记录并签退' }}
        </button>
      </div>
    </template>

    <!-- Level 2: 工单详情页（完整信息 + 接单/退回 + 子任务列表 + 历史留档记录） -->
    <template v-else-if="viewMode === 'detail' && activeOrder">
      <div class="sub-header">
        <button class="back-btn" @click="viewMode = 'list'">‹ 返回列表</button>
        <strong style="font-size: 15px">工单详情</strong>
      </div>

      <div class="card">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <span>
            <span class="tag">{{ activeOrder.order_type }}</span>
            <span class="tag" :class="activeOrder.time_status === '逾期' ? 'red' : (activeOrder.time_status === '紧急' ? 'orange' : 'green')">
              {{ activeOrder.time_status }}
            </span>
          </span>
          <span class="tag purple" style="margin: 0">{{ activeOrder.status }}</span>
        </div>
        <div style="font-size: 16px; font-weight: 700; margin-bottom: 6px">{{ activeOrder.order_name }}</div>
        <div class="meta-grid">
          <div><span class="ml">工单编号：</span>{{ activeOrder.order_no }}</div>
          <div><span class="ml">巡检频率：</span>{{ freqLabel(activeOrder.inspect_frequency) }}</div>
          <div><span class="ml">目标站点：</span>{{ activeOrder.station_name }}</div>
          <div><span class="ml">站点地址：</span>{{ activeOrder.station_address || '-' }}</div>
          <div><span class="ml">计划周期：</span>{{ activeOrder.inspect_start_date }} ~ {{ activeOrder.inspect_end_date }}</div>
          <div v-if="activeOrder.remark"><span class="ml">任务说明：</span>{{ activeOrder.remark }}</div>
          <div v-if="activeOrder.reject_reason" style="color: #dc2626"><span class="ml">退回原因：</span>{{ activeOrder.reject_reason }}</div>
        </div>
        <div style="display: flex; gap: 8px; margin-top: 12px">
          <button class="btn ghost sm" style="flex: 1" @click="openNav(activeOrder.station_id)">🧭 高德导航到站</button>
          <button class="btn ghost sm" style="flex: 1" @click="$emit('locate-station-map', activeOrder.station_id)">🗺️ 地图看站内桩</button>
        </div>
      </div>

      <!-- 接单 / 退回操作栏 -->
      <div v-if="activeOrder.status === '待接单'" style="display: flex; gap: 10px; margin: 0 12px 12px">
        <button class="btn block" style="flex: 2" @click="acceptOrder(activeOrder.id)">✅ 立即接单出发</button>
        <button class="btn danger block" style="flex: 1" @click="rejectOrder(activeOrder.id)">退回</button>
      </div>

      <!-- 子任务列表 -->
      <div class="card">
        <div class="card-title">
          <span>🔧 巡检作业清单（{{ activeOrder.subtasks?.length || 0 }} 项）</span>
          <span style="font-size: 12px; color: #2563eb">
            已完成 {{ (activeOrder.subtasks || []).filter((s) => s.status === '已完成').length }} / {{ (activeOrder.subtasks || []).length }}
          </span>
        </div>
        <div v-for="sub in activeOrder.subtasks || []" :key="sub.id" class="sub-item">
          <div class="sub-badge" :class="sub.status === '已完成' ? 'done' : (sub.status === '巡检中' ? 'ing' : '')">
            #{{ sub.sequence }}
          </div>
          <div style="flex: 1">
            <div style="font-weight: 700; font-size: 13.5px">{{ sub.station_name }}</div>
            <div style="font-size: 12px; color: #64748b; margin-top: 2px">
              计划日期：{{ sub.plan_date }} · <span :style="{ color: sub.status === '已完成' ? '#16a34a' : '#2563eb', fontWeight: 600 }">{{ sub.status }}</span>
            </div>
          </div>
          <button
            v-if="sub.status !== '已完成' && activeOrder.status === '待完成'"
            class="btn warn sm"
            @click="enterInspect(sub)"
          >
            去巡检
          </button>
          <span v-else-if="sub.status === '已完成'" class="tag green" style="margin: 0">已归档</span>
          <span v-else class="tag gray" style="margin: 0">请先接单</span>
        </div>
      </div>

      <!-- 现场巡检留档记录 -->
      <div class="card" v-if="activeOrder.inspections?.length">
        <div class="card-title"><span>📸 已提交巡检留档记录</span></div>
        <div v-for="rec in activeOrder.inspections" :key="rec.id" style="padding: 10px 0; border-bottom: 1px solid #f1f5f9">
          <div style="font-size: 12.5px"><b>签到位置：</b>{{ rec.checkin_location }}</div>
          <div style="font-size: 12.5px; margin-top: 4px">
            <b>异常项：</b><span class="tag" :class="rec.abnormal_count ? 'red' : 'green'">{{ rec.abnormal_count }} 处</span>
          </div>
          <div style="font-size: 12.5px; color: #475569; margin-top: 4px"><b>备注：</b>{{ rec.remark || '无' }}</div>
          <div class="img-grid" v-if="rec.images?.length">
            <div class="img-item" v-for="img in rec.images" :key="img"><img :src="img" /></div>
          </div>
        </div>
      </div>
    </template>

    <!-- Level 1: 我的工单列表 -->
    <template v-else>
      <div class="kpi-row">
        <div class="kpi-box" @click="statusFilter = ''"><div class="kpi-num">{{ summary.total }}</div><div class="kpi-label">全部</div></div>
        <div class="kpi-box" @click="statusFilter = '待接单'"><div class="kpi-num" style="color: #d97706">{{ countByStatus('待接单') }}</div><div class="kpi-label">待接单</div></div>
        <div class="kpi-box" @click="statusFilter = '待完成'"><div class="kpi-num" style="color: #2563eb">{{ countByStatus('待完成') }}</div><div class="kpi-label">巡检中</div></div>
        <div class="kpi-box" @click="statusFilter = '已完成'"><div class="kpi-num" style="color: #16a34a">{{ summary.completed }}</div><div class="kpi-label">已完成</div></div>
      </div>

      <div class="pill-row">
        <span v-for="st in ['', '待接单', '待完成', '已完成', '已退回']" :key="st" class="pill" :class="{ active: statusFilter === st }" @click="statusFilter = st">
          {{ st || '全部工单' }}
        </span>
      </div>

      <div class="card" style="padding: 10px; display: flex; gap: 8px; align-items: center">
        <input v-model="keyword" class="input" style="margin: 0; flex: 1" placeholder="搜索工单编号 / 名称 / 站点..." @keyup.enter="loadOrders" />
        <button class="btn ghost sm" @click="loadOrders">刷新</button>
      </div>

      <div v-if="!filteredOrders.length" class="card" style="text-align: center; color: #64748b; padding: 34px 16px">
        <div style="font-size: 28px; margin-bottom: 8px">📋</div>
        <div>暂无符合条件的工单</div>
        <div style="font-size: 12px; color: #94a3b8; margin-top: 6px">平台管理员在电脑端「AI 一键派单」下发后会实时同步到此</div>
      </div>

      <div class="card wo-card" v-for="o in filteredOrders" :key="o.id" @click="openDetail(o.id)">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <span>
            <span class="tag">{{ o.order_type }}</span>
            <span class="tag" :class="o.time_status === '逾期' ? 'red' : (o.time_status === '紧急' ? 'orange' : 'green')">{{ o.time_status }}</span>
          </span>
          <span class="tag" :class="o.status === '已完成' ? 'green' : (o.status === '待接单' ? 'orange' : 'purple')" style="margin: 0">{{ o.status }}</span>
        </div>
        <div style="font-weight: 700; font-size: 15px; color: #0f172a">{{ o.order_name }}</div>
        <div style="font-size: 12px; color: #64748b; margin: 4px 0">{{ o.order_no }} ｜ 📍 {{ o.station_name }}</div>
        <div style="font-size: 12px; color: #475569; margin-bottom: 8px">计划：{{ o.inspect_start_date }} ~ {{ o.inspect_end_date }}</div>

        <!-- 进度条 -->
        <div class="progress-wrap">
          <div class="progress-bar"><div class="progress-fill" :style="{ width: `${Math.round((o.subtask_completed / Math.max(1, o.subtask_total)) * 100)}%` }"></div></div>
          <span style="font-size: 11.5px; color: #64748b">{{ o.subtask_completed }}/{{ o.subtask_total }}</span>
        </div>

        <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 10px" @click.stop>
          <div style="display: flex; gap: 6px">
            <button v-if="o.status === '待接单'" class="btn sm" @click="acceptOrder(o.id)">立即接单</button>
            <button v-if="o.status === '待接单'" class="btn danger sm" @click="rejectOrder(o.id)">退回</button>
            <button v-if="o.status === '待完成'" class="btn green sm" @click="openDetail(o.id)">去签到巡检</button>
            <button class="btn ghost sm" @click="openNav(o.station_id)">🧭 导航</button>
          </div>
          <span style="font-size: 12px; color: #2563eb; font-weight: 600" @click="openDetail(o.id)">详情 ›</span>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import api from '../api'

const props = defineProps({
  initialKeyword: { type: String, default: '' },
  openOrderId: { type: String, default: '' },
})
const emit = defineEmits(['notify', 'locate-station-map', 'orders-updated'])

const viewMode = ref('list') // list | detail | inspect
const statusFilter = ref('')
const keyword = ref(props.initialKeyword || '')
const orders = ref([])
const summary = ref({ total: 0, pending: 0, completed: 0 })

const activeOrder = ref(null)
const activeSubtask = ref(null)
const checklistTemplateName = ref('光储充场站标准作业检查单')
const checklistDescription = ref('')
const gpsChecked = ref(false)
const submitting = ref(false)
const autoReportFault = ref(true)
const autoFaultLevel = ref('严重')

const inspForm = reactive({
  subtask_id: '',
  checkin_location: '',
  items: [],
  remark: '',
  images: [],
})

const filteredOrders = computed(() => {
  return orders.value.filter((o) => (!statusFilter.value || o.status === statusFilter.value))
})
const abnormalCount = computed(() => inspForm.items.filter((x) => x.check_result === '异常').length)

function countByStatus(s) { return orders.value.filter((o) => o.status === s).length }
function freqLabel(f) { return ({ 半月: '每半月一次', 周: '每周一次', 日: '按日/单次', 月: '每月一次' }[f] || f) }

async function loadOrders() {
  const { data } = await api.get('/work-orders', { params: { keyword: keyword.value || undefined } })
  orders.value = data.items || []
  summary.value = data.summary || summary.value
  emit('orders-updated', summary.value)
}

async function openDetail(id) {
  const { data } = await api.get(`/work-orders/${id}`)
  activeOrder.value = data
  viewMode.value = 'detail'
}

async function acceptOrder(id) {
  await api.post(`/work-orders/${id}/accept`)
  emit('notify', '接单成功！请前往站点进行 GPS 签到与巡检')
  await loadOrders()
  if (viewMode.value === 'detail' && activeOrder.value?.id === id) await openDetail(id)
}

async function rejectOrder(id) {
  const reason = window.prompt('请输入退回工单的原因：', '现场临时抢修任务冲突，申请平台改派')
  if (!reason) return
  await api.post(`/work-orders/${id}/reject`, { reason })
  emit('notify', '已退回工单并实时通知平台调度管理员')
  await loadOrders()
  if (viewMode.value === 'detail') await openDetail(id)
}

async function openNav(stationId) {
  const { data } = await api.get(`/integrations/navigation/${stationId}`)
  emit('notify', `高德导航就绪：${data.station_name}（约 ${data.estimated_road_km} km）`)
  window.open(data.amap_nav_url, '_blank')
}

async function enterInspect(sub) {
  activeSubtask.value = sub
  inspForm.subtask_id = sub.id
  inspForm.checkin_location = `${sub.station_name} 现场待打卡`
  inspForm.remark = ''
  inspForm.images = ['/uploads/demo/inspection_ok.svg']
  gpsChecked.value = sub.status === '巡检中'
  const { data } = await api.get('/inspections/checklist', { params: { subtask_id: sub.id } })
  checklistTemplateName.value = data.template_name || '标准巡检模板'
  checklistDescription.value = data.description || ''
  inspForm.items = (data.items || []).map((it) => ({
    ...it,
    check_result: '正常',
    remark: '',
    images: [],
  }))
  viewMode.value = 'inspect'
}

async function doGpsCheckin() {
  if (!activeSubtask.value) return
  const lat = activeOrder.value?.station_lat || 31.2047
  const lng = activeOrder.value?.station_lng || 121.5912
  const { data } = await api.post(`/subtasks/${activeSubtask.value.id}/start?lat=${lat}&lng=${lng}`)
  gpsChecked.value = true
  inspForm.checkin_location = `${activeSubtask.value.station_name} GPS打卡通过 (${data.checkin_time?.slice(11, 19)})`
  emit('notify', data.gps_warning || 'GPS 定位围栏校验通过，可以开始逐项巡检')
}

function mockScanPile() {
  emit('notify', `扫码核验成功：${activeSubtask.value?.station_name} 充电桩铭牌匹配通过`)
}

function setCheckResult(it, val) {
  it.check_result = val
  if (val !== '异常') {
    it.remark = ''
    it.images = []
  }
}

async function uploadFile(file) {
  const fd = new FormData()
  fd.append('file', file)
  fd.append('biz_type', 'inspection')
  const { data } = await api.post('/uploads', fd)
  return data.file_url
}

async function uploadItemPhoto(e, it) {
  const file = e.target.files?.[0]
  if (!file) return
  const url = await uploadFile(file)
  it.images.push(url)
  emit('notify', '异常项现场照片上传成功')
}

async function uploadWholePhoto(e) {
  const file = e.target.files?.[0]
  if (!file) return
  const url = await uploadFile(file)
  inspForm.images.push(url)
  emit('notify', '整桩现场照片上传成功')
}

async function submitInspection() {
  const badItems = inspForm.items.filter((x) => x.check_result === '异常')
  for (const b of badItems) {
    if (!b.remark.trim()) {
      return emit('notify', `请填写「${b.item_name}」的具体异常描述`)
    }
    if (b.require_photo && !(b.images && b.images.length)) {
      return emit('notify', `「${b.item_name}」为必拍项，发现异常请先上传现场照片`)
    }
  }
  submitting.value = true
  try {
    await api.post('/inspections', {
      subtask_id: inspForm.subtask_id,
      checkin_location: inspForm.checkin_location,
      items: inspForm.items.map((x) => ({
        category: x.category,
        item_name: x.item_name,
        check_result: x.check_result,
        remark: x.remark,
        images: x.images,
      })),
      remark: inspForm.remark || (badItems.length ? `巡检发现 ${badItems.length} 项异常` : '全站设备电气与消防巡检正常'),
      images: inspForm.images,
      complete_subtask: true,
    })

    if (badItems.length && autoReportFault.value && activeOrder.value) {
      const desc = badItems.map((b) => `${b.item_name}：${b.remark}`).join('；')
      await api.post('/faults/report', {
        project_id: activeOrder.value.project_id,
        station_id: activeSubtask.value.station_id,
        fault_level: autoFaultLevel.value,
        fault_category: badItems[0].category,
        description: `【巡检异常转报】${desc}`,
        images: inspForm.images.slice(0, 3),
        save_as_draft: false,
      })
      emit('notify', '巡检已提交归档，异常项已同步上报平台核查！')
    } else {
      emit('notify', '巡检记录与现场照片已提交并同步至平台后台！')
    }

    await loadOrders()
    await openDetail(activeOrder.value.id)
  } finally {
    submitting.value = false
  }
}

watch(() => props.initialKeyword, (val) => {
  keyword.value = val || ''
  viewMode.value = 'list'
  loadOrders()
})

watch(() => props.openOrderId, (val) => {
  if (val) openDetail(val)
})

onMounted(async () => {
  await loadOrders()
  if (props.openOrderId) await openDetail(props.openOrderId)
})
</script>

<style scoped>
.wo-card { cursor: pointer; }
.progress-wrap { display: flex; align-items: center; gap: 8px; }
.progress-bar { flex: 1; height: 6px; background: #e2e8f0; border-radius: 99px; overflow: hidden; }
.progress-fill { height: 100%; background: linear-gradient(90deg, #2563eb, #16a34a); border-radius: 99px; }
.meta-grid { font-size: 13px; color: #334155; line-height: 1.85; }
.meta-grid .ml { color: #64748b; }
.sub-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 0;
  border-bottom: 1px solid #f1f5f9;
}
.sub-badge {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  background: #2563eb;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.sub-badge.done { background: #16a34a; }
.sub-badge.ing { background: #f59e0b; }
.circle-badge {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: #1677ff;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.check-row { padding: 12px 0; border-bottom: 1px solid #f1f5f9; }
.opt-row { display: flex; gap: 8px; }
.opt-pill {
  padding: 5px 16px;
  border-radius: 8px;
  font-size: 12.5px;
  font-weight: 600;
  border: 1px solid #cbd5e1;
  color: #475569;
  background: #fff;
  cursor: pointer;
}
.opt-pill.ok { background: #16a34a; color: #fff; border-color: #16a34a; }
.opt-pill.bad { background: #ef4444; color: #fff; border-color: #ef4444; }
.opt-pill.na { background: #94a3b8; color: #fff; border-color: #94a3b8; }
.abnormal-box {
  margin-top: 10px;
  padding: 10px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 10px;
}
</style>
