from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
CN_TZ = timezone(timedelta(hours=8))

# 常见城市高德行政区划代码 + 默认经纬度
REGION_CITY_MAP: dict[str, tuple[str, float, float]] = {
    "上海": ("310000", 31.2304, 121.4737),
    "张江": ("310115", 31.2047, 121.5912),
    "虹桥": ("310112", 31.1945, 121.3204),
    "临港": ("310115", 30.8960, 121.9182),
    "嘉定": ("310114", 31.3835, 121.2503),
    "松江": ("310117", 31.0322, 121.2277),
    "深圳": ("440300", 22.5431, 114.0579),
    "南山": ("440305", 22.5333, 113.9304),
    "广州": ("440100", 23.1291, 113.2644),
    "东莞": ("441900", 23.0207, 113.7518),
    "虎门": ("441900", 22.8170, 113.6710),
    "佛山": ("440600", 23.0215, 113.1214),
    "杭州": ("330100", 30.2741, 120.1551),
    "苏州": ("320500", 31.2989, 120.5853),
    "南京": ("320100", 32.0603, 118.7969),
    "北京": ("110000", 39.9042, 116.4074),
}

# WMO 天气编码映射（Open-Meteo 实时天气解析）
WMO_WEATHER_TEXT: dict[int, str] = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "冻雾",
    51: "毛毛雨",
    53: "小雨",
    55: "中雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    80: "阵雨",
    81: "强阵雨",
    82: "暴雨",
    95: "雷阵雨",
    96: "雷暴伴冰雹",
    99: "强雷暴伴冰雹",
}

# 多省市现行工商业分时电价表（CNY/kWh）
REGIONAL_TARIFF_SCHEDULES: dict[str, list[dict[str, Any]]] = {
    "上海市": [
        {"slot": "00:00-06:00", "start_h": 0, "end_h": 6, "tier": "谷段", "price": 0.34, "strategy": "储能满功率谷电充电，适合安排固件升级与低负荷巡检"},
        {"slot": "06:00-08:00", "start_h": 6, "end_h": 8, "tier": "平段", "price": 0.68, "strategy": "光伏优先消纳，常规日巡检窗口"},
        {"slot": "08:00-11:00", "start_h": 8, "end_h": 11, "tier": "峰段", "price": 1.18, "strategy": "储能放电支撑早高峰超充，避免非紧急停机维护"},
        {"slot": "11:00-14:00", "start_h": 11, "end_h": 14, "tier": "平段", "price": 0.68, "strategy": "光伏午间补电与电池簇均衡维护"},
        {"slot": "14:00-17:00", "start_h": 14, "end_h": 17, "tier": "尖峰", "price": 1.42, "strategy": "储能最大功率放电套利，严控桩体过温降额"},
        {"slot": "17:00-22:00", "start_h": 17, "end_h": 22, "tier": "峰段", "price": 1.18, "strategy": "协同下班充电高峰削峰，保障高可用率"},
        {"slot": "22:00-24:00", "start_h": 22, "end_h": 24, "tier": "谷段", "price": 0.34, "strategy": "低谷补能与夜间预防性维护窗口"},
    ],
    "广东省": [
        {"slot": "00:00-08:00", "start_h": 0, "end_h": 8, "tier": "谷段", "price": 0.31, "strategy": "低谷电价储能满充，最佳停机检修与清灰窗口"},
        {"slot": "08:00-10:00", "start_h": 8, "end_h": 10, "tier": "平段", "price": 0.66, "strategy": "早间平稳运行，常规站点巡检"},
        {"slot": "10:00-12:00", "start_h": 10, "end_h": 12, "tier": "峰段", "price": 1.16, "strategy": "高峰充电保障，优先响应消缺工单"},
        {"slot": "12:00-14:00", "start_h": 12, "end_h": 14, "tier": "平段", "price": 0.66, "strategy": "光伏消纳与储能二次补电"},
        {"slot": "14:00-19:00", "start_h": 14, "end_h": 19, "tier": "尖峰", "price": 1.48, "strategy": "高价差尖峰放电套利，重点监控液冷超充散热"},
        {"slot": "19:00-24:00", "start_h": 19, "end_h": 24, "tier": "平段", "price": 0.66, "strategy": "晚间负荷回落，可安排计划性消缺"},
    ],
    "浙江省": [
        {"slot": "00:00-08:00", "start_h": 0, "end_h": 8, "tier": "谷段", "price": 0.32, "strategy": "谷电储能充电与预防性维保窗口"},
        {"slot": "08:00-11:00", "start_h": 8, "end_h": 11, "tier": "峰段", "price": 1.12, "strategy": "上午商业与高速充电高峰保障"},
        {"slot": "11:00-13:00", "start_h": 11, "end_h": 13, "tier": "谷段", "price": 0.32, "strategy": "午间光伏大发深谷补能窗口"},
        {"slot": "13:00-15:00", "start_h": 13, "end_h": 15, "tier": "峰段", "price": 1.12, "strategy": "午后高温与负荷双高，加强温升监测"},
        {"slot": "15:00-17:00", "start_h": 15, "end_h": 17, "tier": "尖峰", "price": 1.39, "strategy": "尖峰最大功率放电套利"},
        {"slot": "17:00-22:00", "start_h": 17, "end_h": 22, "tier": "峰段", "price": 1.12, "strategy": "晚高峰削峰填谷与高可用保障"},
        {"slot": "22:00-24:00", "start_h": 22, "end_h": 24, "tier": "谷段", "price": 0.32, "strategy": "低谷补能与软件巡检升级"},
    ],
}


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute exact surface distance in meters for GPS check-in validation & route distance matrix."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


