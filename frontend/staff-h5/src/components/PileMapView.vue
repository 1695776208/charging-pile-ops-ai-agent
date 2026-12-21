<template>
  <div class="map-wrap">
    <!-- 顶部浮动搜索栏 + 城市切换 + 状态筛选 -->
    <div class="map-top-overlay">
      <div class="map-search-bar">
        <span>🔍</span>
        <input
          v-model="searchKey"
          class="map-search-input"
          placeholder="搜索站点名称或充电桩资产码..."
          @keyup.enter="focusSearchHit"
        />
        <button class="btn sm ghost" @click="stationSheetOpen = true">场站目录({{ filteredStations.length }})</button>
      </div>
      <div class="map-chip-row">
        <span class="map-chip" :class="{ active: regionFilter === 'sh' }" @click="switchRegion('sh')">上海片区 ({{ shCount }}桩)</span>
        <span class="map-chip" :class="{ active: regionFilter === 'sz' }" @click="switchRegion('sz')">深圳片区 ({{ szCount }}桩)</span>
        <span class="map-chip" :class="{ active: statusFilter === '' }" @click="setStatusFilter('')">全部</span>
        <span class="map-chip ok" :class="{ active: statusFilter === 'online' }" @click="setStatusFilter('online')">● 正常({{ onlineCount }})</span>
        <span class="map-chip err" :class="{ active: statusFilter === 'fault' }" @click="setStatusFilter('fault')">● 故障({{ faultCount }})</span>
      </div>
    </div>

    <!-- 真实高德瓦片互动地图容器 -->
    <div ref="mapEl" class="leaflet-canvas"></div>

    <!-- 左上角图例（参考商业小程序设计） -->
    <div class="map-legend">
      <div class="lg-row"><span class="lg-dot" style="background: #16a34a"></span>正常</div>
      <div class="lg-row"><span class="lg-dot" style="background: #ef4444"></span>异常告警</div>
      <div class="lg-row"><span class="lg-dot" style="background: #f59e0b"></span>检修维护</div>
    </div>

    <!-- 右侧浮动操作按钮 -->
    <div class="map-right-tools">
      <button class="tool-btn" @click="toggleSatellite">{{ isSatellite ? '🗺️ 街道' : '🛰️ 卫星' }}</button>
      <button class="tool-btn" @click="focusMyStation">⚡ 本站</button>
      <button class="tool-btn" @click="locateMe">📍 定位</button>
      <button class="tool-btn" @click="loadMapData">🔄 刷新</button>
    </div>

    <!-- 充电桩实景详情浮层卡片（点击地图上任意桩点弹出） -->
    <div class="pile-detail-card" v-if="selectedPile">
      <div style="position: relative; margin-bottom: 10px">
        <img
          :src="(selectedPile.images && selectedPile.images[0]) || '/uploads/demo/pile_dc.svg'"
          class="pd-banner"
          alt="充电桩实景"
        />
        <span class="pd-status-pill" :style="{ background: statusColor(selectedPile.status) }">
          {{ statusText(selectedPile.status) }}
        </span>
        <button class="pd-close" @click="selectedPile = null">×</button>
      </div>

      <div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 8px">
        <div>
          <div class="pd-title">{{ selectedPile.pile_name }}</div>
          <div class="pd-sub">资产码：{{ selectedPile.pile_code }} ｜ {{ selectedPile.manufacturer }} {{ selectedPile.model_no }}</div>
        </div>
        <span v-if="selectedPile.is_my_station" class="tag green" style="margin: 0">我的驻点</span>
      </div>

      <div class="pd-addr">📍 {{ selectedPile.station_name }} · {{ selectedPile.station_address }}</div>

      <div v-if="routeInfo" class="pd-route-bar">
        🚗 {{ routeInfo.route_summary || `驾车约 ${routeInfo.estimated_road_km} km / ${routeInfo.estimated_drive_minutes} 分钟` }}
        <span v-if="routeInfo.data_source === 'amap_driving_live'" class="route-live-tag">高德实时</span>
      </div>

      <div class="pd-specs">
        <span class="spec-pill">{{ selectedPile.pile_type }}</span>
        <span class="spec-pill">⚡ {{ selectedPile.power_kw }} kW</span>
        <span class="spec-pill">🔌 {{ selectedPile.gun_count }} 把枪</span>
        <span class="spec-pill">🧯 灭火器:{{ selectedPile.extinguisher_status }}</span>
        <span class="spec-pill">📷 监控:{{ (selectedPile.camera_dome_count || 0) + (selectedPile.camera_bullet_count || 0) }}路</span>
      </div>

      <div class="pd-actions">
        <button class="btn" style="flex: 1" @click="navigateToPile(selectedPile)">🧭 高德导航</button>
        <button class="btn danger" style="flex: 1" @click="$emit('report-pile', selectedPile)">🚨 报修此桩</button>
        <button class="btn ghost" @click="$emit('view-station-orders', selectedPile.station_name)">看工单</button>
      </div>
    </div>

    <!-- 场站快捷定位抽屉 -->
    <div class="sheet-mask" v-if="stationSheetOpen" @click="stationSheetOpen = false">
      <div class="sheet-body" @click.stop>
        <div class="card-title">
          <span>📍 快速飞往目标场站（共 {{ filteredStations.length }} 座）</span>
          <button class="btn sm ghost" @click="stationSheetOpen = false">关闭</button>
        </div>
        <div
          v-for="st in filteredStations"
          :key="st.id"
          class="st-row"
          @click="flyToStation(st)"
        >
          <div style="flex: 1">
            <div style="font-weight: 700; font-size: 14px">
              {{ st.station_name }}
              <span v-if="st.is_my_station" class="tag green" style="margin-left: 6px">驻点</span>
            </div>
            <div style="font-size: 12px; color: #64748b; margin-top: 2px">{{ st.address }}</div>
          </div>
          <div style="text-align: right">
            <span class="tag">{{ st.pile_count }} 桩 / {{ st.gun_count }} 枪</span>
            <div style="font-size: 11px; color: #2563eb; margin-top: 3px">点击定位 ›</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import api from '../api'

