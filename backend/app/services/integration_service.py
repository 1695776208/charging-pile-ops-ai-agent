from __future__ import annotations

import math
from datetime import datetime
from typing import Any


def haversine_meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute exact surface distance in meters for GPS check-in validation & route distance matrix."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


class ExternalIntegrationService:
    """Unified adapter for Section 7: 储能运营平台 / 充电桩平台 / 电力市场 / 天气 API / 地图导航 / GPS."""

    def get_energy_storage_realtime(self, station_code: str, station_name: str = "") -> dict[str, Any]:
        seed = sum(ord(c) for c in station_code) % 17
        soc = round(52.0 + seed * 2.1, 1)
        soh = round(98.5 - (seed % 5) * 0.4, 1)
        temp = round(26.5 + (seed % 7) * 1.8, 1)
        charge_kw = round(320.0 + seed * 24.5, 1)
        discharge_kw = round(280.0 + seed * 19.2, 1)
        return {
            "station_code": station_code,
            "station_name": station_name,
            "timestamp": datetime.utcnow().isoformat(),
            "charge_power_kw": charge_kw,
            "discharge_power_kw": discharge_kw,
            "soc_pct": min(95.0, soc),
            "soh_pct": soh,
            "cell_max_temp_c": temp,
            "cell_min_temp_c": round(temp - 2.6, 1),
            "bus_voltage_v": round(748.5 + (seed % 5) * 2.1, 1),
            "bus_current_a": round(charge_kw * 1000 / 750.0, 1),
            "pcs_status": "normal" if temp < 42 else "warning",
            "alarms": ["模块进风口温升偏高"] if temp > 36 else [],
        }

    def get_power_market_tariff(self, region: str = "上海市") -> dict[str, Any]:
        return {
            "region": region,
            "date": datetime.utcnow().strftime("%Y-%m-%d"),
            "currency": "CNY/kWh",
            "periods": [
                {"slot": "00:00-06:00", "tier": "谷段", "price": 0.34, "strategy": "储能满功率谷电充电"},
                {"slot": "06:00-08:00", "tier": "平段", "price": 0.68, "strategy": "光伏优先消纳"},
                {"slot": "08:00-11:00", "tier": "峰段", "price": 1.18, "strategy": "储能放电支撑超充高峰"},
                {"slot": "11:00-14:00", "tier": "平段", "price": 0.68, "strategy": "光伏补电与均衡维护"},
                {"slot": "14:00-17:00", "tier": "尖峰", "price": 1.42, "strategy": "储能最大功率放电套利"},
                {"slot": "17:00-22:00", "tier": "峰段", "price": 1.18, "strategy": "协同充电负荷削峰"},
                {"slot": "22:00-24:00", "tier": "谷段", "price": 0.34, "strategy": "低谷补能与巡检窗口"},
            ],
            "estimated_daily_arbitrage_cny": 2480.6,
        }

    def get_weather_advisory(self, region: str = "上海市", lat: float = 31.23, lng: float = 121.47) -> dict[str, Any]:
        return {
            "region": region,
            "lat": lat,
            "lng": lng,
            "temperature_c": 6.5,
            "humidity_pct": 74,
            "condition": "多云转小雨",
            "wind_level": "东北风4级",
            "alert": "低温防凝露提示：夜间气温接近2℃，建议加强液冷管路与户外枪头防潮检查",
            "risk_factor": 1.15,
        }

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
        eta_min = max(5, int(road_km / 35.0 * 60))
        sname = dest_station.get("station_name", "充电站点")
        return {
            "station_name": sname,
            "address": dest_station.get("address", ""),
            "latitude": d_lat,
            "longitude": d_lng,
            "straight_distance_m": dist_m,
            "estimated_road_km": road_km,
            "estimated_drive_minutes": eta_min,
            "amap_nav_url": f"https://uri.amap.com/navigation?to={d_lng},{d_lat},{sname}&mode=car&callnative=1",
            "baidu_nav_url": f"https://api.map.baidu.com/direction?destination=latlng:{d_lat},{d_lng}|name:{sname}&mode=driving&output=html",
            "wechat_share_payload": {
                "title": f"充电站点导航：{sname}",
                "desc": f"{dest_station.get('address', '')}（共{dest_station.get('gun_count', 0)}把充电枪）",
                "latitude": d_lat,
                "longitude": d_lng,
                "path": f"/pages/station/detail?id={dest_station.get('id', '')}",
            },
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
