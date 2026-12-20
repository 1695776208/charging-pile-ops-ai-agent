<template>
  <div>
    <a-row :gutter="16" style="margin-bottom: 16px">
      <a-col :xs="12" :lg="6"><div class="kpi-tile"><div style="font-size: 24px; font-weight: 700">{{ summary.station_total }} 座</div><div style="font-size: 12px; color: #64748b; margin-top: 4px">管辖场站总数</div></div></a-col>
      <a-col :xs="12" :lg="6"><div class="kpi-tile"><div style="font-size: 24px; font-weight: 700">{{ summary.pile_total }} 台</div><div style="font-size: 12px; color: #64748b; margin-top: 4px">充电桩总数</div></div></a-col>
      <a-col :xs="12" :lg="6"><div class="kpi-tile"><div style="font-size: 24px; font-weight: 700; color: #2563eb">{{ summary.total_guns }} 把</div><div style="font-size: 12px; color: #64748b; margin-top: 4px">充电枪总数</div></div></a-col>
      <a-col :xs="12" :lg="6"><div class="kpi-tile"><div style="font-size: 24px; font-weight: 700; color: #16a34a">{{ summary.total_cameras }} 路</div><div style="font-size: 12px; color: #64748b; margin-top: 4px">站点监控摄像头</div></div></a-col>
    </a-row>

    <div class="page-card">
      <a-space wrap style="width: 100%; justify-content: space-between; margin-bottom: 14px">
        <a-space wrap>
          <a-radio-group v-model:value="activeTab" button-style="solid">
            <a-radio-button value="station">站点台账（点击看站台全景）</a-radio-button>
            <a-radio-button value="pile">充电桩台账</a-radio-button>
          </a-radio-group>
          <a-input-search v-model:value="keyword" placeholder="搜索站点名称/资产码/地址" style="width: 240px" @search="loadAssets" allow-clear />
        </a-space>
        <a-space>
          <a-button @click="openAddStation">＋ 新增站点</a-button>
          <a-button @click="openAddPile">＋ 新增充电桩</a-button>
          <a-button type="primary" :loading="exporting" @click="exportExcel">导出台账 Excel</a-button>
        </a-space>
      </a-space>

      <a-table v-if="activeTab === 'station'" :dataSource="stations" rowKey="id" :scroll="{ x: 1050 }">
        <a-table-column title="站点名称" width="230">
          <template #default="{ record }">
            <a style="font-weight: 600" @click="openPanorama(record.id)">{{ record.station_name }}</a>
            <div style="font-size: 12px; color: #64748b">{{ record.project_name }} · {{ record.terrain_type }}</div>
          </template>
        </a-table-column>
        <a-table-column title="详细地址" dataIndex="address" />
        <a-table-column title="桩 / 充电枪" width="130">
          <template #default="{ record }"><a-tag color="blue">{{ record.pile_count }} 桩 / {{ record.gun_count }} 枪</a-tag></template>
        </a-table-column>
        <a-table-column title="灭火器配置" width="160">
          <template #default="{ record }">
            <a-tag :color="record.extinguisher_status === '有' ? 'green' : 'red'">{{ record.extinguisher_status }}</a-tag>
            <span v-if="record.extinguisher_items?.length" style="font-size: 12px; color: #64748b">{{ record.extinguisher_items.length }} 瓶</span>
          </template>
        </a-table-column>
        <a-table-column title="监控摄像头" width="150">
          <template #default="{ record }">球机 {{ record.camera_dome_count }} / 枪机 {{ record.camera_bullet_count }}</template>
        </a-table-column>
        <a-table-column title="操作" fixed="right" width="235">
          <template #default="{ record }">
            <a-space size="small">
              <a-button size="small" type="primary" @click="openPanorama(record.id)">站台全景</a-button>
              <a-button size="small" @click="openEditStation(record)">编辑台账</a-button>
              <a-button size="small" @click="openNavModal(record)">导航</a-button>
            </a-space>
          </template>
        </a-table-column>
      </a-table>

      <a-table v-else :dataSource="piles" rowKey="id">
        <a-table-column title="资产码" dataIndex="asset_code" />
        <a-table-column title="充电桩名称" dataIndex="pile_name" />
        <a-table-column title="所属站点" dataIndex="station_name" />
        <a-table-column title="设备类型" dataIndex="pile_type" />
        <a-table-column title="功率(kW)" dataIndex="rated_power_kw" />
        <a-table-column title="充电枪数" dataIndex="gun_count"><template #default="{ text }"><a-tag color="blue">{{ text }} 枪</a-tag></template></a-table-column>
        <a-table-column title="运行状态" dataIndex="status">
          <template #default="{ text }">
            <a-tag :color="text === 'online' ? 'green' : (text === 'fault' ? 'red' : 'orange')">{{ pileStatusText(text) }}</a-tag>
          </template>
        </a-table-column>
      </a-table>
    </div>

    <!-- 新增站点弹窗 -->
    <a-modal v-model:open="addStationOpen" title="新增充电场站建档" width="560px" @ok="submitAddStation">
      <a-form layout="vertical">
        <a-form-item label="所属片区项目">
          <a-select v-model:value="newStation.project_id">
            <a-select-option v-for="p in projects" :key="p.id" :value="p.id">{{ p.project_name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-row :gutter="12">
          <a-col :span="14"><a-form-item label="站点名称"><a-input v-model:value="newStation.station_name" placeholder="如：浦东金桥液冷超充站" /></a-form-item></a-col>
          <a-col :span="10">
            <a-form-item label="场景地形">
              <a-select v-model:value="newStation.terrain_type">
                <a-select-option value="城区平地">城区平地</a-select-option>
                <a-select-option value="园区地下">园区地下</a-select-option>
                <a-select-option value="高速服务区">高速服务区</a-select-option>
                <a-select-option value="山区">山区</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>
        <a-form-item label="详细地址"><a-input v-model:value="newStation.address" placeholder="上海市浦东新区金桥路..." /></a-form-item>
        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="球机数量"><a-input-number v-model:value="newStation.camera_dome_count" :min="0" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="枪机数量"><a-input-number v-model:value="newStation.camera_bullet_count" :min="0" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8">
            <a-form-item label="配备灭火器">
              <a-select v-model:value="newStation.extinguisher_status">
                <a-select-option value="有">有</a-select-option>
                <a-select-option value="无">无</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>
      </a-form>
    </a-modal>

    <!-- 新增充电桩弹窗 -->
    <a-modal v-model:open="addPileOpen" title="新增充电桩设备建档" width="540px" @ok="submitAddPile">
      <a-form layout="vertical">
        <a-form-item label="所属场站">
          <a-select v-model:value="newPile.station_id">
            <a-select-option v-for="s in stations" :key="s.id" :value="s.id">{{ s.station_name }}</a-select-option>
          </a-select>
        </a-form-item>
        <a-row :gutter="12">
          <a-col :span="14"><a-form-item label="充电桩名称"><a-input v-model:value="newPile.pile_name" placeholder="如：张江5#液冷超充桩" /></a-form-item></a-col>
          <a-col :span="10">
            <a-form-item label="设备类型">
              <a-select v-model:value="newPile.pile_type">
                <a-select-option value="液冷超充桩">液冷超充桩</a-select-option>
                <a-select-option value="直流快充桩">直流快充桩</a-select-option>
                <a-select-option value="交流慢充桩">交流慢充桩</a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
        </a-row>
        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="额定功率(kW)"><a-input-number v-model:value="newPile.rated_power_kw" :min="7" :max="960" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="充电枪数"><a-input-number v-model:value="newPile.gun_count" :min="1" :max="8" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="设备厂家"><a-input v-model:value="newPile.manufacturer" /></a-form-item></a-col>
        </a-row>
      </a-form>
    </a-modal>

    <!-- 站台全景抽屉 -->
    <a-drawer v-model:open="panoOpen" :title="`${pano?.station?.station_name || '站台'} · 运营全景`" width="740px">
      <template v-if="pano">
        <a-descriptions bordered size="small" :column="2" style="margin-bottom: 16px">
          <a-descriptions-item label="所属项目">{{ pano.station.project_name }}</a-descriptions-item>
          <a-descriptions-item label="站点地址">{{ pano.station.address }}</a-descriptions-item>
          <a-descriptions-item label="驻点运维师傅" :span="2">
            <a-tag v-for="e in pano.engineers" :key="e.id" :color="e.shift_status === 'on_duty' ? 'green' : 'orange'">
              {{ e.real_name }} · {{ e.shift_status === 'on_duty' ? `在岗(在手${e.active_order_count}单)` : '请假中' }}
            </a-tag>
            <span v-if="!pano.engineers.length" style="color: #94a3b8">由片区机动运维班组覆盖</span>
          </a-descriptions-item>
        </a-descriptions>

        <div class="section-heading" style="margin-top: 8px"><span class="section-heading-title">充电桩实时状态格子</span></div>
        <div class="pile-grid" style="margin-bottom: 18px">
          <div v-for="p in pano.piles" :key="p.id" class="pile-cell" :class="p.status">
            <div style="display: flex; justify-content: space-between; align-items: center">
              <strong style="font-size: 13px">{{ p.asset_code }}</strong>
              <a-tag :color="p.status === 'online' ? 'green' : 'red'" style="margin: 0">{{ pileStatusText(p.status) }}</a-tag>
            </div>
            <div style="font-size: 12px; color: #475569; margin-top: 4px">{{ p.pile_type }} · {{ p.rated_power_kw }}kW</div>
            <div style="font-size: 11px; color: #64748b">充电枪 {{ p.gun_count }} 把</div>
          </div>
        </div>

        <div class="section-heading"><span class="section-heading-title">本站工单与师傅接单进度</span></div>
        <a-table :dataSource="pano.work_orders" :pagination="false" size="small" rowKey="id" style="margin-bottom: 16px">
          <a-table-column title="工单名称" dataIndex="order_name" />
          <a-table-column title="类型" dataIndex="order_type" width="80" />
          <a-table-column title="负责师傅" dataIndex="inspector_name" width="120">
            <template #default="{ text }"><a-tag :color="text === '未指派' ? 'purple' : 'blue'">{{ text }}</a-tag></template>
          </a-table-column>
          <a-table-column title="状态" dataIndex="status" width="90" />
        </a-table>
      </template>
    </a-drawer>

    <!-- 二期字段编辑抽屉 -->
    <a-drawer v-model:open="editOpen" title="编辑站点台账（充电枪 / 灭火器 / 摄像头）" width="580px">
      <a-form layout="vertical" v-if="editForm">
        <a-row :gutter="12">
          <a-col :span="14"><a-form-item label="站点名称"><a-input v-model:value="editForm.station_name" /></a-form-item></a-col>
          <a-col :span="10"><a-form-item label="充电枪数量"><a-input-number v-model:value="editForm.gun_count" :min="0" style="width: 100%" /></a-form-item></a-col>
        </a-row>
        <a-divider>灭火器台账（支持“无”及单瓶规格与生产日期）</a-divider>
        <a-form-item label="是否配备灭火器">
          <a-radio-group v-model:value="editForm.extinguisher_status">
            <a-radio value="有">有</a-radio>
            <a-radio value="无">无</a-radio>
          </a-radio-group>
        </a-form-item>
        <template v-if="editForm.extinguisher_status === '有'">
          <div v-for="(item, idx) in editForm.extinguisher_items" :key="idx" style="display: flex; gap: 8px; margin-bottom: 10px">
            <a-input v-model:value="item.spec" placeholder="规格 如 4kg干粉" style="flex: 2" />
            <a-input v-model:value="item.manufacture_date" type="date" style="flex: 1" />
            <a-button danger @click="editForm.extinguisher_items.splice(idx, 1)">删除</a-button>
          </div>
          <a-button type="dashed" block style="margin-bottom: 14px" @click="editForm.extinguisher_items.push({ code: '', spec: 'MFZ/ABC4 4kg干粉', manufacture_date: '2026-01-01' })">
            ＋ 添加单瓶灭火器
          </a-button>
        </template>

        <a-divider>监控摄像头配置</a-divider>
        <a-row :gutter="12">
          <a-col :span="8"><a-form-item label="球机数量"><a-input-number v-model:value="editForm.camera_dome_count" :min="0" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="枪机数量"><a-input-number v-model:value="editForm.camera_bullet_count" :min="0" style="width: 100%" /></a-form-item></a-col>
          <a-col :span="8"><a-form-item label="监控密码"><a-input-password v-model:value="editForm.camera_password" /></a-form-item></a-col>
        </a-row>
        <a-button type="primary" block @click="saveStationEdit">保存修改</a-button>
      </a-form>
    </a-drawer>

    <!-- 站点导航弹窗 -->
    <a-modal v-model:open="navOpen" title="站点路线导航与位置分享" :footer="null" width="500px">
      <template v-if="navData">
        <a-descriptions bordered size="small" :column="1">
          <a-descriptions-item label="目标站点">{{ navData.station_name }}</a-descriptions-item>
          <a-descriptions-item label="站点地址">{{ navData.address }}</a-descriptions-item>
          <a-descriptions-item label="预计里程 / 车程">{{ navData.estimated_road_km }} km / 约 {{ navData.estimated_drive_minutes }} 分钟</a-descriptions-item>
        </a-descriptions>
        <a-space style="margin-top: 14px" wrap>
          <a-button type="primary" :href="navData.amap_nav_url" target="_blank">高德地图导航</a-button>
          <a-button :href="navData.baidu_nav_url" target="_blank">百度地图导航</a-button>
          <a-button @click="copyShare">复制微信位置分享文案</a-button>
        </a-space>
      </template>
    </a-modal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { message } from 'ant-design-vue'
import api, { downloadBlob } from '../api/client'

const route = useRoute()
const activeTab = ref(String(route.query.tab || 'station'))
const keyword = ref('')
const exporting = ref(false)
const projects = ref<any[]>([])
const stations = ref<any[]>([])
const piles = ref<any[]>([])
const summary = ref({ station_total: 0, pile_total: 0, total_guns: 0, total_cameras: 0 })

const addStationOpen = ref(false)
const newStation = reactive({ project_id: '', station_name: '', address: '', terrain_type: '城区平地', camera_dome_count: 2, camera_bullet_count: 2, extinguisher_status: '有' })
const addPileOpen = ref(false)
const newPile = reactive({ station_id: '', pile_name: '', pile_type: '直流快充桩', rated_power_kw: 120, gun_count: 2, manufacturer: '华为数字能源' })

const panoOpen = ref(false)
const pano = ref<any>(null)
const editOpen = ref(false)
const editForm = ref<any>(null)
const navOpen = ref(false)
const navData = ref<any>(null)

watch(() => route.query.tab, (val) => {
  if (val) activeTab.value = String(val)
})

function pileStatusText(s: string) {
  return ({ online: '正常运行', fault: '故障告警', maintenance: '维护中', offline: '离线' } as any)[s] || s
}

async function loadAssets() {
  const { data } = await api.get('/admin/assets', { params: { keyword: keyword.value || undefined } })
  stations.value = data.stations || []
  piles.value = data.piles || []
  summary.value = data.summary || summary.value
}

function openAddStation() {
  newStation.project_id = projects.value[0]?.id || ''
  newStation.station_name = ''
  newStation.address = ''
  addStationOpen.value = true
}

async function submitAddStation() {
  if (!newStation.project_id || !newStation.station_name.trim()) return message.warning('请选择项目并填写站点名称')
  await api.post('/admin/stations', newStation)
  message.success('新站点已建档入库')
  addStationOpen.value = false
  loadAssets()
}

function openAddPile() {
  newPile.station_id = stations.value[0]?.id || ''
  newPile.pile_name = ''
  addPileOpen.value = true
}

async function submitAddPile() {
  if (!newPile.station_id || !newPile.pile_name.trim()) return message.warning('请选择场站并填写充电桩名称')
  await api.post('/admin/piles', newPile)
  message.success('新充电桩已建档并同步站点桩/枪统计')
  addPileOpen.value = false
  loadAssets()
}

async function openPanorama(stationId: string) {
  const { data } = await api.get(`/admin/stations/${stationId}/panorama`)
  pano.value = data
  panoOpen.value = true
}

function openEditStation(st: any) {
  editForm.value = JSON.parse(JSON.stringify(st))
  editOpen.value = true
}

async function saveStationEdit() {
  await api.put(`/admin/assets/stations/${editForm.value.id}`, {
    station_name: editForm.value.station_name,
    gun_count: editForm.value.gun_count,
    extinguisher_status: editForm.value.extinguisher_status,
    extinguisher_items: editForm.value.extinguisher_items,
    camera_dome_count: editForm.value.camera_dome_count,
    camera_bullet_count: editForm.value.camera_bullet_count,
    camera_password: editForm.value.camera_password,
  })
  message.success('站点台账已更新')
  editOpen.value = false
  loadAssets()
}

async function openNavModal(st: any) {
  const { data } = await api.get(`/integrations/navigation/${st.id}`)
  navData.value = data
  navOpen.value = true
}

async function copyShare() {
  const txt = `${navData.value.wechat_share_payload.title} - ${navData.value.wechat_share_payload.desc} (${navData.value.amap_nav_url})`
  await navigator.clipboard?.writeText(txt).catch(() => {})
  message.success('已复制分享文案，可直接转发微信好友')
}

async function exportExcel() {
  exporting.value = true
  try {
    await downloadBlob(`/admin/assets/export?keyword=${encodeURIComponent(keyword.value)}`, '站台与充电桩台账.xlsx')
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  const [pRes] = await Promise.all([api.get('/admin/projects'), loadAssets()])
  projects.value = pRes.data.items || []
})
</script>