const props = defineProps({
  user: { type: Object, default: null },
  focusPileId: { type: String, default: '' },
})
const emit = defineEmits(['notify', 'report-pile', 'view-station-orders'])

const mapEl = ref(null)
let map = null
let roadLayer = null
let satLayer = null
let satLabelsLayer = null
let markerLayer = null
let meMarker = null

const isSatellite = ref(false)
const searchKey = ref('')
const regionFilter = ref('sh')
const statusFilter = ref('')
const stationSheetOpen = ref(false)

const piles = ref([])
const stations = ref([])
const selectedPile = ref(null)
const routeInfo = ref(null)
const myCoords = ref(null)

const STATUS_COLOR = {
  online: '#16a34a',
  running: '#16a34a',
  fault: '#ef4444',
  maintenance: '#f59e0b',
  offline: '#f59e0b',
}
const STATUS_TEXT = {
  online: '正常运行',
  running: '正常运行',
  fault: '故障告警',
  maintenance: '检修维护',
  offline: '离线待检',
}

function statusColor(s) { return STATUS_COLOR[s] || '#64748b' }
function statusText(s) { return STATUS_TEXT[s] || s }

const shCount = computed(() => piles.value.filter((p) => (p.region || '').includes('上海')).length)
const szCount = computed(() => piles.value.filter((p) => (p.region || '').includes('深圳')).length)
const onlineCount = computed(() => regionPiles.value.filter((p) => p.status === 'online').length)
const faultCount = computed(() => regionPiles.value.filter((p) => p.status === 'fault').length)

const regionPiles = computed(() => {
  return piles.value.filter((p) => {
    if (regionFilter.value === 'sh') return (p.region || '').includes('上海')
    if (regionFilter.value === 'sz') return (p.region || '').includes('深圳')
    return true
  })
})