def _resolve_region_geo(region: str, lat: Optional[float] = None, lng: Optional[float] = None) -> tuple[str, float, float]:
    for key, (adcode, dlat, dlng) in REGION_CITY_MAP.items():
        if key in (region or ""):
            return adcode, (lat if lat is not None else dlat), (lng if lng is not None else dlng)
    return "310000", (lat if lat is not None else 31.2304), (lng if lng is not None else 121.4737)


def _evaluate_weather_risk(
    temp_c: float,
    condition: str,
    humidity_pct: int,
    *,
    high_temp_c: float = 35.0,
    low_temp_c: float = 5.0,
) -> tuple[str, float, bool]:
    """根据实时气象与系统运维阈值生成风险系数、特巡触发标识与运维提示。"""
    severe_words = ("暴雨", "雷暴", "冻雨", "冰雹", "大雪", "暴雪", "台风", "强阵雨")
    rain_words = ("雨", "雪", "雾")

    if any(w in condition for w in severe_words):
        return (
            f"极端恶劣天气预警（{condition}，{temp_c}℃）：立即启动户外超充桩防雷/防水浸/绝缘阻抗专项特巡",
            1.35,
            True,
        )
    if temp_c >= high_temp_c:
        return (
            f"高温过载预警（当前 {temp_c}℃ ≥ {high_temp_c}℃）：重点检查功率模块进风滤网积灰、风机转速与液冷散热压力",
            1.28,
            True,
        )
    if temp_c <= low_temp_c:
        return (
            f"寒潮低温防凝露预警（当前 {temp_c}℃ ≤ {low_temp_c}℃）：加强液冷管路防冻与户外充电枪头绝缘防潮特巡",
            1.22,
            True,
        )
    if any(w in condition for w in rain_words) or humidity_pct >= 85:
        return (
            f"雨雾高湿提示（{condition}，湿度 {humidity_pct}%）：关注户外枪座积水与绝缘检测告警",
            1.12,
            False,
        )
    return (
        f"气象条件良好（{condition}，{temp_c}℃）：按既定半月周期计划开展例行巡检即可",
        1.0,
        False,
    )


