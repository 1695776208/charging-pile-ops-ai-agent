from __future__ import annotations

import copy
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import SysParam

TEMPLATE_ORDER = ["巡视", "特巡", "消缺", "设备检查", "其他"]

DEFAULT_INSPECTION_TEMPLATES: dict[str, dict[str, Any]] = {
    "巡视": {
        "order_type": "巡视",
        "template_name": "半月周期日常巡视标准检查单",
        "description": "适用于每半个月（15天）例行全站巡视，覆盖站区安全、桩体外观、枪头枪线、风道滤网与消防监控。",
        "items": [
            {"category": "站区环境", "item_name": "站区环境与安全通道", "check_standard": "场站无积水杂物、防撞柱与车位地锁完好、安全警示标识清晰", "require_photo": False},
            {"category": "外观与显示", "item_name": "桩体外观与显示屏完好性", "check_standard": "外壳无变形渗水、屏幕显示清晰无花屏、急停按钮处于复位状态", "require_photo": False},
            {"category": "枪头与枪线", "item_name": "充电枪头插针及电子锁止", "check_standard": "插针无烧蚀氧化、枪线无开裂破损、枪头温感与电子锁止可靠", "require_photo": True},
            {"category": "配电与温控", "item_name": "功率模块防尘滤网与散热风道", "check_standard": "进风口防尘滤网无严重积灰、散热风机运转平稳无异响", "require_photo": True},
            {"category": "消防安全", "item_name": "站内灭火器气压与有效期", "check_standard": "压力表指针位于绿区、铅封完好、未超过检修与报废年限", "require_photo": True},
            {"category": "安防监控", "item_name": "监控球机/枪机画面与照明", "check_standard": "站内摄像头在线无遮挡、夜间照明灯具完好", "require_photo": False},
        ],
    },
    "特巡": {
        "order_type": "特巡",
        "template_name": "高温/寒潮与充电高峰专项特巡检查单",
        "description": "适用于 ≥35℃ 高温、≤5℃ 寒潮或节假日高速充电高峰期重点保障，聚焦温升、液冷与储能安全。",
        "items": [
            {"category": "红外测温", "item_name": "枪头与配电母排红外测温", "check_standard": "高峰满载下枪头温升 ≤50℃，母排及接线端子无异常过热点", "require_photo": True},
            {"category": "散热与温控", "item_name": "散热风机与功率模块满载温控", "check_standard": "连续满载运行下模块出风 ≤60℃，无热降额或过温保护告警", "require_photo": True},
            {"category": "液冷系统", "item_name": "液冷管路压力与防凝露排查", "check_standard": "冷却液循环压力在绿区、快速接头无微渗、寒潮工况无凝露结霜", "require_photo": True},
            {"category": "储能保障", "item_name": "储能柜空调与电芯温差检查", "check_standard": "储能空调制冷/加热除湿运行正常，电芯最高与最低温差 ≤5℃", "require_photo": True},
            {"category": "高峰保供", "item_name": "高负荷大功率枪头锁止与备用枪", "check_standard": "热门超充车位枪头锁止顺畅无卡滞，站内应急备用枪线完好", "require_photo": False},
        ],
    },
    "消缺": {
        "order_type": "消缺",
        "template_name": "突发故障消缺与带载验收检查单",
        "description": "适用于故障核查通过转入的消缺工单，严格执行断电验电、根因处置、绝缘复测与 30 分钟满载验收。",
        "items": [
            {"category": "安全准备", "item_name": "断电挂牌验电安全确认", "check_standard": "已断开交流上级断路器、悬挂检修警示牌并完成电容放电验电", "require_photo": True},
            {"category": "根因定位", "item_name": "故障根因复测与部位定位", "check_standard": "现场复现或仪器检测确认故障根因（过温/绝缘/BMS通信/液冷等）", "require_photo": True},
            {"category": "修复留证", "item_name": "故障清理与备件更换记录", "check_standard": "已完成滤网风道清灰或更换风机/模块/枪线备件并紧固电气接线", "require_photo": True},
            {"category": "电气复测", "item_name": "直流母线与枪线绝缘阻值复测", "check_standard": "使用 500V 兆欧表分段复测正负母线及枪线对地绝缘阻值 >10MΩ", "require_photo": True},
            {"category": "投运验收", "item_name": "30分钟带载试充与复位投运", "check_standard": "上电自检无告警，实车或假负载满载复测 30 分钟温升正常后恢复投运", "require_photo": True},
        ],
    },
    "设备检查": {
        "order_type": "设备检查",
        "template_name": "专项电气与储能设备深度体检检查单",
        "description": "适用于周期性深度预防试验与设备体检，覆盖绝缘精度、防雷接地、配电紧固、储能 PCS 及固件核对。",
        "items": [
            {"category": "绝缘测试", "item_name": "直流母线绝缘监测精度校验", "check_standard": "绝缘监测仪自检通过、无误报漏报，母线对地绝缘阻值达标", "require_photo": True},
            {"category": "防雷接地", "item_name": "防雷 SPD 状态与接地电阻测试", "check_standard": "交直流防雷模块指示窗均呈绿色，桩体及配电接地电阻 ≤4Ω", "require_photo": True},
            {"category": "配电检查", "item_name": "配电柜电气紧固与端子测温", "check_standard": "主断路器、接触器与铜排螺栓无松动氧化变色，温升正常", "require_photo": True},
            {"category": "储能体检", "item_name": "储能 PCS 运行状态与告警日志", "check_standard": "PCS 无未闭环严重告警，充放电转换效率及 SOC/SOH 读数正常", "require_photo": False},
            {"category": "协议固件", "item_name": "桩控板国标协议栈与固件核对", "check_standard": "核对 GB/T 27930-2023 协议兼容性及最新稳定固件版本号", "require_photo": False},
            {"category": "消防监控", "item_name": "消防烟感联动与监控录像核查", "check_standard": "站内烟感/温感告警联动正常，监控存储回放天数符合合规要求", "require_photo": False},
        ],
    },
    "其他": {
        "order_type": "其他",
        "template_name": "专项配合与现场通用作业检查单",
        "description": "适用于停电施工配合、场站升级改造或厂商联调等其他专项工单。",
        "items": [
            {"category": "安全交底", "item_name": "现场安全交底与作业边界确认", "check_standard": "停送电范围明确、现场警示围挡与个人劳保防护用品佩戴到位", "require_photo": False},
            {"category": "作业执行", "item_name": "专项作业内容完成度核验", "check_standard": "按工单备注要求逐项完成施工配合、升级改造或厂商联调任务", "require_photo": True},
            {"category": "恢复投运", "item_name": "作业后站容清理与恢复供电", "check_standard": "工具清点无遗留、设备通电自检正常、恢复场站对外运营", "require_photo": True},
        ],
    },
}


async def load_all_inspection_templates(db: AsyncSession) -> tuple[dict[str, dict[str, Any]], str]:
    """Load all 5 work-order inspection templates from SysParam with built-in defaults fallback."""
    param = (await db.execute(select(SysParam).where(SysParam.param_key == "inspection_templates"))).scalar_one_or_none()
    merged = copy.deepcopy(DEFAULT_INSPECTION_TEMPLATES)
    version = "v1.0.0"
    if param and isinstance(param.param_value, dict):
        version = param.rule_version or "v1.0.0"
        for otype, cfg in param.param_value.items():
            if isinstance(cfg, dict) and isinstance(cfg.get("items"), list):
                merged[otype] = {
                    "order_type": otype,
                    "template_name": cfg.get("template_name") or merged.get(otype, {}).get("template_name", f"{otype}标准检查单"),
                    "description": cfg.get("description") or merged.get(otype, {}).get("description", ""),
                    "items": cfg["items"],
                }
    return merged, version


async def get_template_for_order_type(db: AsyncSession, order_type: str) -> dict[str, Any]:
    templates, version = await load_all_inspection_templates(db)
    tpl = templates.get(order_type) or templates["巡视"]
    return {**tpl, "rule_version": version}