const filteredPiles = computed(() => {
  const kw = searchKey.value.trim().toLowerCase()
  return regionPiles.value.filter((p) => {
    if (statusFilter.value && p.status !== statusFilter.value) return false
    if (kw && !`${p.pile_code} ${p.pile_name} ${p.station_name}`.toLowerCase().includes(kw)) return false
    return true
  })
})

const filteredStations = computed(() => {
  return stations.value.filter((s) => {
    if (regionFilter.value === 'sh') return (s.region || '').includes('上海')
    if (regionFilter.value === 'sz') return (s.region || '').includes('深圳')
    return true
  })
})

function initMap() {
  if (!mapEl.value || map) return
  map = L.map(mapEl.value, {
    center: [31.2047, 121.5912],
    zoom: 12,
    zoomControl: false,
  })
  // 高德中文高清路网瓦片（国内免Key直连，清晰显示上海/深圳道路、桥梁、园区）
  roadLayer = L.tileLayer(
    'https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}',
    { subdomains: ['1', '2', '3', '4'], maxZoom: 18, attribution: '高德地图' }
  ).addTo(map)

  satLayer = L.tileLayer(
    'https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}',
    { subdomains: ['1', '2', '3', '4'], maxZoom: 18, attribution: '高德卫星' }
  )
  satLabelsLayer = L.tileLayer(
    'https://webst0{s}.is.autonavi.com/appmaptile?style=8&x={x}&y={y}&z={z}',
    { subdomains: ['1', '2', '3', '4'], maxZoom: 18 }
  )
  markerLayer = L.layerGroup().addTo(map)
}

function renderMarkers() {
  if (!map || !markerLayer) return
  markerLayer.clearLayers()
  filteredPiles.value.forEach((p) => {
    const color = statusColor(p.status)
    const isFault = p.status === 'fault'
    const shortTag = p.pile_code.replace('PILE-', '')
    const icon = L.divIcon({
      className: '',
      html: `<div class="pile-pin-wrap">
        <div class="pile-pin-label" style="background:${color}">${isFault ? '⚠ ' : '⚡ '}${shortTag}</div>
        <div class="pile-pin-dot ${isFault ? 'fault-pulse' : ''}" style="background:${color}"></div>
      </div>`,
      iconSize: [0, 0],
      iconAnchor: [0, 0],
    })
    const m = L.marker([Number(p.latitude), Number(p.longitude)], { icon })
    m.on('click', () => {
      selectedPile.value = p
      map.flyTo([Number(p.latitude), Number(p.longitude)], Math.max(map.getZoom(), 16), { duration: 0.45 })
    })
    m.addTo(markerLayer)
  })
}

function fitToCurrentRegion() {
  if (!map || !filteredPiles.value.length) return
  const coords = filteredPiles.value.map((p) => [Number(p.latitude), Number(p.longitude)])
  const bounds = L.latLngBounds(coords)
  map.fitBounds(bounds, { padding: [70, 50], maxZoom: 15 })
}

function switchRegion(r) {
  regionFilter.value = r
  selectedPile.value = null
  renderMarkers()
  fitToCurrentRegion()
}

function setStatusFilter(st) {
  statusFilter.value = st
  renderMarkers()
  if (filteredPiles.value.length) fitToCurrentRegion()
}

function focusSearchHit() {
  renderMarkers()
  if (filteredPiles.value.length) {
    const first = filteredPiles.value[0]
    selectedPile.value = first
    map?.flyTo([Number(first.latitude), Number(first.longitude)], 17, { duration: 0.5 })
  } else {
    emit('notify', '当前片区未检索到匹配的充电桩，可尝试切换上海/深圳片区')
  }
}

function flyToStation(st) {
  stationSheetOpen.value = false
  map?.flyTo([Number(st.latitude), Number(st.longitude)], 17, { duration: 0.55 })
  const firstPile = piles.value.find((p) => p.station_id === st.id)
  if (firstPile) selectedPile.value = firstPile
}