class ExternalIntegrationService:
    """Unified adapter for Section 7: 储能运营平台 / 充电桩平台 / 电力市场 / 真实天气 API / 高德&OSRM 路线规划 / GPS."""

    def __init__(self) -> None:
        # 轻量内存 TTL 缓存（避免工作台高频刷新重复打外部 API）
        self._ttl_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _cache_get(self, key: str) -> Optional[dict[str, Any]]:
        hit = self._ttl_cache.get(key)
        if hit and hit[0] > time.monotonic():
            return dict(hit[1])
        return None

    def _cache_set(self, key: str, value: dict[str, Any], ttl_sec: int = 600) -> None:
        self._ttl_cache[key] = (time.monotonic() + ttl_sec, dict(value))

    # ------------------------------------------------------------------
    # 1. 储能/光储充站点实时遥测（支持真实 HTTP 接入 + 数据库联动拟真遥测）
    # ------------------------------------------------------------------
    async def get_energy_storage_realtime_async(
        self,
        station_code: str,
        station_name: str = "",
        *,
        pile_count: int = 4,
        online_piles: int = 4,
        fault_piles: int = 0,
    ) -> dict[str, Any]:
        settings = get_settings()
        if settings.ENERGY_PLATFORM_API_URL:
            try:
                headers = {}
                if settings.ENERGY_PLATFORM_API_KEY:
                    headers["Authorization"] = f"Bearer {settings.ENERGY_PLATFORM_API_KEY}"
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(
                        f"{settings.ENERGY_PLATFORM_API_URL.rstrip('/')}/stations/{station_code}/realtime",
                        headers=headers,
                    )
                    if resp.status_code == 200:
                        payload = resp.json()
                        payload.setdefault("data_source", "energy_platform_live")
                        return payload
            except Exception as exc:
                logger.warning("Energy platform live API unavailable, falling back to telemetry simulator: %s", exc)

        return self.get_energy_storage_realtime(
            station_code,
            station_name,
            pile_count=pile_count,
            online_piles=online_piles,
            fault_piles=fault_piles,
        )

    def get_energy_storage_realtime(
        self,
        station_code: str,
        station_name: str = "",
        *,
        pile_count: int = 4,
        online_piles: int = 4,
        fault_piles: int = 0,
    ) -> dict[str, Any]:
        now_cn = datetime.now(CN_TZ)
        hour = now_cn.hour + now_cn.minute / 60.0
        # 基于真实北京时间日负荷曲线（午后/晚间充电高峰）与真实站点桩数联动计算
        load_curve = 0.55 + 0.35 * math.sin((hour - 8.0) / 24.0 * 2.0 * math.pi)
        load_factor = max(0.25, min(0.96, load_curve))
        seed = sum(ord(c) for c in (station_code or "ST-SH-001")) % 13

        effective_piles = max(1, online_piles)
        rated_kw = effective_piles * 120.0
        charge_kw = round(rated_kw * load_factor, 1)
        discharge_kw = round(charge_kw * (0.78 if 14 <= now_cn.hour < 21 else 0.35), 1)
        soc = round(max(22.0, min(94.0, 82.0 - load_factor * 28.0 + (seed % 6) * 1.3)), 1)
        soh = round(98.4 - (seed % 5) * 0.35 - fault_piles * 0.4, 1)
        temp = round(25.0 + load_factor * 13.5 + fault_piles * 3.8 + (seed % 4) * 0.6, 1)

        alarms: list[str] = []
        if fault_piles > 0:
            alarms.append(f"站内存在 {fault_piles} 台告警充电桩待消缺")
        if temp >= 38.0:
            alarms.append("功率模块进风口温升偏高")

        return {
            "station_code": station_code,
            "station_name": station_name,
            "timestamp": now_cn.isoformat(),
            "pile_count": pile_count,
            "online_piles": online_piles,
            "fault_piles": fault_piles,
            "load_rate_pct": round(load_factor * 100, 1),
            "charge_power_kw": charge_kw,
            "discharge_power_kw": discharge_kw,
            "soc_pct": soc,
            "soh_pct": soh,
            "cell_max_temp_c": temp,
            "cell_min_temp_c": round(temp - 2.4, 1),
            "bus_voltage_v": round(748.0 + (seed % 5) * 1.9, 1),
            "bus_current_a": round(charge_kw * 1000 / 750.0, 1),
            "pcs_status": "warning" if (fault_piles > 0 or temp >= 40.0) else "normal",
            "alarms": alarms,
            "data_source": "telemetry_simulator",
        }

    # ------------------------------------------------------------------
    # 2. 电力市场分时电价（多省市政策表 + 当前北京时间实时峰谷判定）
    # ------------------------------------------------------------------
    def get_power_market_tariff(self, region: str = "上海市") -> dict[str, Any]:
        now_cn = datetime.now(CN_TZ)
        cur_hour = now_cn.hour

        matched_province = "上海市"
        if any(k in (region or "") for k in ("深圳", "广州", "东莞", "佛山", "广东", "南山", "虎门")):
            matched_province = "广东省"
        elif any(k in (region or "") for k in ("杭州", "宁波", "浙江")):
            matched_province = "浙江省"

        schedule = REGIONAL_TARIFF_SCHEDULES[matched_province]
        current_period = schedule[0]
        for p in schedule:
            if p["start_h"] <= cur_hour < p["end_h"]:
                current_period = p
                break

        max_price = max(p["price"] for p in schedule)
        min_price = min(p["price"] for p in schedule)
        spread = round(max_price - min_price, 2)
        # 按 2.4 MWh 储能系统每日两充两放估算套利收益
        est_arbitrage = round(spread * 2300.0, 1)

        return {
            "region": region or matched_province,
            "tariff_province": matched_province,
            "date": now_cn.strftime("%Y-%m-%d"),
            "current_time_cn": now_cn.strftime("%H:%M"),
            "currency": "CNY/kWh",
            "current_slot": current_period["slot"],
            "current_tier": current_period["tier"],
            "current_price": current_period["price"],
            "current_strategy": current_period["strategy"],
            "peak_valley_spread": spread,
            "periods": [
                {"slot": p["slot"], "tier": p["tier"], "price": p["price"], "strategy": p["strategy"]}
                for p in schedule
            ],
            "estimated_daily_arbitrage_cny": est_arbitrage,
            "data_source": "policy_tariff_schedule",
        }

    # ------------------------------------------------------------------
    # 3. 实时天气与运维预警（优先级：高德实时天气 -> Open-Meteo 实时天气 -> 离线兜底）
    # ------------------------------------------------------------------
    async def get_weather_advisory_async(
        self,
        region: str = "上海市",
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        *,
        high_temp_c: float = 35.0,
        low_temp_c: float = 5.0,
    ) -> dict[str, Any]:
        adcode, r_lat, r_lng = _resolve_region_geo(region, lat, lng)
        cache_key = f"weather:{adcode}:{round(r_lat, 2)}:{round(r_lng, 2)}:{high_temp_c}:{low_temp_c}"
        cached = self._cache_get(cache_key)
        if cached:
            return cached

        settings = get_settings()

        # Priority 1: 高德 Web 服务实时天气 API
        if settings.AMAP_API_KEY:
            try:
                async with httpx.AsyncClient(timeout=4.5) as client:
                    resp = await client.get(
                        "https://restapi.amap.com/v3/weather/weatherInfo",
                        params={
                            "key": settings.AMAP_API_KEY,
                            "city": adcode,
                            "extensions": "base",
                            "output": "JSON",
                        },
                    )
                    data = resp.json()
                    lives = data.get("lives") or []
                    if data.get("status") == "1" and lives:
                        live = lives[0]
                        temp_c = float(live.get("temperature_float") or live.get("temperature") or 18.0)
                        humidity = int(float(live.get("humidity_float") or live.get("humidity") or 60))
                        condition = str(live.get("weather") or "多云")
                        wind_dir = str(live.get("winddirection") or "")
                        wind_pow = str(live.get("windpower") or "3")
                        alert_txt, risk_factor, trigger_special = _evaluate_weather_risk(
                            temp_c, condition, humidity, high_temp_c=high_temp_c, low_temp_c=low_temp_c
                        )
                        result = {
                            "region": live.get("city") or region,
                            "adcode": adcode,
                            "lat": r_lat,
                            "lng": r_lng,
                            "temperature_c": round(temp_c, 1),
                            "humidity_pct": humidity,
                            "condition": condition,
                            "wind_level": f"{wind_dir}风{wind_pow}级",
                            "report_time": live.get("reporttime") or datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                            "alert": alert_txt,
                            "risk_factor": risk_factor,
                            "trigger_special_patrol": trigger_special,
                            "data_source": "amap_weather_live",
                        }
                        self._cache_set(cache_key, result, ttl_sec=600)
                        return result
                    logger.warning("AMap weather API returned non-ok status: %s (%s)", data.get("status"), data.get("info"))
            except Exception as exc:
                logger.warning("AMap weather API request failed, falling back to Open-Meteo: %s", exc)

        # Priority 2: Open-Meteo 全球免费免 Key 实时气象 API（按精确经纬度查询）
        try:
            async with httpx.AsyncClient(timeout=4.5) as client:
                resp = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": r_lat,
                        "longitude": r_lng,
                        "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                        "timezone": "Asia/Shanghai",
                    },
                )
                if resp.status_code == 200:
                    cur = (resp.json() or {}).get("current") or {}
                    if "temperature_2m" in cur:
                        temp_c = round(float(cur["temperature_2m"]), 1)
                        humidity = int(round(float(cur.get("relative_humidity_2m", 60))))
                        wmo = int(cur.get("weather_code", 2))
                        wind_kmh = float(cur.get("wind_speed_10m", 10.0))
                        condition = WMO_WEATHER_TEXT.get(wmo, "多云")
                        beaufort = max(1, min(12, int(round((wind_kmh / 3.0) ** 0.67))))
                        alert_txt, risk_factor, trigger_special = _evaluate_weather_risk(
                            temp_c, condition, humidity, high_temp_c=high_temp_c, low_temp_c=low_temp_c
                        )
                        result = {
                            "region": region,
                            "adcode": adcode,
                            "lat": r_lat,
                            "lng": r_lng,
                            "temperature_c": temp_c,
                            "humidity_pct": humidity,
                            "condition": condition,
                            "wind_level": f"{beaufort}级（{round(wind_kmh, 1)} km/h）",
                            "report_time": cur.get("time") or datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M"),
                            "alert": alert_txt,
                            "risk_factor": risk_factor,
                            "trigger_special_patrol": trigger_special,
                            "data_source": "open_meteo_live",
                        }
                        self._cache_set(cache_key, result, ttl_sec=600)
                        return result
        except Exception as exc:
            logger.warning("Open-Meteo live weather failed, falling back to offline advisory: %s", exc)

        # Priority 3: 断网安全降级
        return self.get_weather_advisory(region, r_lat, r_lng, high_temp_c=high_temp_c, low_temp_c=low_temp_c)

    def get_weather_advisory(
        self,
        region: str = "上海市",
        lat: float = 31.23,
        lng: float = 121.47,
        *,
        high_temp_c: float = 35.0,
        low_temp_c: float = 5.0,
    ) -> dict[str, Any]:
        adcode, r_lat, r_lng = _resolve_region_geo(region, lat, lng)
        temp_c = 18.5 if adcode.startswith("44") else 6.5
        condition = "多云" if adcode.startswith("44") else "多云转小雨"
        humidity = 72
        alert_txt, risk_factor, trigger_special = _evaluate_weather_risk(
            temp_c, condition, humidity, high_temp_c=high_temp_c, low_temp_c=low_temp_c
        )
        return {
            "region": region,
            "adcode": adcode,
            "lat": r_lat,
            "lng": r_lng,
            "temperature_c": temp_c,
            "humidity_pct": humidity,
            "condition": condition,
            "wind_level": "东北风3级",
            "report_time": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
            "alert": alert_txt,
            "risk_factor": risk_factor,
            "trigger_special_patrol": trigger_special,
            "data_source": "offline_fallback",
        }

    # ------------------------------------------------------------------
    # 4. 真实路线规划（优先级：高德驾车规划 API v3 -> OSRM 开源路网 -> Haversine 兜底）
    # ------------------------------------------------------------------
    async def plan_station_route_async(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_station: dict[str, Any],
    ) -> dict[str, Any]:
        d_lat = float(dest_station.get("latitude", 31.2304))
        d_lng = float(dest_station.get("longitude", 121.4737))
        sname = dest_station.get("station_name", "充电站点")
        dist_m = haversine_meters(origin_lat, origin_lng, d_lat, d_lng)

        cache_key = f"route:{round(origin_lat, 4)},{round(origin_lng, 4)}->{round(d_lat, 4)},{round(d_lng, 4)}"
        cached = self._cache_get(cache_key)
        if cached:
            return cached

        base_payload = self.plan_station_route(origin_lat, origin_lng, dest_station)
        settings = get_settings()

        # Priority 1: 高德 Web 服务驾车路径规划 API v3
        if settings.AMAP_API_KEY and dist_m >= 50:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(
                        "https://restapi.amap.com/v3/direction/driving",
                        params={
                            "key": settings.AMAP_API_KEY,
                            "origin": f"{origin_lng:.6f},{origin_lat:.6f}",
                            "destination": f"{d_lng:.6f},{d_lat:.6f}",
                            "extensions": "base",
                            "strategy": "0",
                            "output": "JSON",
                        },
                    )
                    data = resp.json()
                    paths = ((data.get("route") or {}).get("paths")) or []
                    if data.get("status") == "1" and paths:
                        best = paths[0]
                        road_m = float(best.get("distance") or dist_m)
                        dur_sec = float(best.get("duration") or 600)
                        traffic_lights = int(best.get("traffic_lights") or 0)
                        tolls = float(best.get("tolls") or 0)
                        steps = best.get("steps") or []
                        roads = []
                        for st in steps:
                            rname = st.get("road")
                            if isinstance(rname, str) and rname and rname not in roads:
                                roads.append(rname)
                            if len(roads) >= 4:
                                break
                        base_payload.update(
                            {
                                "estimated_road_km": round(road_m / 1000.0, 2),
                                "estimated_drive_minutes": max(1, int(round(dur_sec / 60.0))),
                                "traffic_lights": traffic_lights,
                                "tolls_cny": tolls,
                                "strategy": best.get("strategy") or "速度最快",
                                "key_roads": roads,
                                "route_summary": (
                                    f"途经 {' → '.join(roads)}（约 {round(road_m / 1000.0, 1)} km / {max(1, int(round(dur_sec / 60.0)))} 分钟，红绿灯 {traffic_lights} 个）"
                                    if roads
                                    else f"高德推荐路线（约 {round(road_m / 1000.0, 1)} km / {max(1, int(round(dur_sec / 60.0)))} 分钟）"
                                ),
                                "data_source": "amap_driving_live",
                            }
                        )
                        self._cache_set(cache_key, base_payload, ttl_sec=600)
                        return base_payload
                    logger.warning("AMap driving API returned non-ok status: %s (%s)", data.get("status"), data.get("info"))
            except Exception as exc:
                logger.warning("AMap driving API failed, falling back to OSRM: %s", exc)

        # Priority 2: OSRM 开源免费真实路网规划
        if dist_m >= 50:
            try:
                async with httpx.AsyncClient(timeout=4.5) as client:
                    resp = await client.get(
                        f"https://router.project-osrm.org/route/v1/driving/{origin_lng:.6f},{origin_lat:.6f};{d_lng:.6f},{d_lat:.6f}",
                        params={"overview": "false"},
                    )
                    if resp.status_code == 200:
                        routes = (resp.json() or {}).get("routes") or []
                        if routes:
                            r0 = routes[0]
                            road_km = round(float(r0.get("distance", dist_m)) / 1000.0, 2)
                            eta_min = max(1, int(round(float(r0.get("duration", 600)) / 60.0)))
                            base_payload.update(
                                {
                                    "estimated_road_km": road_km,
                                    "estimated_drive_minutes": eta_min,
                                    "route_summary": f"开源路网真实路径（约 {road_km} km / 预计 {eta_min} 分钟）",
                                    "data_source": "osrm_driving_live",
                                }
                            )
                            self._cache_set(cache_key, base_payload, ttl_sec=600)
                            return base_payload
            except Exception as exc:
                logger.warning("OSRM routing failed, using Haversine fallback: %s", exc)

        return base_payload

    def plan_station_route(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_station: dict[str, Any],
    ) -> dict[str, Any]:
        d_lat = float(dest_station.get("latitude", 31.2304))
        d_lng = float(dest_station.get("longitude", 121.4737))
        dist_m = haversine_meters(origin_lat, origin_lng, d_lat, d_lng)
        road_km = round((dist_m * 1.25) / 1000.0, 2)
        eta_min = max(3, int(round(road_km / 35.0 * 60))) if dist_m >= 50 else 1
        sname = dest_station.get("station_name", "充电站点")
        return {
            "station_name": sname,
            "address": dest_station.get("address", ""),
            "latitude": d_lat,
            "longitude": d_lng,
            "straight_distance_m": dist_m,
            "estimated_road_km": road_km,
            "estimated_drive_minutes": eta_min,
            "traffic_lights": None,
            "key_roads": [],
            "route_summary": f"估算驾车路线（约 {road_km} km / 预计 {eta_min} 分钟）",
            "amap_nav_url": f"https://uri.amap.com/navigation?to={d_lng},{d_lat},{sname}&mode=car&callnative=1",
            "baidu_nav_url": f"https://api.map.baidu.com/direction?destination=latlng:{d_lat},{d_lng}|name:{sname}&mode=driving&output=html",
            "wechat_share_payload": {
                "title": f"充电站点导航：{sname}",
                "desc": f"{dest_station.get('address', '')}（共{dest_station.get('gun_count', 0)}把充电枪）",
                "latitude": d_lat,
                "longitude": d_lng,
                "path": f"/pages/station/detail?id={dest_station.get('id', '')}",
            },
            "data_source": "haversine_fallback",
        }

    def build_distance_matrix(self, stations: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
        matrix: dict[str, dict[str, float]] = {}
        for s1 in stations:
            matrix[s1["id"]] = {}
            for s2 in stations:
                if s1["id"] == s2["id"]:
                    matrix[s1["id"]][s2["id"]] = 0.0
                else:
                    dist_m = haversine_meters(
                        float(s1.get("latitude", 31.23)),
                        float(s1.get("longitude", 121.47)),
                        float(s2.get("latitude", 31.23)),
                        float(s2.get("longitude", 121.47)),
                    )
                    matrix[s1["id"]][s2["id"]] = round(dist_m / 1000.0, 2)
        return matrix


integration_service = ExternalIntegrationService()
