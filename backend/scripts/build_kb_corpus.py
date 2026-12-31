"""Build an authentic, multi-format industrial knowledge base corpus for the
Charging Pile & Optical-Storage-Charging O&M AI Agent platform.

Generates 22 real enterprise documents under `backend/data/kb_corpus/`:
  - 5 multi-page Chinese PDFs (with page headers/footers & bordered tables)
  - 3 Word (.docx) documents with embedded tables
  - 3 multi-sheet Excel (.xlsx) workbooks (45 fault codes + 20 spare parts + RBAC admin pricing)
  - 11 long-form Markdown (.md) operational SOPs, fault post-mortems & policies
  - `corpus_manifest.json` metadata index (includes version conflict & RBAC test docs)

Usage:
    cd backend
    python scripts/build_kb_corpus.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from docx import Document as DocxDocument
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

BASE_DIR = Path(__file__).resolve().parents[1]
CORPUS_DIR = BASE_DIR / "data" / "kb_corpus"

ALL_ROLES = [
    "ROLE_PLATFORM_ADMIN",
    "ROLE_PROJECT_ADMIN",
    "ROLE_STATION_ADMIN",
    "ROLE_FIELD_STAFF",
]
ADMIN_ONLY_ROLES = ["ROLE_PLATFORM_ADMIN", "ROLE_PROJECT_ADMIN"]
STATION_MGMT_ROLES = [
    "ROLE_PLATFORM_ADMIN",
    "ROLE_PROJECT_ADMIN",
    "ROLE_STATION_ADMIN",
]


def _register_zh_font() -> str:
    candidates = [
        ("SimHei", r"C:\Windows\Fonts\simhei.ttf"),
        ("STZHONGS", r"C:\Windows\Fonts\STZHONGS.TTF"),
        ("SimSun", r"C:\Windows\Fonts\simsun.ttc"),
        ("MSYH", r"C:\Windows\Fonts\msyh.ttc"),
    ]
    for name, path in candidates:
        if os.path.exists(path):
            try:
                if path.lower().endswith(".ttc"):
                    pdfmetrics.registerFont(TTFont(name, path, subfontIndex=0))
                else:
                    pdfmetrics.registerFont(TTFont(name, path))
                return name
            except Exception:
                continue
    return "Helvetica"


FONT_NAME = _register_zh_font()


def _make_pdf(
    out_path: Path,
    doc_title: str,
    doc_code: str,
    sections: list[dict[str, Any]],
) -> None:
    """Render a realistic multi-page enterprise PDF with headers, footers, sections, and tables."""
    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=doc_title,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ZhTitle",
        parent=styles["Title"],
        fontName=FONT_NAME,
        fontSize=15,
        leading=21,
        spaceAfter=8,
        textColor=colors.HexColor("#102A43"),
    )
    h1_style = ParagraphStyle(
        "ZhH1",
        parent=styles["Heading1"],
        fontName=FONT_NAME,
        fontSize=12,
        leading=17,
        spaceBefore=10,
        spaceAfter=5,
        textColor=colors.HexColor("#1D4E89"),
    )
    h2_style = ParagraphStyle(
        "ZhH2",
        parent=styles["Heading2"],
        fontName=FONT_NAME,
        fontSize=10.5,
        leading=15,
        spaceBefore=7,
        spaceAfter=4,
        textColor=colors.HexColor("#243B53"),
    )
    body_style = ParagraphStyle(
        "ZhBody",
        parent=styles["Normal"],
        fontName=FONT_NAME,
        fontSize=9.2,
        leading=14.5,
        spaceAfter=5,
    )
    cell_style = ParagraphStyle(
        "ZhCell",
        parent=styles["Normal"],
        fontName=FONT_NAME,
        fontSize=8.0,
        leading=11.5,
    )
    cell_hdr_style = ParagraphStyle(
        "ZhCellHdr",
        parent=cell_style,
        textColor=colors.white,
    )

    story: list[Any] = [
        Paragraph(doc_title, title_style),
        Paragraph(f"文档编号：{doc_code} | 适用范围：光储充一体化场站运维工程部 | 受控文件", body_style),
        Spacer(1, 4 * mm),
    ]

    for sec in sections:
        story.append(Paragraph(sec["heading"], h1_style))
        for p in sec.get("paragraphs", []):
            story.append(Paragraph(p, body_style))
        for sub in sec.get("subsections", []):
            story.append(Paragraph(sub["heading"], h2_style))
            for p in sub.get("paragraphs", []):
                story.append(Paragraph(p, body_style))
        for tbl in sec.get("tables", []):
            headers = tbl["headers"]
            rows = tbl["rows"]
            col_widths = tbl.get("col_widths")
            if col_widths:
                col_widths = [w * mm for w in col_widths]
            data = [[Paragraph(str(h), cell_hdr_style) for h in headers]]
            for r in rows:
                data.append([Paragraph(str(c), cell_style) for c in r])
            table = Table(data, colWidths=col_widths, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D4E89")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#BCCCDC")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F4F8")]),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(Spacer(1, 2 * mm))
            story.append(table)
            story.append(Spacer(1, 3 * mm))

    def _on_page(canvas, _doc):
        canvas.saveState()
        canvas.setFont(FONT_NAME, 7.5)
        canvas.setFillColor(colors.HexColor("#627D98"))
        canvas.drawString(16 * mm, A4[1] - 12 * mm, f"{doc_code}  {doc_title}")
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, f"第 {_doc.page} 页")
        canvas.restoreState()

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)


def _make_docx(out_path: Path, title: str, sections: list[dict[str, Any]]) -> None:
    doc = DocxDocument()
    doc.add_heading(title, level=0)
    for sec in sections:
        doc.add_heading(sec["heading"], level=1)
        for p in sec.get("paragraphs", []):
            doc.add_paragraph(p)
        for tbl in sec.get("tables", []):
            headers = tbl["headers"]
            rows = tbl["rows"]
            table = doc.add_table(rows=1 + len(rows), cols=len(headers))
            for c_idx, h in enumerate(headers):
                table.rows[0].cells[c_idx].text = str(h)
            for r_idx, row in enumerate(rows, start=1):
                for c_idx, val in enumerate(row):
                    table.rows[r_idx].cells[c_idx].text = str(val)
    doc.save(str(out_path))


def _make_xlsx(out_path: Path, sheets: list[dict[str, Any]]) -> None:
    wb = Workbook()
    first = True
    for sh in sheets:
        ws = wb.active if first else wb.create_sheet(title=sh["name"])
        first = False
        ws.title = sh["name"]
        ws.append(sh["headers"])
        for row in sh["rows"]:
            ws.append(row)
    wb.save(str(out_path))


def build_all() -> list[dict[str, Any]]:
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []

    # =========================================================================
    # PART 1: 5 Real Complex Multi-Page PDFs (with tables, headers & footers)
    # =========================================================================
    pdf1 = CORPUS_DIR / "01_GBT18487_直流充电机安全与绝缘规范_v2.0.pdf"
    _make_pdf(
        pdf1,
        "GB/T 18487.1-2023 直流充电机电气安全、绝缘监测与导引控制规范",
        "KB-PDF-001",
        [
            {
                "heading": "1. 直流充电系统绝缘监测分级阈值与动作要求",
                "paragraphs": [
                    "依据国家标准 GB/T 18487.1-2023（模式4直流传导充电系统），为防止高压直流（200V-1000V DC）触电及漏电起火，非车载充电机在能量传输前必须执行绝缘自检，能量传输过程中必须持续进行动态绝缘监测。",
                    "绝缘监测仪（IMD）实时检测直流正母线对保护地（DC+ 对 PE）与直流负母线对保护地（DC- 对 PE）的绝缘电阻，取两者较小值记为 R_imd，并按最高允许充电电压 U_imd 计算比绝缘阻值（单位：Ω/V）。",
                    "当触发严重绝缘故障停机时，充电机必须在 1 秒内断开主直流接触器（K1/K2），并启动内部泄放电路，在 1 秒内将直流输出端残余电压泄放至 60V DC 以下（安全特低电压），防止人员拔枪触电。",
                ],
                "tables": [
                    {
                        "headers": ["绝缘状态等级", "比绝缘阻值 R_imd 判定范围", "示例(750V平台)", "系统强制动作与运维处置"],
                        "col_widths": [30, 44, 28, 76],
                        "rows": [
                            ["安全正常", "R > 500 Ω/V", "> 375 kΩ", "绝缘状态良好，允许闭合主接触器正常充电。"],
                            ["一级预警(绝缘偏低)", "100 Ω/V < R ≤ 500 Ω/V", "75 kΩ ~ 375 kΩ", "后台上报绝缘偏低预警，记录站点湿度/枪头凝露情况，完成后安排停机复测。"],
                            ["严重故障(硬停机)", "R ≤ 100 Ω/V", "≤ 75 kΩ", "禁止启动或立即停止充电，断开 K1/K2 主接触器，1 秒内泄放输出电压至 < 60V DC，锁定枪位派消缺工单。"],
                            ["桩体维修验收标准", "断枪后 500V 兆欧表测母排", "≥ 10 MΩ", "更换绝缘板/密封圈/SPD 后，需 500V 兆欧表实测桩侧对地绝缘 ≥ 10 MΩ 方可恢复投运。"],
                        ],
                    }
                ],
            },
            {
                "heading": "2. 控制导引电路（CP / CC1 / CC2）电压与状态机规范",
                "paragraphs": [
                    "控制导引电路是充电桩与电动汽车之间握手与安全联锁的神经中枢。直流充电使用 CC1（桩端检测点）和 CC2（车端检测点）进行物理连接确认；交流充电及兼容导引回路采用 CP 导引电压 12V → 9V → 6V 阶梯跃迁并叠加 1kHz PWM 占空比信号通告最大供电电流。",
                    "现场排查插枪不识别、无法启动充电时，必须优先使用万用表测量检测点1（CP 或 CC1）稳态电压，快速区分是物理插针虚接、电子锁未锁止还是车端 S2 开关未闭合。",
                ],
                "tables": [
                    {
                        "headers": ["导引电压状态", "检测点电压(稳态/PWM峰值)", "物理与逻辑含义", "异常排查重点"],
                        "col_widths": [28, 36, 52, 62],
                        "rows": [
                            ["12V 待机状态", "+12V DC（无PWM）", "充电枪未插车或导引线开路，充电机无输出。", "若已插枪仍为12V，检查枪头CP/CC针脚退针、氧化或线缆断芯。"],
                            ["9V 已连接状态", "+9V（或+9V 1kHz PWM）", "物理插枪可靠确认，进入握手与参数配置阶段。", "若长期卡在9V不降6V，重点查车端S2开关、电池低温禁止充电或BMS故障。"],
                            ["6V 允许充电", "+6V（1kHz PWM调制）", "车端准备就绪，允许闭合主接触器进入能量传输。", "电压波动超 ±0.8V 会触发异常停机，检查PE保护地线是否虚接。"],
                            ["直流 CC1 确认", "未连接 12V / 半连 6V / 完全连接 4V", "直流枪机械锁开关 S3 闭合后 CC1 分压至 4V，确认完全插紧。", "枪头机械按钮卡滞导致 S3 断开时，CC1 跳回 6V 会立即中断直流输出。"],
                        ],
                    }
                ],
            },
            {
                "heading": "3. 电子锁、急停回路与防倒灌安全要求",
                "paragraphs": [
                    "直流充电枪电子锁（Lock+/Lock-）必须在绝缘检测前完成锁止并反馈锁止信号；充电电流大于 5A 或直流电压高于 60V 时，严禁强行解锁拔枪。若电子锁电机卡滞导致充完无法拔枪，运维人员必须先确认桩体已断电、直流电压降至 60V 以下，再使用枪体底部机械应急拉环手动解锁。",
                    "站内急停按钮（红色蘑菇头）串接在主接触器控制线圈的硬件干接点回路中，按下急停必须在 100ms 内硬切断主接触器供电，不受主控板软件死机影响。",
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-PDF-001",
        "title": "GB/T 18487.1-2023 直流充电机电气安全与绝缘监测规范",
        "category": "设备手册",
        "file_path": pdf1.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    pdf2 = CORPUS_DIR / "02_GBT27930_BMS通信协议与故障码速查手册_v2.0.pdf"
    _make_pdf(
        pdf2,
        "GB/T 27930-2023 直流充电机与 BMS 数字通信协议及超时故障码速查手册",
        "KB-PDF-002",
        [
            {
                "heading": "1. GB/T 27930 四阶段交互时序与 5 秒超时机制",
                "paragraphs": [
                    "GB/T 27930 规定非车载直流充电机与车辆 BMS 通过 CAN 2.0B 总线（波特率 250kbps，扩展帧 29 位标识符）完成四个阶段交互：充电握手阶段（CHM/BHM/CRM/BRM）、参数配置阶段（BCP/CTS/CML/BRO/CRO）、充电阶段（BCL/BCS/CCS/BSM）及充电结束阶段（BST/CST/BSD/CSD）。",
                    "各周期报文默认发送间隔为 50ms 至 250ms。若任意一方在连续 5 秒（部分高实时需求报文 BCL 为 1 秒）内未收到对方合法帧，即判定为 BMS 通信超时：桩端发送 CEM（充电机错误报文），车端发送 BEM（BMS 错误报文），并立即安全停机。",
                ],
            },
            {
                "heading": "2. CEM / BEM 通信超时故障码全量对照表",
                "paragraphs": [
                    "下表为直流快充运维现场最常出现的 GB/T 27930 通信超时错误报文定位表，排查时需结合 CAN 分析仪（PCAN/ZCAN）抓取最后一帧正常报文。",
                ],
                "tables": [
                    {
                        "headers": ["错误代码", "报文阶段", "超时含义", "高频根因", "现场标准排查动作"],
                        "col_widths": [24, 22, 36, 44, 52],
                        "rows": [
                            ["CEM-BRM", "握手辨识", "桩端 5s 未收到车端 BRM 辨识报文", "多帧传输 TP.CM/TP.DT 丢包或低压辅电 12V/24V 跌落", "用 CAN 分析仪查充电机是否回复 CTS 流控帧；测 Aux+/Aux- 辅电纹波。"],
                            ["CEM-BCP", "参数配置", "桩端 5s 未收到电池充电参数 BCP", "车端绝缘自检未过或动力电池温度越限拒绝充电", "查看仪表盘故障灯，确认是否为车辆自身热管理锁止，换车交叉复测。"],
                            ["CEM-BRO", "参数配置", "桩端 5s/60s 未收到车端准备就绪 BRO(0xAA)", "车辆主继电器未闭合或预充失败", "核查充电机输出端与电池端压差是否超过 20V，排查预充电阻。"],
                            ["CEM-BCS", "能量传输", "桩端 5s 未收到电池总状态 BCS", "功率模块高频开关引发 CAN 共模干扰导致帧错", "检查 CAN 屏蔽层单端接地，示波器测 CAN_H/CAN_L 波形过冲。"],
                            ["CEM-BCL", "能量传输", "桩端 1s 未收到实时需求报文 BCL", "高压线束与通信线并行走线串扰或枪针松动", "紧固 S+/S- 通信针脚，测 CAN 终端电阻是否偏离 60Ω。"],
                            ["CEM-BST", "充电结束", "桩端 5s 未收到车端中止报文 BST", "车端异常掉电或 BMS 死机复位", "检查辅助电源供电继电器触点是否氧化抖动。"],
                            ["CEM-BSD", "充电结束", "桩端 5s 未收到车端统计报文 BSD", "非致命尾包超时，偶发于老旧国标 2011 车型", "记录 VIN 车型，升级桩控板固件兼容旧版尾包容忍策略。"],
                            ["BEM-CRM00", "握手阶段", "车端 5s 未收到桩端 CRM(0x00)", "桩控板 CAN 收发器 TJA1042 损坏或波特率异常", "断电测桩端 CAN_H 与 CAN_L 间阻值应为 120Ω，异常换通信板。"],
                            ["BEM-CRMAA", "握手阶段", "车端 5s 未收到桩端辨识确认 CRM(0xAA)", "桩端未解析出多帧 BRM 中的 VIN 码", "检查桩控板固件是否支持 2015/2023 版多帧重组协议栈。"],
                            ["BEM-CML", "参数配置", "车端 5s 未收到充电机最大输出能力 CML", "桩端绝缘检测耗时过长卡死未下发 CML", "检查绝缘监测板 IMD 是否通信中断或误报漏电。"],
                            ["BEM-CRO", "参数配置", "车端 5s 未收到桩端输出就绪 CRO(0xAA)", "功率模块地址冲突或交流接触器未吸合导致无预充电压", "检查功率模块告警灯与拨码地址，测直流母线预充输出。"],
                            ["BEM-CCS", "能量传输", "车端 5s 未收到充电机状态 CCS", "桩端主控板看门狗复位或 CAN 总线 Bus-Off", "导出桩端运行日志，检查主控板 24V 供电及散热风扇。"],
                        ],
                    }
                ],
            },
            {
                "heading": "3. CAN 总线物理层电气参数排查标准",
                "paragraphs": [
                    "所有车辆在同一把枪都报通信超时时，重点查桩体自身；仅单一车型报超时，重点查车桩协议兼容性与辅电切换（乘用车 12V、重卡/大巴 24V）。",
                    "万用表断电静态测阻法：拔枪状态下测量桩端 S+（CAN_H）与 S-（CAN_L）之间电阻应为 120Ω；插枪连接车辆后，桩端与车端两个 120Ω 终端电阻并联，实测阻值应为 60Ω 左右（允许误差 55Ω~65Ω）。若测得 120Ω 说明一端终端电阻开路；接近 0Ω 说明 CAN 线对线短路。",
                    "示波器动态波形法：隐性电平（逻辑1）CAN_H 与 CAN_L 均为约 2.5V（压差 0V）；显性电平（逻辑0）CAN_H 约 3.5V、CAN_L 约 1.5V（差分压差约 2.0V）。若出现频繁 Error Frame 或 Bus-Off，需重点更换隔离型 CAN 收发器芯片（如 TJA1042 / TJA1050）并核查屏蔽层单端接地。",
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-PDF-002",
        "title": "GB/T 27930-2023 直流充电机 BMS 通信协议与故障码速查手册",
        "category": "设备手册",
        "file_path": pdf2.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    pdf3 = CORPUS_DIR / "03_液冷超充枪与600kW群充主机运维手册_v2.0.pdf"
    _make_pdf(
        pdf3,
        "600kW 液冷超充主机与大电流液冷终端运维手册（v2.0）",
        "KB-PDF-003",
        [
            {
                "heading": "1. 液冷超充系统架构与功率矩阵分配逻辑",
                "paragraphs": [
                    "600kW 全液冷群充主机由 15 台 40kW 液冷功率模块、PDU 功率分配矩阵（直流接触器阵列）、主控单元及独立液冷循环散热单元组成，支持单枪最大 600A（部分 800V 平台瞬时 650A）持续输出，相比传统风冷 250A 枪线重量减轻约 40%。",
                    "PDU 动态投切遵循“优先满足高需求 SOC 区间车辆 + 最小投切次数防接触器电弧磨损”策略。单枪温升监测点位于 DC+/DC- 铜插针根部 PT1000 温度传感器：当枪头温度达到 85℃ 时系统自动阶梯降功率（降至额定 60%）；达到 95℃ 时触发过温保护硬停机。",
                ],
            },
            {
                "heading": "2. 液冷介质关键指标与定期检测周期表",
                "paragraphs": [
                    "液冷超充枪使用专用低电导率乙二醇绝缘冷却液或全氟聚醚油基冷却液。严禁现场随意加注自来水或普通汽车防冻液，否则会导致冷却液电导率飙升引发直流母线绝缘故障（R ≤ 100 Ω/V）！",
                ],
                "tables": [
                    {
                        "headers": ["检测项目", "标准合格范围", "超标风险", "巡检/更换周期"],
                        "col_widths": [34, 44, 56, 44],
                        "rows": [
                            ["冷却液电导率", "≤ 5 μS/cm（报警线 15 μS/cm）", "电导率升高直接拉低直流对地绝缘阻值，引发停机。", "每季度抽样检测；超 15 μS/cm 立即全量更换。"],
                            ["膨胀水箱液位", "处于 MIN 与 MAX 刻度线之间（60%~85%）", "液位过低引发液冷泵气蚀空转、枪线过温。", "每月巡检目视检查，低于 MIN 补充同型号原液。"],
                            ["循环系统压力", "0.15 MPa ~ 0.35 MPa（稳态运行）", "低于 0.08 MPa 说明管路渗漏；高于 0.45 MPa 说明管路堵塞。", "每日远程监控，每半年做一次保压气密性测试。"],
                            ["冰点指标", "≤ -35℃（北方寒潮场站 ≤ -45℃）", "寒潮结冰撑裂液冷管路接头。", "每年入冬前（10月）冰点仪复测。"],
                            ["冷却液寿命更换", "整套管路彻底置换并排气", "长期高温氧化产生絮状物堵塞微流道。", "每 24 个月全量更换一次。"],
                        ],
                    }
                ],
            },
            {
                "heading": "3. 液冷循环系统常见故障码（LC-201 ~ LC-208）排查表",
                "paragraphs": [
                    "液冷终端上报 LC 系列故障码时，须先在后台导出循环泵转速、进出液温差及压力曲线，再按表排查。",
                ],
                "tables": [
                    {
                        "headers": ["故障码", "告警名称", "触发条件", "现场处置步骤"],
                        "col_widths": [22, 34, 48, 74],
                        "rows": [
                            ["LC-201", "冷却液液位低告警", "液位浮球开关断开持续 10 秒", "检查枪线接头与快插阀有无渗液，排查漏点后补充专用低电导率冷却液并排气。"],
                            ["LC-202", "循环泵流量不足", "流量计读数 < 3.5 L/min 持续 15 秒", "清洗 Y 型过滤器滤网，检查泵头是否卡滞或管路存在气阻（开启自动排气模式 5 分钟）。"],
                            ["LC-203", "循环系统超压保护", "压力传感器 > 0.48 MPa", "检查回液管是否被车辆碾压折弯，检查枪头内部微流道是否结垢堵塞。"],
                            ["LC-204", "冷却液出液超温", "出液温度 > 62℃", "清理液冷散热器翅片柳絮灰尘，检查电子散热风扇 PWM 调速是否正常。"],
                            ["LC-205", "枪头 DC+ 端子过温", "PT1000 测温 ≥ 95℃", "停机拆检 DC+ 镀银插针是否氧化烧蚀、弹性簧片是否松弛，更换枪头总成。"],
                            ["LC-206", "枪头 DC- 端子过温", "PT1000 测温 ≥ 95℃", "同 LC-205，同步用微欧计测量枪头接触电阻（应 ≤ 0.5 mΩ）。"],
                            ["LC-207", "液冷漏液传感器触发", "终端底盘浸水电极导通", "立即断开该终端直流接触器，擦干底盘并打压查找快插密封圈渗漏点。"],
                            ["LC-208", "循环泵通信/驱动故障", "水泵驱动板无 RS485 应答", "测量水泵 24V 供电保险丝及 RS485 A/B 接线，损坏则更换直流无刷水泵总成。"],
                        ],
                    }
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-PDF-003",
        "title": "600kW 液冷超充主机与大电流液冷终端运维手册",
        "category": "设备手册",
        "file_path": pdf3.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    pdf4 = CORPUS_DIR / "04_光储充一体化储能电池舱与PCS运维规程_v2.0.pdf"
    _make_pdf(
        pdf4,
        "光储充一体化电站储能电池舱、PCS 变流器与热失控消防运维规程",
        "KB-PDF-004",
        [
            {
                "heading": "1. 储能电池舱与液冷热管理运维标准（依据 GB/T 40090 / GB 51048）",
                "paragraphs": [
                    "光储充一体化电站储能舱普遍采用 1000V~1500V DC 磷酸铁锂（LFP）电池簇。运维核心围绕“温场均衡、压差监控、绝缘防线”三项硬指标开展。",
                    "液冷电池舱满载充放电时，同簇电芯间最大温差必须控制在 ≤ 3℃~5℃；若单簇温差持续超过 6℃，必须检查液冷分流阀门开度、循环管路空气堵塞及液冷机组制冷量。单体电芯正常充电电压上限 3.65V、放电下限 2.50V；同簇电芯静置压差超过 80mV 或充放电末端压差超过 150mV 时，应发起主动均衡或开舱测内阻排查劣化电芯。",
                ],
            },
            {
                "heading": "2. 储能变流器（PCS）运维要点",
                "paragraphs": [
                    "储能 PCS 负责电网交流侧与储能直流侧双向能量变换。机柜运行环境温度需维持在 -20℃~50℃，相对湿度 ≤ 90% 无凝露。防尘滤网必须每季度清洗或更换一次，防止风道积灰引发 IGBT 模块过温降额或跳闸。",
                    "每年至少开展 1 次红外热成像全面测温，重点扫描 PCS 交直流接线铜排、直流断路器、熔断器座及箱变低压出线端子；若三相温差大于 15℃ 或绝对温度超过 75℃，须立即停电紧固力矩并涂抹导电膏。",
                ],
            },
            {
                "heading": "3. 电池舱热失控多级预警与消防联动规范（安全红线！）",
                "paragraphs": [
                    "锂电池热失控会快速释放 H2（氢气）、CO（一氧化碳）、CH4 等易燃易爆气体并伴随剧烈温升。电池舱必须配备复合早期火灾探测（H2/CO 气体传感器 + 感烟 + 感温 + TVOC），消防介质采用全氟己酮全淹没灭火 + 细水雾持续降温防复燃，并配备背离充电车位与人行通道的定向泄爆口。",
                    "【绝对安全红线】：现场一旦发生电池舱冒烟、可燃气体二级报警或明火，严禁运维人员盲目打开电池舱门！开舱瞬间大量新鲜氧气涌入极易引发爆燃与轰燃，危及生命安全！必须第一时间远程切断电网及光伏输入、触发自动/手动灭火、疏散车位人员拉起 30 米警戒线，并拨打 119 等待专业消防到场降温处置。",
                ],
                "tables": [
                    {
                        "headers": ["预警级别", "触发监测信号", "自动联动动作", "运维人员强制处置"],
                        "col_widths": [24, 52, 54, 48],
                        "rows": [
                            ["一级预警(早期提示)", "单簇温差 > 6℃ 或 H2/CO 浓度达 50ppm 或单体温度 > 52℃", "EMS 声光告警，自动调大液冷机组制冷功率，启动局部事故排风。", "远程核查 BMS 曲线，就近派持证人员到场外部红外测温，暂不盲目断电。"],
                            ["二级预警(危险停机)", "两项复合信号报警（如 H2 > 150ppm + 感烟）或单体温度 > 65℃", "自动跳闸切断 PCS 交直流断路器，断开光伏逆变器并网开关，关闭风阀进入消防准备。", "立即疏散充电车位人员车辆，严禁靠近泄爆口方向，准备手动应急启瓶。"],
                            ["三级火警(热失控灭火)", "复合探测确认明火/烟温双报或气体浓度达爆炸下限 25% LEL", "延时 30 秒声光警示后自动释放全氟己酮 PACK 级/舱级灭火剂，联动细水雾持续喷淋。", "严禁开舱门！拉 30 米警戒线，拨打 119 并向消防员移交电池舱 MSD 位置与水消防接口图。"],
                        ],
                    }
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-PDF-004",
        "title": "光储充一体化电站储能电池舱与 PCS 热失控消防运维规程",
        "category": "SOP知识库",
        "file_path": pdf4.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    pdf5 = CORPUS_DIR / "05_场站配电箱变与防雷接地验收规范_v1.0.pdf"
    _make_pdf(
        pdf5,
        "充电场站 10kV 箱式变电站、防雷接地与雨季排涝验收规范",
        "KB-PDF-005",
        [
            {
                "heading": "1. 接地电阻与防雷 SPD 巡检标准",
                "paragraphs": [
                    "光储充场站配电系统与充电桩金属外壳必须可靠接地。依据电气装置安装工程接地规范，10kV 箱式变电站工作接地电阻必须 ≤ 4Ω，独立防雷接地电阻必须 ≤ 10Ω，联合接地网总接地电阻必须 ≤ 1Ω（或按设计不大于 4Ω）；充电桩 PE 保护接地端至主接地排的等电位导通电阻应 ≤ 0.1Ω。",
                    "每年雷雨季前（4 月份）必须使用接地电阻测试仪完成全站复测，并检查一级/二级电涌保护器（SPD）劣化指示窗：绿色表示正常，红色表示压敏电阻劣化失效，须在 48 小时内更换同规格浪涌模块，防止雷击波窜入烧毁功率模块与主控板。",
                ],
                "tables": [
                    {
                        "headers": ["检查项目", "合格量化标准", "检测工具", "检测周期"],
                        "col_widths": [38, 56, 42, 42],
                        "rows": [
                            ["箱变工作接地电阻", "≤ 4 Ω", "三极法接地电阻测试仪", "每年雷雨季前 1 次"],
                            ["独立防雷接地电阻", "≤ 10 Ω", "接地电阻测试仪", "每年雷雨季前 1 次"],
                            ["充电桩外壳等电位导通", "≤ 0.1 Ω", "毫欧表 / 导通测试仪", "投运验收及每半年 1 次"],
                            ["箱变顶层油温 / 绕组温度", "油温 ≤ 85℃；干变绕组 ≤ 100℃（110℃跳闸）", "温控器 + 红外热成像仪", "半月例行巡检 + 高温特巡"],
                            ["SPD 浪涌保护器窗口", "指示窗为绿色，无烧黑异味，后备熔丝完好", "目视 + 红外测温", "半月巡检 + 雷暴后特巡"],
                            ["电缆沟积水与封堵", "无积水、防火泥封堵严密、防小动物挡板高度 ≥ 50cm", "目视检查", "半月巡检 + 暴雨前后特巡"],
                        ],
                    }
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-PDF-005",
        "title": "充电场站 10kV 箱变、防雷接地与雨季排涝验收规范",
        "category": "SOP知识库",
        "file_path": pdf5.name,
        "version": "v1.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    # =========================================================================
    # PART 2: 3 Word (.docx) Documents WITH Embedded Tables
    # =========================================================================
    docx1 = CORPUS_DIR / "06_两票三制与高压带电作业安全SOP_v2.0.docx"
    _make_docx(
        docx1,
        "光储充场站两票三制与高压作业安全操作规程（v2.0）",
        [
            {
                "heading": "一、资质要求与两票适用范围",
                "paragraphs": [
                    "凡进入充电场站配电室、10kV 箱变及 1000V~1500V DC 储能电池舱内开展检修作业的运维人员，必须持有应急管理部门核发的有效《高压电工作业证》或《低压电工作业证》，并严禁单人进入高压区作业（必须执行“一人操作、一人监护”双人制）。",
                    "开舱检修储能电池簇前，必须先断开 PCS 交直流断路器，再手动拔出电池簇维修开关（MSD），挂牌上锁（LOTO），静置 10 分钟待母线电容完全泄放，随后使用 1500V 级直流万用表执行“验电三步法（有电处验表→作业点验电→回有电处复核）”确认直流残压 < 60V 后方可接触铜排。",
                ],
                "tables": [
                    {
                        "headers": ["作业类型", "适用票种", "签发审批人", "必配防护装备"],
                        "rows": [
                            ["10kV 箱变停电清扫、倒闸操作", "电力第一种工作票 + 操作票", "项目管理员 / 持证签发人", "10kV 绝缘手套、绝缘靴、验电器、接地线"],
                            ["1500V 储能电池簇开舱更换 PACK / 熔断器", "直流高压第一种工作票", "站点负责人 + 安全员", "1500V DC 耐压绝缘手套、防电弧面罩、绝缘工具套装"],
                            ["直流桩更换功率模块、主接触器、枪头", "低压检修工作票（或电子工单安全确认）", "站点班长 / 线上审批", "1000V 绝缘手套、500V 兆欧表、LOTO 锁具"],
                            ["场站外观巡视、滤网清洁（不触及带电体）", "例行巡检工单（免开工作票）", "系统自动派发", "反光安全背心、绝缘鞋、红外测温枪"],
                        ],
                    }
                ],
            },
            {
                "heading": "二、挂牌上锁（LOTO）六步标准流程",
                "paragraphs": [
                    "1. 通知场站调度与受影响车位，隔离作业区域并摆放反光锥桶；",
                    "2. 远程停止充电桩及 PCS，断开上级交流塑壳断路器（MCCB）与直流隔离开关；",
                    "3. 使用个人专属红锁与“禁止合闸，有人工作”警示牌对开关把手物理上锁，钥匙由作业人随身保管；",
                    "4. 等待 5~10 分钟让功率模块与母线电解电容自动泄放；",
                    "5. 使用校验合格的万用表测量交直流输入输出端子对地及相间电压，确认交流 < 36V、直流 < 60V；",
                    "6. 检修完毕清理工具、核对无遗留金属件后，由原上锁人亲自解锁送电并空载试运行 15 分钟。",
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-DOCX-001",
        "title": "光储充场站两票三制与高压带电作业安全SOP",
        "category": "SOP知识库",
        "file_path": docx1.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    docx2 = CORPUS_DIR / "07_极端天气特巡与应急处置预案_v2.0.docx"
    _make_docx(
        docx2,
        "极端天气（高温/寒潮/暴雨台风）与节假日高峰特巡应急预案",
        [
            {
                "heading": "一、四类专项特巡触发阈值与响应时限表",
                "paragraphs": [
                    "运维平台通过 MCP 天气接口每 10 分钟拉取场站实时气象与高德预警信息，一旦触及下表阈值，AI 调度助手自动建议发起专项特巡工单，并同步向飞书运维群推送告警卡片。",
                ],
                "tables": [
                    {
                        "headers": ["特巡场景", "系统自动触发阈值", "要求到场/响应时限", "必检核心项目"],
                        "rows": [
                            ["夏季高温特巡", "预报最高气温 ≥ 35℃", "预警发布后 4 小时内完成首轮特巡", "功率模块进风滤网、散热风机转速、液冷出液温度(<62℃)、储能空调制冷、箱变油温(<85℃)。"],
                            ["冬季寒潮特巡", "预报最低气温 ≤ 5℃（北方 ≤ -10℃）", "降温前 6 小时完成防冻检查", "储能舱加热除湿、电芯温差(≤5℃)、液冷冷却液冰点(≤-35℃)、户外枪头防凝露加热带。"],
                            ["暴雨台风特巡", "暴雨橙色/红色预警或阵风 ≥ 8 级", "预警发布后 2 小时内到场防汛", "配电柜防汛沙袋、电缆沟排水泵启停、光伏支架螺栓紧固、积水深度超 15cm 立即断电停运。"],
                            ["节假日高峰特巡", "场站单日负荷率 ≥ 85% 或国定长假前 2 天", "节前 48 小时完成全站体检", "液冷超充枪电子锁与插针温升、备用枪线完好率、读卡器/扫码通信、灭火器压力绿区。"],
                        ],
                    }
                ],
            },
            {
                "heading": "二、场站积水强制停运红线",
                "paragraphs": [
                    "暴雨期间若充电场站低洼处积水漫过充电桩混凝土基础底座（或积水深度超过 15cm，距配电箱底部不足 20cm），必须立即远程断开场站总进线断路器，严禁涉水带电操作！水退后必须用 500V 兆欧表逐台检测桩内主回路绝缘阻值 ≥ 10 MΩ、干燥除湿后方可分批送电。",
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-DOCX-002",
        "title": "极端天气特巡与节假日高峰应急处置预案",
        "category": "SOP知识库",
        "file_path": docx2.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    # Archived v1.0 policy (intentionally outdated thresholds to test version isolation!)
    docx3 = CORPUS_DIR / "08_运维排班与高危审批制度_v1.0_已归档.docx"
    _make_docx(
        docx3,
        "【已归档旧版 v1.0】充电桩月度巡检与排班管理暂行办法（2024版）",
        [
            {
                "heading": "一、旧版巡检周期与排班规则（已于2025年底废止）",
                "paragraphs": [
                    "【历史废止条文，仅供参考溯源】2024 年试运行阶段，所有场站按每月一次（30 天周期）执行例行巡检；单名一线运维师傅每日最多可派发 10 个子任务；员工现场签到 GPS 电子围栏允许偏差半径为 1000 米；异常重排次数不设上限。",
                ],
                "tables": [
                    {
                        "headers": ["规则项(旧版v1.0)", "旧版数值(已作废)", "备注"],
                        "rows": [
                            ["例行巡检周期", "30 天（每月一次）", "已被 v2.0 改为 15 天半月周期"],
                            ["单人每日子任务上限", "10 单/天", "已被 v2.0 收紧为 6 单/天"],
                            ["GPS 签到围栏半径", "1000 米", "已被 v2.0 收紧为 500 米"],
                            ["异常重排最大次数", "无上限", "已被 v2.0 限制为最多 3 次"],
                        ],
                    }
                ],
            }
        ],
    )
    manifest.append({
        "doc_code": "KB-RULE-OLD-001",
        "title": "【已归档】充电桩月度巡检与排班管理暂行办法（v1.0）",
        "category": "运维制度",
        "file_path": docx3.name,
        "version": "v1.0",
        "status": "archived",
        "allowed_roles": ALL_ROLES,
    })

    # =========================================================================
    # PART 3: 3 Multi-Sheet Industrial Excel Workbooks (.xlsx)
    # =========================================================================
    xlsx1 = CORPUS_DIR / "09_直流桩与储能全量故障码处置台账_v2.0.xlsx"
    _make_xlsx(
        xlsx1,
        [
            {
                "name": "直流桩故障码",
                "headers": ["故障码", "告警级别", "故障名称", "典型现象", "核心根因", "标准处置步骤", "是否需断电"],
                "rows": [
                    ["DC-E101", "严重", "交流输入过压", "桩停机报输入超456V", "电网夜间轻载电压抬升或箱变分接头档位偏高", "测三相线电压确认超456V后协调电力调整箱变分接头", "否"],
                    ["DC-E102", "严重", "交流输入欠压", "桩停机报输入低于323V", "用电高峰压降大或上级空开一相虚接", "测三相电压是否平衡，紧固上级MCCB接线柱", "是"],
                    ["DC-E103", "严重", "交流输入缺相", "模块全部掉电报缺相", "三相熔断器烧断一相或进线断路器触点烧蚀", "断电查三相保险丝与主空开导通性，更换烧毁熔芯", "是"],
                    ["DC-E104", "严重", "直流母线绝缘严重故障", "R_imd ≤ 100Ω/V 禁止启动", "液冷枪头进水凝露、SPD击穿或车端漏电", "拔枪测桩侧绝缘区分车桩，重点查枪头密封圈与防雷模块", "是"],
                    ["DC-E105", "严重", "急停按钮触发", "面板红灯常亮无法启动", "现场人员误按急停或急停常闭触点线松动", "顺时针旋转复位急停蘑菇头，测急停干接点通断", "否"],
                    ["DC-E106", "严重", "主直流接触器粘连", "停充后母线残压不降", "大电流带载分断拉弧导致 K1/K2 触点熔焊", "断总闸验电后测接触器主触点阻值，确认粘连必须整只更换", "是"],
                    ["DC-E107", "严重", "主直流接触器拒动", "指令下发但反馈未闭合", "24V驱动线圈烧毁或反馈微动开关失效", "测线圈两端24V激励电压，有电压不吸合则更换接触器", "是"],
                    ["DC-E108", "一般", "功率模块通信中断", "单台40kW模块离线降功率", "模块地址拨码冲突、CAN插针氧化或模块损坏", "拔插该模块核对地址码与绿灯，仍离线则更换40kW模块备件", "是"],
                    ["DC-E109", "一般", "功率模块过温降载", "模块温度≥78℃限功率运行", "进风防尘网堵死或柜顶风机卡死", "拆洗滤网并核查风机转速，更换卡滞风机后满载复测30分钟", "是"],
                    ["DC-E110", "严重", "枪头电子锁解锁失败", "充完电锁销未缩回拔不出枪", "电子锁电机卡滞、锁舌变形或微动开关误报", "确认电压<60V后拉动枪体机械应急拉环解锁，事后更换电子锁组件", "是"],
                    ["DC-E111", "严重", "输出过流保护", "充电瞬间跳机报过流", "功率模块均流异常或车端电池短路", "查看BMS需求电流与实测电流偏差，校准霍尔电流传感器", "是"],
                    ["DC-E112", "严重", "输出过压保护", "直流输出超车辆最高允许电压", "模块调压失控或电压采样光耦漂移", "停止投运该功率模块，校准直流母线电压采样板", "是"],
                    ["DC-E113", "严重", "充电枪反接故障", "启动自检报电池极性反接", "维护换枪时 DC+/DC- 铜排接反或车端异常", "严禁强启，立即断电核对枪线正负极标识与接线", "是"],
                    ["DC-E114", "一般", "直流电表通信超时", "无法计量结算暂停计费", "RS485 A/B 反接或直流分流器采样异常", "检查电表波特率(9600)与485线序，必要时更换直流电表", "否"],
                    ["DC-E115", "严重", "泄放回路异常", "停机1秒后输出残压仍>60V", "泄放电阻烧断或泄放继电器失效", "断电测量泄放电阻阻值(典型500Ω-1kΩ)，更换泄放组件", "是"],
                    ["DC-E116", "一般", "读卡器/刷卡模块离线", "刷卡无滴声提示", "USB/串口松动或读卡器受潮", "重启主控并重新拔插读卡器排线，异常更换读卡器模块", "否"],
                    ["DC-E117", "一般", "4G/以太网离线", "平台显示离线但本地可充", "物联网卡欠费、天线脱落或交换机宕机", "检查4G信号强度(RSRP>-105dBm)与SIM卡状态，紧固SMA天线", "否"],
                    ["DC-E118", "严重", "门禁防盗开关告警", "柜门打开自动切断高压", "柜门未关严或行程开关弹片折断", "关紧柜门复核行程开关干接点状态", "否"],
                    ["DC-E119", "严重", "防雷SPD劣化故障", "后台报防雷器遥信告警", "雷击过电压导致SPD压敏模块击穿", "查看SPD窗口变红后断电更换同规格40kA二级浪涌模块", "是"],
                    ["DC-E120", "严重", "直流熔断器熔断", "单枪完全无输出", "短路冲击导致高分断直流熔断器(aR型)熔断", "查明短路点排除隐患后更换同额定电流高分断熔断器", "是"],
                ],
            },
            {
                "name": "储能PCS故障码",
                "headers": ["故障码", "告警级别", "故障名称", "触发条件", "根因分析", "处置建议", "是否需断电"],
                "rows": [
                    ["PCS-F201", "严重", "IGBT模块过温跳闸", "IGBT结温 > 115℃ 或散热器 > 82℃", "风道积灰堵塞、轴流风机故障或环温超50℃", "停机清理防尘网与散热翅片，检测风机并复核空调制冷", "是"],
                    ["PCS-F202", "严重", "并网谐波THD超标", "总电流谐波畸变率 > 5%", "LCL滤波电容容值衰减或周边大功率变频器干扰", "用电容表测LCL滤波电容容值(衰减>10%即换)，核查电网背景谐波", "是"],
                    ["PCS-F203", "严重", "直流侧过压保护", "电池簇接入电压 > 1500V DC", "BMS满充未及时降流或电压采样校准偏移", "核对BMS总压与PCS采样值，必要时停机放电至95% SOC以下", "是"],
                    ["PCS-F204", "严重", "直流侧欠压保护", "电池簇电压低于截止下限", "电池过放或单簇熔断器熔断", "禁止继续放电，触发低功率补电模式或检查簇级直流空开", "否"],
                    ["PCS-F205", "严重", "孤岛保护动作", "电网失压停电 2 秒内未脱网", "上级10kV电网闪断或检修停电", "确认电网恢复稳定5分钟后按规程远程复归并网", "否"],
                    ["PCS-F206", "严重", "BMS通信中断", "PCS 5秒未收到EMS/BMS心跳", "CAN/RS485网关死机或网线松动", "检查EMS通信管理机状态及光模块收发光功率", "否"],
                    ["PCS-F207", "严重", "硬件过流保护", "交流输出峰值电流超额定1.5倍", "并网瞬间锁相环PLL失步或IGBT击穿", "导出故障录波检查锁相角，测量IGBT各相导通压降排查击穿", "是"],
                    ["PCS-F208", "一般", "功率限额运行", "输出被限制在额定70%以下", "EMS下发需量控制或单体电芯温度接近48℃", "核查EMS防逆流/变压器需量阈值及电池舱液冷运行状态", "否"],
                    ["PCS-F209", "严重", "直流绝缘阻抗低", "电池侧对地绝缘 < 100Ω/V", "电池舱冷凝水渗入汇流箱或线缆破皮", "分簇逐一断开直流开关定位故障电池簇，干燥处理后兆欧表复测", "是"],
                    ["PCS-F210", "严重", "消防联动停机", "收到电池舱二级消防干接点信号", "H2/CO气体超标或感烟感温复合报警", "严禁直接复位开机！执行热失控应急预案，查明无火险方可评估", "是"],
                ],
            },
            {
                "name": "光伏逆变器故障码",
                "headers": ["故障码", "告警级别", "故障名称", "触发条件", "根因分析", "处置建议", "是否需断电"],
                "rows": [
                    ["PV-W301", "严重", "组串对地绝缘阻抗低", "PV对地绝缘 < 50kΩ", "雨后MC4接头进水或屋顶光伏线缆磨破", "用兆欧表逐路摇测各组串对地绝缘，重做防水MC4接头", "是"],
                    ["PV-W302", "一般", "MPPT降额发电", "午间光照足但发电功率骤降", "组件热斑效应、鸟粪遮挡或单块组件旁路二极管烧毁", "红外热成像巡检组件表面(温差>20℃即为热斑)，清洗或更换故障组件", "否"],
                    ["PV-W303", "严重", "电网过频/欠频脱网", "频率超出 49.5Hz~50.5Hz", "局部配网波动或频率检测板异常", "电网恢复正常后自动重并网；频发则检查电网电能质量", "否"],
                    ["PV-W304", "严重", "直流电弧故障(AFCI)", "检测到组串拉弧高频特征电流", "MC4端子虚接发热拉弧", "立即断开直流开关，逐一红外扫描汇流箱及MC4接头重压端子", "是"],
                    ["PV-W305", "一般", "单路组串电流为零", "某一路MPPT电流接近0A", "组串熔断器熔断或屋顶组件开路", "使用钳形直流电流表定位开路组串，检查熔芯及接头", "是"],
                ],
            },
        ],
    )
    manifest.append({
        "doc_code": "KB-XLSX-001",
        "title": "直流桩、储能 PCS 与光伏逆变器全量故障码处置台账",
        "category": "故障案例库",
        "file_path": xlsx1.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    xlsx2 = CORPUS_DIR / "10_光储充关键备件规格与更换周期台账_v2.0.xlsx"
    _make_xlsx(
        xlsx2,
        [
            {
                "name": "关键备件台账",
                "headers": ["备件编号", "备件名称", "规格型号", "适用设备", "安全库存(件)", "建议更换周期", "质保期"],
                "rows": [
                    ["SP-001", "40kW 液冷充电功率模块", "UXR100040L / 200-1000V DC", "600kW 液冷群充主机", 4, "故障更换(设计寿命8年)", "3年"],
                    ["SP-002", "600A 液冷超充枪头总成", "GB/T 20234.3 液冷600A / 5m", "液冷超充终端", 2, "插拔10000次或温升异常更换", "2年"],
                    ["SP-003", "专用低电导率乙二醇冷却液", "电导率≤5μS/cm, 冰点-40℃, 20L/桶", "液冷主机/电池舱", 6, "每 24 个月全量置换", "2年"],
                    ["SP-004", "直流绝缘监测板(IMD)", "1500V DC, 支持国标100/500Ω/V", "直流桩/储能汇流箱", 3, "漂移超差或故障更换", "3年"],
                    ["SP-005", "主直流接触器", "250A / 1000V DC 带辅助反馈触点", "常规直流快充桩", 6, "带载动作5000次或粘连更换", "2年"],
                    ["SP-006", "电子锁执行器总成", "DC 12V/24V 兼容带应急拉环", "国标直流充电枪", 8, "卡滞或反馈失灵更换", "1年"],
                    ["SP-007", "CAN 隔离通信收发模块", "TJA1042 隔离2500Vrms", "直流桩主控/通信板", 10, "总线Bus-Off或雷击损坏更换", "2年"],
                    ["SP-008", "二级防雷浪涌保护器(SPD)", "AC 380V / Imax 40kA 3P+N", "配电箱/充电桩进线", 8, "劣化窗口变红48小时内更换", "3年"],
                    ["SP-009", "高分断直流熔断器", "aR型 400A / 1000V DC", "直流桩输出/电池簇", 12, "熔断后一次性更换", "无"],
                    ["SP-010", "柜顶防水散热轴流风机", "DC 48V PWM调速 IP55", "风冷直流桩/PCS", 6, "轴承异响或转速跌落更换", "2年"],
                    ["SP-011", "防尘过滤棉/金属滤网", "G4初效滤网 450×350mm", "风冷桩/PCS机柜", 30, "每季度清洗，每半年更换", "耗材"],
                    ["SP-012", "电池舱H2/CO复合气体传感器", "催化燃烧+电化学双模 485输出", "储能电池舱", 4, "每 24 个月标定，每 36 个月更换", "2年"],
                    ["SP-013", "全氟己酮灭火钢瓶组件", "12L PACK级喷射钢瓶 含压力表", "储能电池舱消防", 2, "压力掉出绿区或喷放后更换", "5年"],
                    ["SP-014", "MC4 直流防水连接器", "1500V DC / 45A IP68", "屋顶光伏组串", 40, "老化开裂或拉弧立即更换", "3年"],
                    ["SP-015", "PT1000 枪头温度传感器", "-50℃~200℃ 高精度贴片", "超充枪DC+/DC-端子", 10, "阻值漂移超±3℃更换", "2年"],
                ],
            }
        ],
    )
    manifest.append({
        "doc_code": "KB-XLSX-002",
        "title": "光储充关键备件规格与更换周期台账",
        "category": "设备手册",
        "file_path": xlsx2.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ALL_ROLES,
    })

    # Admin-only RBAC restricted document!
    xlsx3 = CORPUS_DIR / "11_管理员专享_备件采购底价与外包结算考核标准_v2.0.xlsx"
    _make_xlsx(
        xlsx3,
        [
            {
                "name": "内部采购底价表",
                "headers": ["备件编号", "备件名称", "年度集采协议底价(元)", "外包商安装结算单价(元)", "保密级别"],
                "rows": [
                    ["SP-001", "40kW 液冷充电功率模块", 4850, 350, "仅平台/项目管理员可见"],
                    ["SP-002", "600A 液冷超充枪头总成", 6200, 480, "仅平台/项目管理员可见"],
                    ["SP-003", "专用低电导率乙二醇冷却液(20L)", 680, 120, "仅平台/项目管理员可见"],
                    ["SP-004", "直流绝缘监测板(IMD)", 420, 180, "仅平台/项目管理员可见"],
                    ["SP-005", "主直流接触器(250A/1000V)", 295, 160, "仅平台/项目管理员可见"],
                    ["SP-013", "全氟己酮灭火钢瓶组件(12L)", 3400, 600, "仅平台/项目管理员可见"],
                ],
            }
        ],
    )
    manifest.append({
        "doc_code": "KB-ADMIN-001",
        "title": "【内部保密】备件年度集采底价与外包结算标准",
        "category": "运维制度",
        "file_path": xlsx3.name,
        "version": "v2.0",
        "status": "active",
        "allowed_roles": ADMIN_ONLY_ROLES,
    })

    # =========================================================================
    # PART 4: 11 Long-Form Industrial Markdown Documents
    # =========================================================================
    md_docs: list[dict[str, Any]] = [
        {
            "filename": "12_运维排班与高危审批制度_v2.0_现行.md",
            "doc_code": "KB-RULE-002",
            "title": "充电桩半月周期巡检、AI排班与高危审批现行制度（v2.0）",
            "category": "运维制度",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 充电桩半月周期巡检、AI 排班与高危审批现行制度（v2.0）

## 1. 巡检周期与工单拆单规则（替代 v1.0 月度旧制）
自 2026 年起，所有正式投运的光储充场站统一执行**每半个月一次（15 天周期）**例行全面巡检，废止 2024 年 v1.0 的 30 天月度巡检制度。站点距离上次完成巡检满 15 天时，平台自动触发巡检预警。

五类工单子任务拆单公式由系统确定性代码固化，严禁人工随意篡改：
- **周期巡检 / 设备检查**：子任务数 = 站点数量 × 周期数 × 单周期频次（上限 365）。
- **专项特巡（高温/寒潮/暴雨/高峰）**：子任务数 = 站点数量 × 巡检次数。
- **消缺工单**：固定生成 **1 个**专项故障消缺任务。

## 2. 人员负荷红线、GPS 围栏与异常重排规则
为保障运维安全与数据真实性，v2.0 制度收紧三项核心阈值（可在系统参数表热更新并记录审计日志）：
1. **单人每日子任务上限**：每名一线运维师傅每日最多承接 **6 单**（若紧急任务导致无可行方案，AI 排班图允许最多自动松弛 2 次、每次放宽 +10 供管理员人工复核，不得静默派发）。
2. **现场签到 GPS 围栏**：一线员工在员工端 H5 / 小程序打卡签到，距离目标场站中心坐标必须 **≤ 500 米**（旧版 1000 米已废止），超距禁止提交巡检记录。
3. **异常重排锁定与熔断**：员工临时请假或工单逾期触发异常重排子图时，系统**强制锁定已完成子任务（`is_locked=True`）**仅对未完成部分改派；同一主工单最大重排次数上限为 **3 次**，超过 3 次触发熔断并升级至项目管理员人工介入。

## 3. 智能排班四维评分权重与人工确认门槛
AI 排班求解器默认生成三套确定性候选方案（A 负载均衡、B 就近响应、C 技能优先），按以下四维综合评分推荐：
- 负载均衡公平性权重 **0.30**
- 驻点到场站地理距离权重 **0.25**
- 人员资质与设备技能匹配度权重 **0.25**
- SLA 履约与历史准时率权重 **0.20**

所有排班方案在真正派发建单前，必须经由工作流 `human_confirmation` 人工断点确认，管理员可批准或填写驳回理由回炉重算。
""",
        },
        {
            "filename": "13_故障复盘_沿海站梅雨季绝缘误报E04与IMD漂移.md",
            "doc_code": "KB-CASE-001",
            "title": "故障复盘：临港沿海站梅雨季频发直流绝缘故障（DC-E104）根因排查",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：临港沿海站梅雨季频发直流绝缘故障（DC-E104）

## 1. 故障背景与现象
2026 年 6 月梅雨季，临港物流光储充站 3#、4# 直流快充桩连续 3 天在清晨 05:30~08:00 频发 `DC-E104`（直流母线绝缘严重故障，IMD 实测 R_imd 跌至 68 Ω/V，低于 100 Ω/V 停机线），导致早高峰物流重卡无法启动充电；但到中午 11:00 气温升高后又自行恢复正常。

## 2. 现场排查过程（分段隔离法）
运维师傅周磊按 GB/T 18487.1 规范执行“先断枪分车桩、再查密封与 SPD”的排查链路：
1. **桩侧与枪侧隔离**：拔枪脱开车端后，用 500V 兆欧表测 3# 桩直流主母排对地绝缘为 180 MΩ（正常），但测量充电枪线 DC+ 对 PE 绝缘仅 **0.4 MΩ**。
2. **拆解枪头发现凝露与盐雾腐蚀**：拆开充电枪外壳，发现尾部防水格兰头密封圈老化开裂，沿海高湿盐雾空气进入枪腔，在清晨露点温度下于 DC+ 铜端子与微动开关间形成微弱导电水膜，导致对地漏电流增大。
3. **次生问题排查**：顺带复查 4# 桩发现枪线正常，但绝缘监测板（IMD，备件号 SP-004）长期受潮导致基准采样电阻漂移，空载误报 85 Ω/V。

## 3. 根治方案与防复发措施
- 更换 3# 桩充电枪防水密封圈与枪头总成，枪腔内部喷涂三防漆并加装防潮硅胶塞；
- 更换 4# 桩漂移的绝缘监测板 SP-004，并用 500V 兆欧表整机复测绝缘阻值达 **260 MΩ**（远超 ≥ 10 MΩ 验收标准）；
- 在沿海场站配电柜及桩内加装温湿度联动小功率加热除湿器（湿度 > 80% 自动启动），并将枪头密封圈纳入梅雨季前必检项。
""",
        },
        {
            "filename": "14_故障复盘_某型号车型频繁触发CEM-BRM握手超时.md",
            "doc_code": "KB-CASE-002",
            "title": "故障复盘：新能源重卡在虹桥枢纽站频繁报 CEM-BRM 握手超时排查",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：新能源重卡频繁报 CEM-BRM 握手超时排查

## 1. 故障现象
虹桥枢纽站 2# 180kW 直流桩给常规乘用车充电 100% 正常，但给某品牌电动重卡充电时，插枪后 5 秒必报 `CEM-BRM`（充电机接收车端辨识报文超时），反复重插 3~4 次才能偶发充上电。

## 2. CAN 抓包与电气定位
1. **辅电电压差异排查**：电动重卡 BMS 采用 **24V 低压辅助电源**（乘用车为 12V）。万用表监测插枪瞬间 Aux+/Aux- 电压，发现桩内 12V/24V 切换继电器触点氧化，切到 24V 档时带载压降跌至 **18.2V**，导致重卡 BMS 上电反复复位无法发出 BRM。
2. **多帧流控（TP.CM_CTS）抓包分析**：更换辅电继电器后，PCAN 抓包显示重卡已发出多帧请求 `TP.CM_RTS`（41 字节含 VIN 码），但旧版桩控板在 50ms 内未及时回 `TP.CM_CTS` 流控帧，触发 5 秒超时。
3. **CAN 阻值核验**：断电测桩端 S+/S- 阻值为 121Ω，插枪后并联阻值 60.8Ω，物理总线正常。

## 3. 解决方案
- 更换桩内 12V/24V 辅助电源切换继电器，实测 24V 带载稳态电压恢复至 24.1V（纹波 < 100mV）；
- 将桩控板协议栈升级至兼容 GB/T 27930-2023 的固件版本，修复多帧流控响应延迟；
- 实车连续 10 次插枪启停复测，握手耗时稳定在 1.2 秒内，零超时复发。
""",
        },
        {
            "filename": "15_故障复盘_液冷超充枪满载550A温升96度触发降载.md",
            "doc_code": "KB-CASE-003",
            "title": "故障复盘：600kW 液冷超充枪满载 550A 报 LC-205 端子过温 96℃ 停机",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：600kW 液冷超充枪满载 550A 报 LC-205 端子过温停机

## 1. 故障现象
张江超充示范站 1# 液冷超充终端在给 800V 平台车辆以 550A 满载充电 7 分钟后，先在 85℃ 触发阶梯降功率，3 分钟后 DC+ 端子温度继续飙升至 96℃，触发 `LC-205`（枪头 DC+ 端子过温）硬停机。

## 2. 根因拆解（流体侧 + 接触电阻双查）
1. **检查液冷循环流量**：调取后台曲线发现循环泵流量仅 **2.1 L/min**（低于 3.5 L/min 正常阈值），接近触发 `LC-202`。拆检 Y 型过滤器，发现滤网被少量黑色胶屑半堵塞；同时抽测冷却液电导率为 12 μS/cm（虽未超 15 μS/cm 报警线，但明显偏高）。
2. **微欧计测接触电阻**：拆下超充枪头检查 DC+ 镀银插针，发现因长期被车辆带泥灰插拔，插针内壁弹性冠簧片积碳氧化，实测接触电阻高达 **2.8 mΩ**（标准应 ≤ 0.5 mΩ）。在 550A 电流下仅单颗插针发热量 $P = I^2 R = 550^2 \times 0.0028 \approx 847\text{ W}$，远超低流量冷却液散热能力！

## 3. 处置闭环
- 清洗 Y 型过滤器、更换老化冷却液（备件 SP-003，换后电导率 2.3 μS/cm）并执行 5 分钟自动排气，流量恢复至 5.2 L/min；
- 更换 600A 液冷超充枪头总成（备件 SP-002），实测新枪 DC+/DC- 接触电阻 0.28 mΩ；
- 550A 满载复测 25 分钟，枪头最高温度稳定在 **54℃**，闭环交付。
""",
        },
        {
            "filename": "16_故障复盘_储能电池舱电芯压差突变与均流排查.md",
            "doc_code": "KB-CASE-004",
            "title": "故障复盘：储能电池舱 3# 簇充电末端压差达 210mV 导致容量缩水",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：储能电池舱 3# 簇充电末端压差达 210mV 排查

## 1. 故障现象
松江光储充站 2MWh 液冷储能舱在谷电满充阶段，EMS 频繁提示 3# 电池簇提前触发单体过压保护（3.65V 截止），此时整簇 SOC 仅充至 86%，同簇最低电芯电压仅 3.44V，压差高达 **210mV**（远超 150mV 预警线），每天少套利约 280 kWh。

## 2. 排查与定位
1. **核查液冷温场**：调看 BMS 温度云图，3# 簇第 7 号 PACK 长期比相邻 PACK 高 **6.5℃**（超过 ≤ 3~5℃ 标准）。现场检查该支路液冷快插调节阀，发现施工时阀门仅半开导致流量不足，高温加速了该 PACK 电芯老化与自放电不一致。
2. **开舱内阻测试（严格两票 + LOTO）**：断开 PCS 交直流开关与 3# 簇 MSD 维修开关，验电确认 < 60V 后，用电池内阻仪测第 7 号 PACK 中第 14 节电芯交流内阻达 0.92 mΩ（同簇平均 0.45 mΩ），属于典型木桶效应劣化电芯。

## 3. 处理结果
- 将 3# 簇第 7 号 PACK 液冷支路阀门全开并排查气阻，满载温差降至 **2.8℃**；
- 使用便携式单 PACK 充放电均衡仪对 3# 簇补电拉齐 SOC，并更换劣化 PACK 模组；
- 连续 3 个峰谷循环跟踪，满充末端压差回落至 **38mV**，可充放容量恢复至额定 99.1%。
""",
        },
        {
            "filename": "17_故障复盘_储能PCS并网谐波超标与IGBT过温跳闸.md",
            "doc_code": "KB-CASE-005",
            "title": "故障复盘：储能 PCS 午间满功率放电报 PCS-F201/F202 谐波超标与过温",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：储能 PCS 满功率放电报 PCS-F201 与 PCS-F202 排查

## 1. 现象描述
浦东物流光储站 500kW 储能 PCS 在夏季午间尖峰放电时，连续触发 `PCS-F202`（并网总电流谐波畸变率 THD 达 6.8%，超过 5% 标准）与 `PCS-F201`（IGBT 散热器温度 84℃ 过温跳闸）。

## 2. 现场拆解与测试
1. **风道与散热检查**：拆开 PCS 进风口 G4 防尘网（备件 SP-011），发现柳絮与灰尘形成厚约 5mm 毡层，同时 2 号柜顶轴流风机（SP-010）轴承卡滞停转，导致机柜内部环温升至 56℃（超 50℃ 上限）。
2. **LCL 滤波电容检测**：停电放电后用数字电桥测量交流侧三相 LCL 滤波电容，发现 B 相电容容值由标称 60μF 衰减至 46μF（衰减率 23%，远超 10% 更换阈值），高频开关纹波无法有效滤除，直接导致并网 THD 超标。

## 3. 整改闭环
- 更换新防尘滤网与故障轴流风机，清理散热翅片；
- 成套更换三相 LCL 交流滤波电容；
- 500kW 满载放电复测 2 小时，并网电流 THD 降至 **2.1%**，IGBT 散热器稳态温度 **61℃**。
""",
        },
        {
            "filename": "18_故障复盘_光伏组件热斑效应与组串逆变器MPPT降额.md",
            "doc_code": "KB-CASE-006",
            "title": "故障复盘：车棚光伏午间发电骤降 35%（PV-W302 热斑与 MC4 虚接）",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：车棚光伏午间发电骤降 35% 排查

## 1. 故障现象
嘉定光储充车棚 200kWp 屋顶光伏在晴朗正午发电功率仅 105kW（往年同期 165kW），逆变器后台提示 `PV-W302`（MPPT 降额）且第 4 路组串电流偶发跌零（`PV-W305`）。

## 2. 红外巡检与钳表定位
1. **热成像定位热斑**：运维师傅登顶（系双钩安全带）使用红外热成像仪扫描组件，发现 2# 阵列有 6 块组件长期被旁侧树荫和厚重鸟粪遮挡，局部电池片温度高达 **98℃**（与周围正常片温差 42℃，超过 20℃ 热斑判定红线），其中 1 块组件接线盒旁路二极管已热击穿。
2. **MC4 接头虚接排查**：用直流钳形表测第 4 路组串电流为 0A，排查至汇流箱入口发现一只 MC4 接头（SP-014）压接不牢、内部铜芯发黑氧化，高负荷下存在直流拉弧风险（`PV-W304` 隐患）。

## 3. 整改与长效治理
- 清洗车棚全部组件鸟粪灰尘、协调物业修剪遮挡树冠，更换旁路二极管击穿的 1 块组件；
- 剪除氧化线头，使用专用压线钳重新制作 IP68 防水 MC4 接头（SP-014）；
- 复测正午发电功率恢复至 **162kW**，全部组串电流偏差 < 3%。
""",
        },
        {
            "filename": "19_故障复盘_直流枪电子锁卡滞导致充完拔不出枪.md",
            "doc_code": "KB-CASE-007",
            "title": "故障复盘：充电结束后电子锁卡滞（DC-E110）标准应急解锁流程",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：直流枪电子锁卡滞（DC-E110）应急解锁规范

## 1. 常见场景与严禁动作
车主在手机端点击结束充电后，屏幕显示“已结算”，但拔枪时枪头机械锁扣死无法拔出，后台上报 `DC-E110`（电子锁解锁失败）。**严禁车主或现场保安用螺丝刀硬撬枪头或强行拉拽线缆**，以免折断车端插座或引发带电拉弧。

## 2. 四步安全应急解锁流程
1. **确认彻底停充断压**：运维人员远程或在桩端界面确认充电订单已终止、输出电流为 0A、直流母线电压已泄放至 **< 60V DC**；
2. **尝试软件二次解锁**：先让车主对车辆执行一次“锁车→等待 10 秒→解锁车辆”操作（部分车型由车端电子锁二次互锁），随后在桩端按压急停再复位尝试重新下发解锁脉冲；
3. **机械应急拉环解锁**：若仍无法解锁，断开该桩交流电源，打开充电枪底部的防水橡胶塞，使用专用六角扳手或拉动**机械应急解锁拉环**，轻推枪头向内顶紧消除锁舌侧向摩擦力后再水平拔出；
4. **事后换件闭环**：解锁后禁止直接继续给下一辆车使用，须挂暂停牌并更换电子锁执行器总成（备件 SP-006），空载测试锁止/解锁 20 次无卡滞后恢复上线。
""",
        },
        {
            "filename": "20_故障复盘_主直流接触器粘连告警与预充回路烧毁.md",
            "doc_code": "KB-CASE-008",
            "title": "故障复盘：直流桩主接触器粘连（DC-E106）与泄放异常（DC-E115）联动排查",
            "category": "故障案例库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 故障复盘：主直流接触器粘连（DC-E106）与泄放异常联动排查

## 1. 故障现象
宝山站 5# 120kW 直流桩在某次车主未按正常流程直接拍下急停后，再也无法启动，后台同时上报 `DC-E106`（主直流接触器粘连）与 `DC-E115`（泄放回路异常，停机 1 秒后残压仍为 410V）。

## 2. 故障机理分析
满载 200A 直流输出时频繁直接拍急停会导致直流电弧在主接触器（K1/K2，备件 SP-005）灭弧室内剧烈灼烧触点，最终造成 K1 正极接触器主触点熔焊粘连。由于 K1 无法断开，功率模块侧残余高压持续串通到枪口侧，同时过流烧断了泄放回路中的 1kΩ 泄放电阻。

## 3. 标准修复步骤
- 断开上级交流断路器并执行 LOTO 上锁，静置 10 分钟后用万用表确认直流母线残压降至 60V 以下；
- 拆检 K1/K2 接触器，使用万用表蜂鸣档测 K1 主触点在不通电状态下仍导通（确认粘连），成对更换 250A/1000V DC 主直流接触器（SP-005）；
- 同步测量并更换已开路的泄放电阻，核验停机 1 秒泄放曲线（由 750V 降至 28V < 60V，合格）。
""",
        },
        {
            "filename": "21_运营指南_上海广东浙江峰谷分时电价与储能套利策略.md",
            "doc_code": "KB-SOP-009",
            "title": "上海、广东、浙江光储充场站峰谷分时电价与两充两放套利运营策略",
            "category": "SOP知识库",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": ALL_ROLES,
            "content": """# 上海、广东、浙江光储充场站峰谷分时电价与储能套利策略

## 1. 两充两放核心运行逻辑
光储充一体化电站通过储能系统（BESS）在电价低谷时段从电网充电（或消纳午间富裕光伏绿电），在电价尖峰/高峰时段向充电桩放电供车充电，既赚取峰谷价差，又降低场站变压器最大需量电费。

## 2. 重点区域分时策略对比表
| 区域 | 典型谷电时段 | 典型尖峰/高峰时段 | 典型峰谷价差(元/kWh) | 推荐储能充放策略 |
| :--- | :--- | :--- | :--- | :--- |
| 上海 | 22:00 - 次日 06:00 | 08:00-11:00, 18:00-21:00（夏季含尖峰） | 0.85 ~ 1.15 | 夜间谷电满充(00:00-06:00) → 早高峰放电 → 午间光伏补电(11:30-13:30) → 晚高峰放电（两充两放） |
| 广东 | 00:00 - 08:00 | 10:00-12:00, 14:00-19:00（尖峰电价上浮25%） | 0.90 ~ 1.25 | 凌晨谷电满充 → 上午高峰放电 → 午间平段/光伏快补 → 下午尖峰满功率放电，严控 SOC 放电底线 ≥ 10% |
| 浙江 | 22:00-08:00, 11:00-13:00（午间深谷） | 08:00-11:00, 13:00-22:00（含晚尖峰） | 0.80 ~ 1.10 | 充分利用夜间与午间 11:00-13:00 双谷段实现标准两充两放，严禁尖峰时段从电网补电 |

## 3. 变压器防超容需量保护
当充电场站瞬时总负荷超过变压器额定容量的 **85%** 时，EMS 自动触发储能放电削峰（需量控制），避免触发电网按月收取的高额超容罚金；同时系统自动提醒管理员关注高峰负荷特巡。
""",
        },
        {
            "filename": "22_管理员专享_场站SLA违约扣款与站长季度绩效评分细则.md",
            "doc_code": "KB-ADMIN-002",
            "title": "【管理层专享】场站 SLA 违约扣款与站长季度绩效评分细则",
            "category": "运维制度",
            "version": "v2.0",
            "status": "active",
            "allowed_roles": STATION_MGMT_ROLES,
            "content": """# 【管理层专享】场站 SLA 违约扣款与站长季度绩效评分细则

> 保密范围：仅平台管理员、项目管理员、站长可查阅，一线运维员工无权访问本制度。

## 1. 场站设备在线率 SLA 考核红线
- 直流快充桩月度综合可用率目标 **≥ 98.5%**；液冷超充示范站目标 **≥ 99.0%**。
- 可用率每低于目标 0.5 个百分点，扣减当月外包运维服务费 **3%**；单枪连续停运超 72 小时且无备件在途记录的，单次违约扣款 **2000 元**。

## 2. 站长季度绩效评分权重
- 场站设备在线率与一次修复率：**40 分**
- 工单按期闭环率（无逾期）：**25 分**
- 安全零事故与两票三制合规抽查：**20 分**
- 储能峰谷套利达成率：**15 分**

季度总分低于 75 分取消当季运维奖金；连续两季度低于 70 分启动站长调岗评估。
""",
        },
    ]

    for md in md_docs:
        out = CORPUS_DIR / md["filename"]
        out.write_text(md["content"].strip() + "\n", encoding="utf-8")
        manifest.append({
            "doc_code": md["doc_code"],
            "title": md["title"],
            "category": md["category"],
            "file_path": md["filename"],
            "version": md["version"],
            "status": md["status"],
            "allowed_roles": md["allowed_roles"],
        })

    manifest_path = CORPUS_DIR / "corpus_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


if __name__ == "__main__":
    items = build_all()
    print(f"Generated {len(items)} industrial KB corpus files in {CORPUS_DIR}")
    by_ext: dict[str, int] = {}
    for it in items:
        ext = Path(it["file_path"]).suffix.lower()
        by_ext[ext] = by_ext.get(ext, 0) + 1
    print("By format:", by_ext)