function focusMyStation() {
  const mine = stations.value.find((s) => s.is_my_station) || filteredStations.value[0]
  if (!mine) return
  regionFilter.value = (mine.region || '').includes('深圳') ? 'sz' : 'sh'
  renderMarkers()
  flyToStation(mine)
  emit('notify', `已聚焦至我的驻点：${mine.station_name}`)
}

function toggleSatellite() {
  if (!map) return
  isSatellite.value = !isSatellite.value
  if (isSatellite.value) {
    map.removeLayer(roadLayer)
    satLayer.addTo(map)
    satLabelsLayer.addTo(map)
  } else {
    map.removeLayer(satLayer)
    map.removeLayer(satLabelsLayer)
    roadLayer.addTo(map)
  }
}

function locateMe() {
  if (!navigator.geolocation) {
    focusMyStation()
    return
  }
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const { latitude, longitude } = pos.coords
      myCoords.value = { lat: latitude, lng: longitude }
      if (meMarker && map) map.removeLayer(meMarker)
      meMarker = L.circleMarker([latitude, longitude], {
        radius: 8,
        color: '#ffffff',
        weight: 3,
        fillColor: '#2563eb',
        fillOpacity: 1,
      }).addTo(map)
      map?.flyTo([latitude, longitude], 14, { duration: 0.5 })
      emit('notify', `已获取当前GPS定位：${latitude.toFixed(4)}, ${longitude.toFixed(4)}`)
    },
    () => {
      focusMyStation()
    },
    { timeout: 3500 }
  )
}

async function fetchRoutePreview(pile) {
  routeInfo.value = null
  if (!pile || !pile.station_id) return
  try {
    const params = myCoords.value ? { origin_lat: myCoords.value.lat, origin_lng: myCoords.value.lng } : {}
    const { data } = await api.get(`/integrations/navigation/${pile.station_id}`, { params })
    if (selectedPile.value && selectedPile.value.id === pile.id) {
      routeInfo.value = data
    }
  } catch {
    // ignore preview errors
  }
}

async function navigateToPile(pile) {
  try {
    const params = myCoords.value ? { origin_lat: myCoords.value.lat, origin_lng: myCoords.value.lng } : {}
    const { data } = await api.get(`/integrations/navigation/${pile.station_id}`, { params })
    routeInfo.value = data
    emit('notify', `高德路线规划：${data.route_summary || `${data.estimated_road_km} km / ${data.estimated_drive_minutes} 分钟`}`)
    window.open(data.amap_nav_url, '_blank')
  } catch {
    window.open(`https://uri.amap.com/marker?position=${pile.longitude},${pile.latitude}&name=${encodeURIComponent(pile.pile_name)}`, '_blank')
  }
}

async function loadMapData() {
  const { data } = await api.get('/assets/map-data', { params: { all_projects: true } })
  piles.value = data.items || []
  stations.value = data.stations || []
  // 默认优先切到当前登录师傅所在城市
  const mySt = stations.value.find((s) => s.is_my_station)
  if (mySt && (mySt.region || '').includes('深圳')) {
    regionFilter.value = 'sz'
  }
  renderMarkers()
  if (props.focusPileId) {
    focusByPileId(props.focusPileId)
  } else {
    fitToCurrentRegion()
  }
}

function focusByPileId(pid) {
  const found = piles.value.find((p) => p.id === pid)
  if (!found) return
  regionFilter.value = (found.region || '').includes('深圳') ? 'sz' : 'sh'
  renderMarkers()
  selectedPile.value = found
  map?.flyTo([Number(found.latitude), Number(found.longitude)], 17, { duration: 0.5 })
}

watch(() => selectedPile.value, (val) => {
  if (val) fetchRoutePreview(val)
  else routeInfo.value = null
})

watch(() => props.focusPileId, (val) => {
  if (val && piles.value.length) focusByPileId(val)
})

onMounted(async () => {
  initMap()
  await loadMapData()
})

