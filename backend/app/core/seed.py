from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    DATA_SCOPE_PERSONAL,
    DATA_SCOPE_PLATFORM,
    DATA_SCOPE_PROJECT,
    DATA_SCOPE_STATION,
    hash_password,
)
from app.models.entities import (
    AIExceptionEvent,
    AIKnowledgeBase,
    AIPromptTemplate,
    AIReport,
    AssetLedger,
    ChargingPile,
    FaultReport,
    FaultVerification,
    InspectionItem,
    InspectionRecord,
    LeaveRequest,
    Message,
    OperationLog,
    Project,
    Role,
    RolePermission,
    ScheduledJob,
    Station,
    StatisticsDaily,
    SysDict,
    SysMenu,
    SysParam,
    User,
    WorkOrder,
    WorkOrderSubtask,
)


def _uid(seed_key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"charging-ops-v2.{seed_key}"))


async def seed_initial_data(db: AsyncSession) -> None:
    """饱满真实的充电桩运维演示数据：2 大片区、8 座场站、32 台桩、12 名多技能运维师傅、18 条层次分明工单（含 3 条待派单）。"""
    existing_roles = (await db.execute(select(func.count(Role.id)))).scalar() or 0
    if existing_roles > 0:
        return

    today = date.today()
    now = datetime.utcnow()

    # 1. 树形菜单权限
    menu_defs = [
        ("m_workbench", None, "工作台", "dashboard:view", "/workbench", "menu", 1),
        ("m_ai_sched", None, "AI 一键派单", "ai:workflow", "/ai-schedule", "menu", 2),
        ("m_workorder", None, "工单管理", "workorder:menu", "/work-orders", "dir", 3),
        ("m_wo_list", "m_workorder", "工单查看与监控", "workorder:view", "/work-orders", "menu", 31),
        ("m_wo_create", "m_workorder", "新建与派发工单", "workorder:create", "", "button", 32),
        ("m_wo_export", "m_workorder", "工单导出", "workorder:export", "", "button", 33),
        ("m_fault", None, "故障管理", "fault:menu", "/faults", "dir", 4),
        ("m_fault_view", "m_fault", "故障查看与核查", "fault:view", "/faults", "menu", 41),
        ("m_fault_verify", "m_fault", "故障核查转消缺", "fault:verify", "", "button", 42),
        ("m_asset", None, "资产台账", "asset:menu", "/assets", "dir", 5),
        ("m_asset_view", "m_asset", "站点与充电桩台账", "asset:view", "/assets", "menu", 51),
        ("m_asset_edit", "m_asset", "台账建档与二期编辑", "asset:edit", "", "button", 52),
        ("m_leave", None, "请假审批", "leave:approve", "/leaves", "menu", 6),
        ("m_report", None, "统计与报告", "ai:report", "/reports-hub", "menu", 7),
        ("m_sys", None, "系统与知识库", "system:menu", "/system-hub", "dir", 8),
        ("m_sys_team", "m_sys", "运维团队与账号管理", "system:user", "/system-hub?tab=team", "menu", 81),
        ("m_sys_kb", "m_sys", "运维知识库手册", "ai:knowledge", "/system-hub?tab=kb", "menu", 82),
        ("m_sys_param", "m_sys", "业务参数与预警规则", "system:param", "/system-hub?tab=rules", "menu", 83),
        ("m_sys_role", "m_sys", "角色权限与操作日志", "system:role", "/system-hub?tab=roles", "menu", 84),
    ]
    for code, parent_code, name, perm, route, mtype, sort in menu_defs:
        db.add(
            SysMenu(
                id=_uid(code),
                parent_id=_uid(parent_code) if parent_code else None,
                menu_name=name,
                permission_code=perm,
                route_path=route,
                menu_type=mtype,
                sort_order=sort,
            )
        )

    # 2. 角色定义（仅平台管理员拥有系统管理与分权权限）
    role_platform = Role(
        id=_uid("role_platform"),
        role_code="ROLE_PLATFORM_ADMIN",
        role_name="平台管理员",
        data_scope=DATA_SCOPE_PLATFORM,
        description="总控调度中心：负责全平台资产建档、AI 一键派单、故障核查、请假审批、知识库与权限分配",
        is_system=True,
        created_at=now - timedelta(days=30),
    )
    role_project = Role(
        id=_uid("role_project"),
        role_code="ROLE_PROJECT_ADMIN",
        role_name="片区负责人",
        data_scope=DATA_SCOPE_PROJECT,
        description="负责本片区项目下的日常巡检排班与应急故障核查",
        is_system=True,
        created_at=now - timedelta(days=20),
    )
    role_station = Role(
        id=_uid("role_station"),
        role_code="ROLE_STATION_ADMIN",
        role_name="站点班组长",
        data_scope=DATA_SCOPE_STATION,
        description="移动端现场带班负责人，负责本站巡检监督与故障初核",
        is_system=True,
        created_at=now - timedelta(days=10),
    )
    role_personal = Role(
        id=_uid("role_personal"),
        role_code="ROLE_FIELD_STAFF",
        role_name="一线运维师傅",
        data_scope=DATA_SCOPE_PERSONAL,
        description="使用手机员工端 H5 / 微信小程序接单、GPS 签到巡检、上报故障与提交请假",
        is_system=True,
        created_at=now - timedelta(days=5),
    )
    db.add_all([role_platform, role_project, role_station, role_personal])
    await db.flush()

    all_perms = [m[3] for m in menu_defs]
    for p in all_perms:
        db.add(RolePermission(role_id=role_platform.id, permission_code=p))
    for p in all_perms:
        if not p.startswith("system:"):
            db.add(RolePermission(role_id=role_project.id, permission_code=p))
    for p in ["dashboard:view", "workorder:view", "fault:view", "fault:verify", "asset:view", "leave:approve"]:
        db.add(RolePermission(role_id=role_station.id, permission_code=p))
    for p in ["dashboard:view", "workorder:view", "fault:view", "asset:view"]:
        db.add(RolePermission(role_id=role_personal.id, permission_code=p))

    # 3. 2 大核心项目（华东上海主力片区 6 站 + 大湾区深圳片区 2 站）
    proj_sh = Project(
        id=_uid("proj_sh"),
        project_code="PRJ-HD-001",
        project_name="华东光储充运维示范项目（上海）",
        region="上海市",
        manager_name="陈志远",
        manager_phone="13800138001",
    )
    proj_sz = Project(
        id=_uid("proj_sz"),
        project_code="PRJ-HN-002",
        project_name="大湾区高速超充走廊项目（深圳）",
        region="广东省深圳市",
        manager_name="林嘉豪",
        manager_phone="13800138002",
    )
    db.add_all([proj_sh, proj_sz])
    await db.flush()

    # 4. 8 座场站（上海 6 站距离均在同城 5~40km 合理范围，深圳 2 站）
    stations_spec = [
        ("st_sh_1", proj_sh.id, "ST-SH-001", "张江科学城光储超充站", "上海市浦东新区张江路668号", 31.204048, 121.615884, "城区平地", 4, 8, "有",
         [{"code": "EXT-SH01-01", "spec": "MFZ/ABC4 4kg干粉", "manufacture_date": "2025-06-15"},
          {"code": "EXT-SH01-02", "spec": "MT5 5kg二氧化碳", "manufacture_date": "2025-08-20"}], 2, 4, "ZJ@Cam2026#", 1000.0),
        ("st_sh_2", proj_sh.id, "ST-SH-002", "虹桥枢纽综合储能充电站", "上海市闵行区申虹路950号", 31.205708, 121.316087, "园区地下", 4, 8, "有",
         [{"code": "EXT-SH02-01", "spec": "MFZ/ABC5 5kg干粉", "manufacture_date": "2025-03-10"}], 3, 2, "HQ@Cam2026#", 1500.0),
        ("st_sh_3", proj_sh.id, "ST-SH-003", "临港新片区物流快充站", "上海市浦东新区临港大道1200号", 30.919925, 121.913611, "高速服务区", 4, 8, "无",
         [], 1, 3, "LG@Cam2026#", 800.0),
        ("st_sh_4", proj_sh.id, "ST-SH-004", "嘉定汽车城园区超充站", "上海市嘉定区安亭镇博园路888号", 31.264264, 121.205506, "城区平地", 4, 8, "有",
         [{"code": "EXT-SH04-01", "spec": "MFZ/ABC4 4kg干粉", "manufacture_date": "2025-09-01"}], 2, 3, "JD@Cam2026#", 1200.0),
        ("st_sh_5", proj_sh.id, "ST-SH-005", "徐汇滨江商业地下超充站", "上海市徐汇区瑞宁路288号B2层", 31.188233, 121.468758, "园区地下", 4, 8, "有",
         [{"code": "EXT-SH05-01", "spec": "MT5 5kg二氧化碳", "manufacture_date": "2025-10-12"}], 2, 4, "XH@Cam2026#", 600.0),
        ("st_sh_6", proj_sh.id, "ST-SH-006", "松江沪昆高速服务区超充站", "上海市金山区G60沪昆高速枫泾服务区", 30.891183, 121.037302, "高速服务区", 4, 8, "有",
         [{"code": "EXT-SH06-01", "spec": "MFZ/ABC8 8kg推车式干粉", "manufacture_date": "2025-04-22"}], 2, 4, "SJ@Cam2026#", 2000.0),
        ("st_sz_1", proj_sz.id, "ST-SZ-001", "南山科技园液冷超充站", "广东省深圳市南山区高新南一道88号", 22.538953, 113.954889, "城区平地", 4, 8, "有",
         [{"code": "EXT-SZ01-01", "spec": "MFZ/ABC4 4kg干粉", "manufacture_date": "2025-11-01"}], 2, 4, "NS@Cam2026#", 1200.0),
        ("st_sz_2", proj_sz.id, "ST-SZ-002", "广深高速虎门服务区超充站", "广东省东莞市虎门镇广深高速服务区北侧", 22.825303, 113.694260, "高速服务区", 4, 8, "有",
         [{"code": "EXT-SZ02-01", "spec": "MT5 5kg二氧化碳", "manufacture_date": "2024-09-12"}], 2, 2, "HM@Cam2026#", 2000.0),
    ]
    stations: list[Station] = []
    for (
        sk, pid, scode, sname, addr, lat, lng, terrain, pcnt, gcnt,
        ext_st, ext_items, dome, bullet, cam_pwd, cap
    ) in stations_spec:
        st = Station(
            id=_uid(sk),
            project_id=pid,
            station_code=scode,
            station_name=sname,
            address=addr,
            latitude=lat,
            longitude=lng,
            terrain_type=terrain,
            pile_count=pcnt,
            gun_count=gcnt,
            extinguisher_status=ext_st,
            extinguisher_items=ext_items,
            camera_dome_count=dome,
            camera_bullet_count=bullet,
            camera_password=cam_pwd,
            storage_capacity_kwh=cap,
        )
        stations.append(st)
        db.add(st)
    await db.flush()

    for idx_s, (sk, pid, scode, sname, addr, lat, lng, terrain, pcnt, gcnt, ext_st, ext_items, dome, bullet, cam_pwd, cap) in enumerate(stations_spec):
        db.add(
            AssetLedger(
                id=_uid(f"ledger_{sk}"),
                ledger_type="station",
                project_id=pid,
                station_id=stations[idx_s].id,
                asset_code=scode,
                asset_name=sname,
                gun_count=gcnt,
                extinguisher_status=ext_st,
                extinguisher_details=ext_items,
                camera_dome_count=dome,
                camera_bullet_count=bullet,
                camera_password=cam_pwd,
                extra_attrs={"address": addr, "terrain_type": terrain, "storage_capacity_kwh": cap, "pile_count": pcnt},
            )
        )

    # 5. 32 台充电桩（每站 4 台，含 480kW 液冷超充 + 120kW 直流快充）
    piles: list[ChargingPile] = []
    pile_idx = 1
    for st in stations:
        for i in range(1, st.pile_count + 1):
            p_status = "fault" if pile_idx in (2, 10, 21, 26) else "online"
            p_type = "液冷超充桩" if i == 1 else "直流快充桩"
            power = 480.0 if i == 1 else 120.0
            acode = f"PILE-{st.station_code.split('-')[1]}-{pile_idx:03d}"
            pile = ChargingPile(
                id=_uid(f"pile_{pile_idx}"),
                project_id=st.project_id,
                station_id=st.id,
                asset_code=acode,
                pile_name=f"{st.station_name}{i}#桩",
                pile_type=p_type,
                rated_power_kw=power,
                gun_count=2,
                manufacturer="华为数字能源" if i == 1 else "特来电",
                model_no="FusionCharge-480K" if i == 1 else "TLD-DC120K",
                status=p_status,
                last_maintain_date=today - timedelta(days=15 + (pile_idx % 7)),
            )
            piles.append(pile)
            db.add(pile)
            await db.flush()
            db.add(
                AssetLedger(
                    id=_uid(f"ledger_pile_{pile_idx}"),
                    ledger_type="pile",
                    project_id=st.project_id,
                    station_id=st.id,
                    pile_id=pile.id,
                    asset_code=acode,
                    asset_name=pile.pile_name,
                    gun_count=pile.gun_count,
                    extinguisher_status=st.extinguisher_status,
                    extinguisher_details=st.extinguisher_items,
                    camera_dome_count=st.camera_dome_count,
                    camera_bullet_count=st.camera_bullet_count,
                    camera_password=st.camera_password,
                    extra_attrs={"pile_type": p_type, "rated_power_kw": power, "manufacturer": pile.manufacturer, "status": p_status},
                )
            )
            pile_idx += 1

    # 6. 人员团队：1 名平台管理员 + 12 名一线运维师傅（上海 10 人 + 深圳 2 人，各具驻点与技能证书）
    default_pwd = hash_password("Admin@123")
    u_admin = User(
        id=_uid("u_admin"),
        username="admin",
        real_name="平台调度管理员",
        phone="13900000001",
        email="admin@charging-ops.local",
        password_hash=default_pwd,
        project_id=None,
        station_id=None,
        role_id=role_platform.id,
        skills=["平台总控", "智能排班调度"],
    )
    # 兼容保留站长/项目主管测试账号供权限回归测试，同时新增 12 名饱满的一线师傅
    u_proj = User(
        id=_uid("u_proj"),
        username="proj_mgr",
        real_name="陈志远(华东片区主管)",
        phone="13900000002",
        email="chenzy@charging-ops.local",
        password_hash=default_pwd,
        project_id=proj_sh.id,
        station_id=stations[0].id,
        role_id=role_project.id,
        skills=["片区调度", "故障核查"],
    )
    u_station = User(
        id=_uid("u_station"),
        username="station_mgr",
        real_name="王建国(张江班组长)",
        phone="13900000003",
        email="wangjg@charging-ops.local",
        password_hash=default_pwd,
        project_id=proj_sh.id,
        station_id=stations[0].id,
        role_id=role_station.id,
        skills=["高压电工证", "直流桩维修", "消防巡检"],
    )

    staff_specs = [
        ("u_staff01", "staff01", "李明", "13900000101", proj_sh.id, stations[0].id, ["高压电工证", "液冷超充维护", "BMS排查"], "on_duty"),
        ("u_staff02", "staff02", "陈刚", "13900000102", proj_sh.id, stations[1].id, ["高压电工证", "储能PCS诊断", "直流桩维修"], "on_duty"),
        ("u_staff03", "staff03", "周磊", "13900000103", proj_sh.id, stations[2].id, ["直流桩维修", "消防巡检"], "on_duty"),
        ("u_staff04", "staff04", "王浩", "13900000104", proj_sh.id, stations[3].id, ["高压电工证", "直流桩维修"], "on_duty"),
        ("u_staff05", "staff05", "赵阳", "13900000105", proj_sh.id, stations[4].id, ["低压电工证", "消防巡检", "监控维护"], "on_duty"),
        ("u_staff06", "staff06", "刘峰", "13900000106", proj_sh.id, stations[5].id, ["高压电工证", "液冷超充维护", "高速应急抢修"], "on_duty"),
        ("u_staff07", "staff07", "孙涛", "13900000107", proj_sh.id, stations[0].id, ["高压电工证", "液冷超充维护", "储能PCS诊断"], "on_duty"),
        ("u_staff08", "staff08", "吴杰", "13900000108", proj_sh.id, stations[1].id, ["直流桩维修", "消防巡检", "BMS排查"], "on_duty"),
        ("u_staff09", "staff09", "郑凯", "13900000109", proj_sh.id, stations[3].id, ["直流桩维修", "监控维护"], "on_duty"),
        ("u_staff10", "staff10", "钱伟", "13900000110", proj_sh.id, stations[2].id, ["低压电工证", "消防巡检"], "leave"),
        ("u_staff11", "staff11", "张伟", "13900000111", proj_sz.id, stations[6].id, ["高压电工证", "液冷超充维护"], "on_duty"),
        ("u_staff12", "staff12", "林鹏", "13900000112", proj_sz.id, stations[7].id, ["直流桩维修", "消防巡检"], "on_duty"),
    ]
    staff_users: dict[str, User] = {}
    db.add_all([u_admin, u_proj, u_station])
    for uk, uname, rname, phone, pid, sid, sks, sstat in staff_specs:
        u = User(
            id=_uid(uk),
            username=uname,
            real_name=rname,
            phone=phone,
            email=f"{uname}@charging-ops.local",
            password_hash=default_pwd,
            wechat_openid=f"wx_openid_{uname}",
            project_id=pid,
            station_id=sid,
            role_id=role_personal.id,
            skills=sks,
            shift_status=sstat,
        )
        staff_users[uname] = u
        db.add(u)
    await db.flush()

    # 7. 18 条真实饱满工单（前 3 条为「待派单」状态，打开即可一键派单演示！）
    wo_defs = [
        # --- 3 条「待派单」工单（分别对应：半月周期巡检 / 突发消缺 / 高峰寒潮特巡）---
        ("wo_1", "WO-202612-001", "华东片区12月下旬半月周期巡检计划", "巡视", proj_sh.id, stations[0].id,
         [stations[0].id, stations[1].id, stations[2].id, stations[3].id],
         "待派单", "正常", None, today, today + timedelta(days=3), "半月", 1, 1, "每半个月例行全站外观、枪头温升与消防监控巡检"),
        ("wo_2", "WO-202612-002", "张江2#桩功率模块82℃过温紧急消缺", "消缺", proj_sh.id, stations[0].id, [stations[0].id],
         "待派单", "紧急", None, today, today + timedelta(days=1), "日", 1, 1, "故障核查通过自动生成待派单，需高压电工持备件到场更换风扇并清理滤网"),
        ("wo_3", "WO-202612-003", "寒潮低温与高速车流高峰专项特巡", "特巡", proj_sh.id, stations[5].id,
         [stations[5].id, stations[1].id, stations[4].id],
         "待派单", "紧急", None, today, today + timedelta(days=1), "日", 1, 1, "系统气象与高峰预警触发：重点检查液冷防凝露、配电负荷与加热除湿"),
        # --- 待接单 ---
        ("wo_4", "WO-202612-004", "虹桥枢纽储能柜PCS例行设备检查", "设备检查", proj_sh.id, stations[1].id, [stations[1].id],
         "待接单", "正常", staff_users["staff02"].id, today, today + timedelta(days=2), "半月", 1, 1, "检查PCS风扇与电芯温差"),
        ("wo_5", "WO-202612-005", "松江高速服务区节前迎峰特巡", "特巡", proj_sh.id, stations[5].id, [stations[5].id],
         "待接单", "紧急", staff_users["staff06"].id, today, today + timedelta(days=1), "日", 1, 1, "高速车流高峰重点保障"),
        ("wo_6", "WO-202612-006", "南山液冷超充站枪头绝缘专项消缺", "消缺", proj_sz.id, stations[6].id, [stations[6].id],
         "待接单", "紧急", staff_users["staff11"].id, today, today + timedelta(days=1), "日", 1, 1, "复测直流母线绝缘阻值"),
        # --- 待完成（巡检中/已接单）---
        ("wo_7", "WO-202612-007", "张江科学城半月周期巡检（上旬）", "巡视", proj_sh.id, stations[0].id, [stations[0].id],
         "待完成", "正常", staff_users["staff01"].id, today - timedelta(days=1), today + timedelta(days=1), "半月", 1, 2, "已接单，正在开展枪头红外测温"),
        ("wo_8", "WO-202612-008", "临港物流站配电防雷与灭火器检查", "设备检查", proj_sh.id, stations[2].id, [stations[2].id],
         "待完成", "逾期", staff_users["staff03"].id, today - timedelta(days=3), today - timedelta(days=1), "半月", 1, 1, "补配灭火器并复查接地电阻"),
        ("wo_9", "WO-202612-009", "嘉定汽车城园区半月周期巡检", "巡视", proj_sh.id, stations[3].id, [stations[3].id],
         "待完成", "正常", staff_users["staff04"].id, today, today + timedelta(days=2), "半月", 1, 1, "已接单待现场签到"),
        ("wo_10", "WO-202612-010", "徐汇滨江地下站排风与消防联动检查", "设备检查", proj_sh.id, stations[4].id, [stations[4].id],
         "待完成", "正常", staff_users["staff05"].id, today, today + timedelta(days=2), "半月", 1, 1, "地下车库消防烟感与摄像头核查"),
        # --- 已退回（等待管理员改派）---
        ("wo_11", "WO-202612-011", "嘉定站3#桩读卡器异常消缺", "消缺", proj_sh.id, stations[3].id, [stations[3].id],
         "已退回", "紧急", staff_users["staff09"].id, today, today + timedelta(days=1), "日", 1, 1, "屏幕闪烁需更换触控模组"),
        # --- 已完成（带完整 GPS 签到和现场留档照片）---
        ("wo_12", "WO-202612-012", "张江科学城12月上旬半月巡视", "巡视", proj_sh.id, stations[0].id, [stations[0].id],
         "已完成", "正常", staff_users["staff01"].id, today - timedelta(days=15), today - timedelta(days=14), "半月", 1, 1, "全站运行正常，已完成归档"),
        ("wo_13", "WO-202612-013", "虹桥枢纽12月上旬半月巡视", "巡视", proj_sh.id, stations[1].id, [stations[1].id],
         "已完成", "正常", staff_users["staff02"].id, today - timedelta(days=15), today - timedelta(days=14), "半月", 1, 1, "储能柜温控与监控画面正常"),
        ("wo_14", "WO-202612-014", "徐汇滨江站高压柜清扫与固件升级", "其他", proj_sh.id, stations[4].id, [stations[4].id],
         "已完成", "正常", staff_users["staff05"].id, today - timedelta(days=6), today - timedelta(days=5), "月", 1, 1, "配合厂商完成V3.5协议栈升级"),
        ("wo_15", "WO-202612-015", "松江高速站液冷管路防冻特巡", "特巡", proj_sh.id, stations[5].id, [stations[5].id],
         "已完成", "正常", staff_users["staff06"].id, today - timedelta(days=5), today - timedelta(days=4), "日", 1, 1, "保温层完好无渗液"),
        ("wo_16", "WO-202612-016", "南山科技园12月上旬半月巡视", "巡视", proj_sz.id, stations[6].id, [stations[6].id],
         "已完成", "正常", staff_users["staff11"].id, today - timedelta(days=14), today - timedelta(days=13), "半月", 1, 1, "液冷超充桩运行平稳"),
        ("wo_17", "WO-202612-017", "虎门服务区节前高峰保障特巡", "特巡", proj_sz.id, stations[7].id, [stations[7].id],
         "已完成", "正常", staff_users["staff12"].id, today - timedelta(days=4), today - timedelta(days=3), "日", 1, 1, "全站8把枪满载无告警"),
        ("wo_18", "WO-202612-018", "临港站临时施工停电配合", "其他", proj_sh.id, stations[2].id, [stations[2].id],
         "已取消", "正常", staff_users["staff03"].id, today - timedelta(days=2), today, "日", 1, 1, "市政施工改期取消"),
    ]

    for (
        wk, ono, oname, otype, pid, sid, sids, st_val, tst_val,
        insp_id, sdate, edate, freq, cycle_cnt, icnt, rmk
    ) in wo_defs:
        wo = WorkOrder(
            id=_uid(wk),
            order_no=ono,
            order_name=oname,
            order_type=otype,
            project_id=pid,
            station_id=sid,
            station_ids=sids,
            status=st_val,
            time_status=tst_val,
            inspector_id=insp_id,
            inspect_start_date=sdate,
            inspect_end_date=edate,
            inspect_frequency=freq,
            inspect_cycle_count=cycle_cnt,
            inspect_count=icnt,
            remark=rmk,
            reject_reason="今日需提交事假申请，无法按时到场，申请改派给机动组同事" if st_val == "已退回" else None,
            cancel_reason="场站施工排期调整" if st_val == "已取消" else None,
            created_by=u_admin.id,
            created_at=now - timedelta(days=2),
        )
        db.add(wo)
        await db.flush()

        total_sub = 1 if otype == "消缺" else (len(sids) * icnt if otype == "特巡" else len(sids) * cycle_cnt * icnt)
        for seq in range(1, total_sub + 1):
            sub_status = "已完成" if st_val == "已完成" else ("已取消" if st_val == "已取消" else ("巡检中" if wk == "wo_7" and seq == 1 else "待完成"))
            sub = WorkOrderSubtask(
                id=_uid(f"{wk}_sub_{seq}"),
                work_order_id=wo.id,
                station_id=sids[(seq - 1) % len(sids)],
                assignee_id=insp_id,
                sequence=seq,
                plan_date=sdate + timedelta(days=(seq - 1) % max(1, (edate - sdate).days + 1)),
                status=sub_status,
                is_locked=(sub_status == "已完成"),
                completed_at=now - timedelta(days=1) if sub_status == "已完成" else None,
            )
            db.add(sub)
            await db.flush()

            if sub_status == "已完成":
                rec = InspectionRecord(
                    id=_uid(f"{wk}_rec_{seq}"),
                    subtask_id=sub.id,
                    work_order_id=wo.id,
                    inspector_id=insp_id,
                    checkin_location="现场GPS定位签到通过（距场站中心14米）",
                    checkin_lat=31.2047,
                    checkin_lng=121.5912,
                    checkin_time=now - timedelta(days=1, hours=2),
                    checkout_location="现场GPS定位签退通过",
                    checkout_lat=31.2048,
                    checkout_lng=121.5913,
                    checkout_time=now - timedelta(days=1, hours=1),
                    content={
                        "categories": [
                            {"name": "外观与枪头", "status": "正常", "detail": "充电枪插针与温控正常，无烧蚀"},
                            {"name": "配电与温控", "status": "正常", "detail": "功率模块进风滤网干净，温升正常"},
                            {"name": "消防与监控", "status": "正常", "detail": "灭火器压力在绿区，球机枪机在线"},
                        ]
                    },
                    remark="现场各充电桩电气及消防监控指标正常，已清洁滤网并拍照归档。",
                    images=["/uploads/demo/inspection_ok.svg"],
                    abnormal_count=0,
                    status="已完成",
                )
                db.add(rec)
                await db.flush()
                for cat, iname in [("外观与枪头", "枪头插针及温感检测"), ("配电与温控", "功率模块进风滤网"), ("消防与监控", "站内灭火器压力表")]:
                    db.add(InspectionItem(record_id=rec.id, category=cat, item_name=iname, check_result="正常", remark="符合规范"))

    # 8. 故障记录（工人手机端上报，供平台管理员核查转消缺）
    fault_defs = [
        ("f_1", "FLT-202612-001", proj_sh.id, stations[0].id, piles[1].id, piles[1].asset_code, staff_users["staff01"].id,
         "危急", "功率模块过温", "张江2#直流快充桩B枪满载输出降额至30kW并报82℃过温告警，进风滤网积灰严重。", "核查通过"),
        ("f_2", "FLT-202612-002", proj_sh.id, stations[2].id, piles[9].id, piles[9].asset_code, staff_users["staff03"].id,
         "严重", "绝缘监测告警", "临港站2#快充桩启动充电前报直流母线绝缘阻抗偏低(88kΩ)，怀疑枪头受潮。", "待核查"),
        ("f_3", "FLT-202612-003", proj_sh.id, stations[5].id, piles[20].id, piles[20].asset_code, staff_users["staff06"].id,
         "危急", "BMS通信超时", "松江高速服务区1#液冷超充桩与部分新能源大巴握手阶段报CAN通信超时(E204)。", "待核查"),
        ("f_4", "FLT-202612-004", proj_sz.id, stations[6].id, piles[25].id, piles[25].asset_code, staff_users["staff11"].id,
         "严重", "液冷压力偏低", "南山科技园2#液冷桩报冷却液循环压力偏低告警，需排查接头微渗。", "待核查"),
        ("f_5", "FLT-202612-005", proj_sh.id, stations[3].id, piles[14].id, piles[14].asset_code, staff_users["staff04"].id,
         "一般", "屏幕触控异常", "嘉定园区3#桩屏幕偶发闪烁，扫码充电正常，建议例行巡检顺带更换备件。", "核查通过"),
        ("f_6", "FLT-202612-006", proj_sz.id, stations[7].id, piles[29].id, piles[29].asset_code, staff_users["staff12"].id,
         "一般", "短暂网络离线", "虎门服务区2#桩凌晨4G信号瞬断离线2分钟，目前已自行恢复正常。", "核查驳回"),
    ]
    for fk, fno, pid, sid, pile_id, acode, rep_id, flvl, fcat, fdesc, fstat in fault_defs:
        fr = FaultReport(
            id=_uid(fk),
            fault_no=fno,
            project_id=pid,
            station_id=sid,
            pile_id=pile_id,
            pile_asset_code=acode,
            reporter_id=rep_id,
            fault_level=flvl,
            fault_category=fcat,
            description=fdesc,
            images=["/uploads/demo/fault_sample.svg"],
            status=fstat,
            created_at=now - timedelta(hours=8),
        )
        db.add(fr)
        await db.flush()
        if fstat in ("核查通过", "核查驳回"):
            db.add(
                FaultVerification(
                    id=_uid(f"fv_{fk}"),
                    fault_id=fr.id,
                    verifier_id=u_admin.id,
                    verify_status=fstat,
                    verify_level=flvl,
                    verify_desc="现场复核属实，已生成待派消缺工单" if fstat == "核查通过" else "系运营商基站瞬断已恢复，予以驳回",
                    images=["/uploads/demo/verify_sample.svg"],
                )
            )

    # 9. 请假申请（郑凯提交待审请假，批准后可直接演示一键改派其名下工单；钱伟已批调休）
    db.add(
        LeaveRequest(
            id=_uid("leave_1"),
            user_id=staff_users["staff01"].id,
            project_id=proj_sh.id,
            station_id=stations[0].id,
            leave_type="事假",
            start_date=today,
            end_date=today + timedelta(days=1),
            reason="家中有急事申请请假一天，请调度管理员把未完成巡检单改派给机动组同事",
            status="待审批",
        )
    )
    db.add(
        LeaveRequest(
            id=_uid("leave_2"),
            user_id=staff_users["staff10"].id,
            project_id=proj_sh.id,
            station_id=stations[2].id,
            leave_type="调休",
            start_date=today - timedelta(days=1),
            end_date=today + timedelta(days=1),
            reason="周末应急抢修补休",
            status="已批准",
            approver_id=u_admin.id,
            approve_remark="同意调休",
        )
    )

    # 10. 消息中心
    msg_defs = [
        (u_admin.id, "工单退回提醒", "【退回待改派】嘉定站3#桩读卡器异常消缺被退回", "运维师傅郑凯退回了工单 WO-202612-011，请重新派给其他在岗师傅。", _uid("wo_11"), False,
         {"order_type": "消缺", "order_no": "WO-202612-011", "order_name": "嘉定站3#桩读卡器异常消缺", "project_name": proj_sh.project_name,
          "station_name": stations[3].station_name, "inspector_name": "郑凯", "inspect_date": str(today), "inspect_frequency": "日", "inspect_count": 1, "remark": "申请改派"}),
        (u_admin.id, "逾期工单提醒", "【逾期预警】临港物流站配电防雷与灭火器检查已逾期", "工单 WO-202612-008 已超计划截止日期，请督办周磊或改派处理。", _uid("wo_8"), False,
         {"order_type": "设备检查", "order_no": "WO-202612-008", "order_name": "临港物流站配电防雷与灭火器检查", "project_name": proj_sh.project_name,
          "station_name": stations[2].station_name, "inspector_name": "周磊", "inspect_date": str(today - timedelta(days=1)), "inspect_frequency": "半月", "inspect_count": 1, "remark": "超期未闭环"}),
        (staff_users["staff02"].id, "紧急工单提醒", "【新派工单】虹桥枢纽储能柜PCS例行设备检查", "平台管理员已向您派发新工单，请尽快在员工端接单。", _uid("wo_4"), False,
         {"order_type": "设备检查", "order_no": "WO-202612-004", "order_name": "虹桥枢纽储能柜PCS例行设备检查", "project_name": proj_sh.project_name,
          "station_name": stations[1].station_name, "inspector_name": "陈刚", "inspect_date": str(today), "inspect_frequency": "半月", "inspect_count": 1, "remark": "请及时接单"}),
    ]
    for uid, mtype, title, content, woid, is_r, payload in msg_defs:
        db.add(Message(user_id=uid, msg_type=mtype, title=title, content=content, work_order_id=woid, detail_payload=payload, is_read=is_r))

    # 11. 近 14 日趋势统计
    for d_off in range(13, -1, -1):
        sd = today - timedelta(days=d_off)
        tot = 16 + (d_off % 5)
        comp = tot - 2 - (d_off % 2)
        over = 1 if d_off % 4 == 0 else 0
        db.add(
            StatisticsDaily(
                stat_date=sd,
                project_id=proj_sh.id if d_off % 2 == 0 else proj_sz.id,
                station_id=stations[d_off % len(stations)].id,
                total_orders=tot,
                pending_orders=tot - comp,
                completed_orders=comp,
                overdue_orders=over,
                completion_rate=round(comp / tot * 100, 1),
                overdue_rate=round(over / tot * 100, 1),
                fault_total=3 + (d_off % 3),
                fault_verified=2 + (d_off % 2),
                energy_charge_kwh=round(24500.0 + d_off * 520.5, 1),
                energy_discharge_kwh=round(22100.0 + d_off * 460.2, 1),
                order_type_breakdown={"巡视": 6, "特巡": 3, "消缺": 4, "设备检查": 3, "其他": 1},
            )
        )

    # 12. 干净清晰的运维知识库手册
    kb_docs = [
        ("KB-FAULT-001", "直流快充桩功率模块过温故障排查手册", "故障案例库", "md",
         "故障现象：直流快充桩满载运行15至30分钟后降功率至30kW或报模块过温告警（大于等于78摄氏度）。\n常见原因：1. 进风口防尘滤网积灰堵塞导致风量下降；2. 柜顶散热风机转速异常或轴承卡死；3. 功率模块内部温度传感器漂移；4. 夏季高温超过35摄氏度且站内通风不良。\n标准排查步骤：第一步，断开交流总闸并挂牌验电，确认电容放电完成；第二步，拆洗或更换防尘滤网，清理风道灰尘；第三步，检查风机运转与转速信号，异常立即更换风机备件；第四步，上电满载复测30分钟，红外测温确认模块出风低于60摄氏度后恢复投运。",
         "总结直流快充模块过温告警的四大原因与断电清理、风机检测、满载复测四步排查流程。"),
        ("KB-FAULT-002", "液冷超充桩直流母线绝缘阻抗偏低诊断规范", "设备手册", "pdf",
         "告警条件：绝缘监测仪检测到正负母线对地绝缘阻值低于100千欧（危急阈值低于50千欧）时禁止闭合接触器。\n排查流程：第一步，断开充电枪线测量桩内母排绝缘，先区分故障在桩体侧还是枪线车端侧；第二步，重点检查液冷充电枪头密封圈有无进水、凝露或冷却液微渗；第三步，排查防雷SPD模块是否击穿漏电；第四步，使用500V兆欧表逐段复测至绝缘阻值大于10兆欧后方可恢复供电。",
         "指导一线师傅快速区分桩侧与枪线侧绝缘故障，覆盖凝露、冷却液微渗与防雷模块排查。"),
        ("KB-SOP-001", "高温、寒潮与节假日高峰期专项特巡作业指导书", "SOP知识库", "docx",
         "触发条件：当气象预警发布35摄氏度以上高温、5摄氏度以下寒潮或节假日高速车流高峰时，系统自动提醒发起专项特巡。\n重点检查项：1. 高温工况重点检查液冷主机冷却液压力、模块散热风机及配电柜母排红外温升；2. 寒潮工况重点检查储能空调加热除湿状态、电芯温差不超过5摄氏度及户外枪头防凝露；3. 高峰保障提前核查高负荷大功率超充枪头锁止机构及备用枪线；4. 核查站内灭火器压力表绿区与监控球机枪机在线状态。",
         "明确高温、寒潮与用电高峰期专项特巡的触发标准、温控阈值及必检清单。"),
        ("KB-MANUAL-001", "新能源重卡与大巴BMS握手通信超时(E204)处理指南", "设备手册", "pdf",
         "故障定义：充电桩与车辆BMS握手阶段报E204通信超时。\n常见诱因：辅助电源12V与24V切换继电器触点氧化、CC1导引电压偏移、CAN总线120欧终端电阻虚接或国标协议栈版本不兼容。\n处理步骤：第一步，检查并紧固充电枪航空插头针脚，测量CC1导引电压；第二步，复测CAN总线终端电阻与差分波形；第三步，升级桩控板固件至GB/T 27930-2023兼容版本并实车复测。",
         "解析大功率直流桩BMS握手超时E204的辅助电源、导引电压与CAN通信排查步骤。"),
        ("KB-RULE-001", "充电桩半月周期巡检与工单排班管理规范", "运维制度", "md",
         "周期巡检标准：所有正式投运光储充场站默认执行每半个月一次例行全面巡检，站点距离上次巡检满15天时系统自动提醒生成半月巡检工单。\n工单拆单规则：周期巡检与设备检查按站点数量乘以周期乘以频次计算任务数；特巡按站点数量乘以巡检次数计算；消缺工单固定生成1个专项任务。\n异常重排原则：员工请假或工单逾期改派时，系统自动锁定已完成任务，仅改派未完成部分，保障运维记录真实可追溯。",
         "规定场站每半个月一次周期巡检制度、五类工单任务计算公式及请假重排锁定规范。"),
    ]
    for code, title, cat, ftype, text, summ in kb_docs:
        db.add(
            AIKnowledgeBase(
                id=_uid(code),
                doc_code=code,
                title=title,
                category=cat,
                file_type=ftype,
                content_text=text,
                summary=summ,
                chunks_json=[{"chunk_id": f"{code}-1", "text": text}],
                dept_scope="all",
                allowed_roles=["ROLE_PLATFORM_ADMIN", "ROLE_PROJECT_ADMIN", "ROLE_STATION_ADMIN", "ROLE_FIELD_STAFF"],
                uploaded_by=u_admin.id,
            )
        )

    # 13. Prompt 模板、字典、业务参数（新增半月周期与高温/高峰预警阈值）、定时任务
    for pcode, pname, aname, sp, up in [
        ("PROMPT_SCHEDULER", "智能排班解释模板", "work_order_scheduler", "用简洁纯中文解释推荐排班方案，严禁Markdown符号。", "{plans}"),
        ("PROMPT_DIAGNOSIS", "智能故障诊断模板", "fault_diagnosis", "用简洁纯中文总结故障根因与排查步骤，严禁Markdown符号。", "{description}"),
        ("PROMPT_REPORT", "运维运营报告模板", "report_orchestrator", "汇总六大模块输出简洁中文运营简报。", "{sections}"),
    ]:
        db.add(AIPromptTemplate(id=_uid(pcode), template_code=pcode, template_name=pname, agent_name=aname, system_prompt=sp, user_prompt_template=up))

    for dtype, dlabel, dval, sort in [
        ("work_order_type", "巡视", "巡视", 1), ("work_order_type", "特巡", "特巡", 2),
        ("work_order_type", "消缺", "消缺", 3), ("work_order_type", "设备检查", "设备检查", 4), ("work_order_type", "其他", "其他", 5),
        ("inspect_frequency", "每半月一次", "半月", 1), ("inspect_frequency", "每周一次", "周", 2),
        ("inspect_frequency", "每日一次", "日", 3), ("inspect_frequency", "每月一次", "月", 4),
    ]:
        db.add(SysDict(dict_type=dtype, dict_label=dlabel, dict_value=dval, sort_order=sort))

    for pkey, pname, pval, ver, cat, desc in [
        ("work_order_rules", "派单与周期巡检规则", {
            "supported_types": ["巡视", "特巡", "消缺", "设备检查", "其他"],
            "periodic_cycle_days": 15,
            "max_daily_subtasks_per_staff": 6,
            "max_replan_count": 3,
            "lock_completed_on_replan": True,
        }, "v1.0.0", "rule", "每半个月一次周期巡检、单人日接单上限与重排锁定规则"),
        ("inspection_rules", "巡检签到与预警规则", {
            "frequencies": ["半月", "周", "日", "月"],
            "gps_max_distance_meters": 500,
            "high_temp_alert_c": 35,
            "low_temp_alert_c": 5,
            "peak_load_alert_pct": 85,
            "require_photo_on_abnormal": True,
            "remark_max_length": 200,
        }, "v1.0.0", "rule", "GPS 围栏偏差与高温/寒潮/高峰特巡自动预警阈值"),
        ("reminder_rules", "工单提醒规则", {
            "due_soon_hours": 12,
            "channels": ["in_app", "feishu"],
        }, "v1.0.0", "system", "快到期工单提醒提前时间"),
        ("ai_switches", "AI 智能调度与辅助开关", {
            "ai_enabled": True,
            "require_human_confirmation": True,
            "auto_special_patrol_advisory": True,
            "llm_fallback_enabled": True,
        }, "v1.0.0", "ai", "人工确认与自动特巡预警开关"),
    ]:
        db.add(SysParam(param_key=pkey, param_name=pname, param_value=pval, rule_version=ver, category=cat, description=desc, updated_by="admin"))

    from app.services.inspection_templates import DEFAULT_INSPECTION_TEMPLATES
    db.add(
        SysParam(
            param_key="inspection_templates",
            param_name="五类工单专属巡检检查模板",
            param_value=DEFAULT_INSPECTION_TEMPLATES,
            rule_version="v1.0.0",
            category="rule",
            description="巡视/特巡/消缺/设备检查/其他五类工单现场检查项、判定标准与异常必拍配置",
            updated_by="admin",
        )
    )

    for jcode, jname, cron, handler in [
        ("JOB_OVERDUE_SCAN", "快到期及逾期工单定时检测推送", "*/15 * * * *", "scan_due_and_overdue_work_orders"),
        ("JOB_DAILY_REPORT", "日运营简报自动生成 (T+1 02:00)", "0 2 * * *", "generate_daily_ops_report"),
        ("JOB_WEEKLY_REPORT", "周运维分析报告自动生成 (周一 03:00)", "0 3 * * 1", "generate_weekly_ops_report"),
        ("JOB_MONTHLY_REPORT", "月度深度报告自动生成 (每月1日 04:00)", "0 4 1 * *", "generate_monthly_ops_report"),
    ]:
        db.add(ScheduledJob(job_code=jcode, job_name=jname, cron_expr=cron, handler_name=handler))

    # 14. 预置 2 份干净整洁的运营报告（方便直接体验历史对比）
    rep_content_1 = {
        "overview": {
            "summary": "本周覆盖华东、大湾区两大片区共 8 座光储充场站、32 台充电桩，累计运维工单 18 单，整体设备在线率 87.5%，待派单 3 单待调度下发。",
            "kpis": {"total_orders": 18, "completed_orders": 6, "completion_rate": 33.3, "overdue_rate": 5.6, "online_rate": 87.5, "fault_verify_rate": 50.0},
        },
        "charge_discharge": {
            "summary": "统计周期内日均充电量 27,840 kWh，储能削峰放电 25,110 kWh，综合转换效率 90.2%，预计日均峰谷套利收益 2,480 元。",
            "peak_power_kw": 1920.0,
            "avg_soc_pct": 68.5,
            "avg_soh_pct": 97.6,
        },
        "device_diagnosis": {
            "summary": "张江2#直流桩因进风滤网积灰触发82℃过温降额，松江高速1#液冷桩出现BMS通信超时告警，其余28台充电桩运行平稳。",
            "health_score": 89.5,
        },
        "anomalies": [
            {"level": "危急", "station": "张江科学城光储超充站", "detail": "2#桩模块过温告警，已生成待派消缺工单等待派人"},
            {"level": "高", "station": "松江沪昆高速服务区超充站", "detail": "受寒潮与车流高峰叠加影响，建议尽快下发专项特巡"},
            {"level": "高", "station": "临港新片区物流快充站", "detail": "站点灭火器台账显示为“无”，需尽快补配并登记生产日期"},
        ],
        "root_cause": "冬季高峰满载叠加防尘滤网积灰是过温告警主因；高速服务区大巴车型混用导致偶发BMS握手超时。",
        "suggestions": [
            "优先通过 AI 一键派单将张江2#桩消缺单指派给张江驻点高压电工李明或机动组孙涛，预计2小时内恢复满功率。",
            "对华东片区已满15天的4座场站下发半月周期巡检工单，同步安排松江高速站与虹桥枢纽站高峰特巡。",
            "对临港物流站尽快补配2具4kg干粉灭火器并在资产台账中录入规格与生产日期。",
        ],
        "trend": "预计未来一周气温偏低叠加早晚充电高峰，高功率超充站负荷上升约 12%，建议保持特巡预警开启。",
    }
    db.add(
        AIReport(
            id=_uid("rep_weekly_current"),
            report_no="RPT-WEEKLY-202612W3",
            title="2026年12月第3周 充电桩与储能周运维分析报告",
            report_type="weekly",
            project_id=proj_sh.id,
            period_start=today - timedelta(days=7),
            period_end=today,
            content=rep_content_1,
            markdown_text="本周覆盖8座场站、32台桩，运行平稳，建议优先处理张江2#桩消缺与华东半月例行巡检。",
            push_channels=["in_app", "feishu"],
            status="completed",
            created_by=u_admin.id,
        )
    )
    rep_content_2 = dict(rep_content_1)
    rep_content_2["overview"] = {
        "summary": "上周累计运维工单 15 单，完成率 86.7%，设备在线率 93.8%，整体运行健康度优秀。",
        "kpis": {"total_orders": 15, "completed_orders": 13, "completion_rate": 86.7, "overdue_rate": 0.0, "online_rate": 93.8, "fault_verify_rate": 100.0},
    }
    rep_content_2["device_diagnosis"] = {"summary": "上周全平台设备温升与绝缘指标整体正常。", "health_score": 94.0}
    db.add(
        AIReport(
            id=_uid("rep_weekly_prev"),
            report_no="RPT-WEEKLY-202612W2",
            title="2026年12月第2周 充电桩与储能周运维分析报告",
            report_type="weekly",
            project_id=proj_sh.id,
            period_start=today - timedelta(days=14),
            period_end=today - timedelta(days=7),
            content=rep_content_2,
            markdown_text="上周累计运维工单15单，完成率86.7%，整体设备运行健康度94分。",
            push_channels=["in_app"],
            status="completed",
            created_by=u_admin.id,
            created_at=now - timedelta(days=7),
        )
    )

    db.add(
        OperationLog(
            log_type="rule_change",
            module="rule_center",
            action="初始化运维规则（每半月周期巡检 + 高温/寒潮/高峰特巡自动预警）",
            operator_id=u_admin.id,
            operator_name=u_admin.real_name,
            target_id="work_order_rules",
            detail={"periodic_cycle_days": 15, "high_temp_alert_c": 35},
        )
    )
    await db.commit()