onUnmounted(() => {
  if (map) {
    map.remove()
    map = null
  }
})
</script>

<style scoped>
.map-wrap {
  position: relative;
  width: 100%;
  height: calc(100vh - 62px);
  overflow: hidden;
  background: #e2e8f0;
}
.leaflet-canvas {
  width: 100%;
  height: 100%;
  z-index: 1;
}
.map-top-overlay {
  position: absolute;
  top: 10px;
  left: 10px;
  right: 10px;
  z-index: 410;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.map-search-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  background: rgba(255, 255, 255, 0.96);
  border-radius: 12px;
  padding: 6px 8px 6px 12px;
  box-shadow: 0 4px 14px rgba(15, 23, 42, 0.14);
}
.map-search-input {
  flex: 1;
  border: none;
  outline: none;
  font-size: 13px;
  background: transparent;
}
.map-chip-row {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  scrollbar-width: none;
}
.map-chip-row::-webkit-scrollbar { display: none; }
.map-chip {
  background: rgba(255, 255, 255, 0.95);
  color: #334155;
  font-size: 11.5px;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 99px;
  white-space: nowrap;
  box-shadow: 0 2px 6px rgba(15, 23, 42, 0.1);
  cursor: pointer;
}
.map-chip.active { background: #1677ff; color: #fff; }
.map-chip.ok.active { background: #16a34a; color: #fff; }
.map-chip.err.active { background: #ef4444; color: #fff; }
.map-legend {
  position: absolute;
  top: 100px;
  left: 10px;
  z-index: 410;
  background: rgba(255, 255, 255, 0.93);
  border-radius: 10px;
  padding: 8px 10px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.12);
  font-size: 11px;
  color: #334155;
}
.lg-row { display: flex; align-items: center; gap: 6px; margin: 3px 0; }
.lg-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.map-right-tools {
  position: absolute;
  top: 100px;
  right: 10px;
  z-index: 410;
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.tool-btn {
  border: none;
  background: rgba(255, 255, 255, 0.95);
  color: #1e293b;
  font-size: 11.5px;
  font-weight: 600;
  padding: 7px 10px;
  border-radius: 10px;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.14);
  cursor: pointer;
}
.pile-detail-card {
  position: absolute;
  bottom: 12px;
  left: 10px;
  right: 10px;
  z-index: 450;
  background: #ffffff;
  border-radius: 16px;
  padding: 12px;
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.24);
  border: 1px solid #e2e8f0;
}
.pd-banner {
  width: 100%;
  height: 115px;
  object-fit: cover;
  border-radius: 10px;
  display: block;
}
.pd-status-pill {
  position: absolute;
  top: 8px;
  left: 8px;
  color: #fff;
  font-size: 11px;
  font-weight: 700;
  padding: 3px 9px;
  border-radius: 99px;
}
.pd-close {
  position: absolute;
  top: 8px;
  right: 8px;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  border: none;
  background: rgba(15, 23, 42, 0.65);
  color: #fff;
  font-size: 16px;
  cursor: pointer;
}
.pd-title { font-size: 15px; font-weight: 700; color: #0f172a; }
.pd-sub { font-size: 11.5px; color: #64748b; margin-top: 2px; }
.pd-addr { font-size: 12px; color: #475569; margin: 6px 0 6px; }
.pd-route-bar {
  font-size: 11.5px;
  color: #0369a1;
  background: #f0f9ff;
  border: 1px solid #bae6fd;
  border-radius: 8px;
  padding: 5px 9px;
  margin-bottom: 8px;
  line-height: 1.45;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.route-live-tag {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  color: #fff;
  background: #0284c7;
  padding: 1px 6px;
  border-radius: 99px;
}
.pd-specs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.spec-pill {
  font-size: 11px;
  background: #f1f5f9;
  color: #334155;
  padding: 3px 8px;
  border-radius: 6px;
  font-weight: 600;
}
.pd-actions { display: flex; gap: 8px; }
.st-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 4px;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
}
</style>
