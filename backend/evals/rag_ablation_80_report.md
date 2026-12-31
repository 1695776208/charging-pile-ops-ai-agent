# 《充电桩运维新项目》RAG V1→V3 五档消融实验报告（50 标准回归 + 30 地狱级 Hard Set）

## 一、真实线上底座与解析统计
- **数据库文档总数**：`27` 份 | **解析引擎分布**：`{"native_markdown": 16, "mineru_cloud_v4": 5, "python_docx_structured": 3, "openpyxl_table_md": 3}`
- **Zilliz Cloud 向量库**：`charging_ops_kb`（`ok=True`, `row_count=186`, `embedding=BAAI/bge-m3`）
- **V2c 实测模式分布**：`{"hybrid_bm25_milvus_rrf_rerank": 66, "empty_refusal": 14}`
- **V3 自适应路由分布**：`{"adaptive_fast_exact_code": 13, "hybrid_bm25_milvus_rrf_rerank": 53, "empty_refusal": 14}`（快车道命中 `13` 题 P50=`4.0ms` | 慢车道 P50=`467.3ms`）

## 二、五档消融总览（Std50 回归集 vs Hard30 对抗集 vs 80题总计，全程 `use_cache=False` 真实冷查询实测）

| 实验档位 | Std50 通过率 | **Hard30 通过率** | **80题总通过率** | 80题 Hit@1 | 80题 MRR | P50 / P95 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| V1 旧版（pypdf + 400字硬切） | 68.0% | **46.7%** | **60.0%** | 65.0% | 0.6958 | 5.3 / 5.6 |
| V2a（MinerU + 父子 + 缓存BM25） | 96.0% | **53.3%** | **80.0%** | 86.2% | 0.8729 | 3.4 / 4.2 |
| V2b（+ 并发 Zilliz BGE-M3 + RRF） | 96.0% | **66.7%** | **85.0%** | 86.2% | 0.8917 | 279.6 / 388.4 |
| V2c（+ Top-8 收敛 Rerank，无快车道） | 98.0% | **90.0%** | **95.0%** | 95.0% | 0.9656 | 460.3 / 652.3 |
| V3 终版（+ 自适应快车道 + 并发 + 缓存） | 98.0% | **90.0%** | **95.0%** | 95.0% | 0.9656 | 460.6 / 583.2 |

## 三、Hard Set 30 题分维度消融明细（最能体现每层组件的真实价值！）

| Hard Set 维度 | V1 旧版 | V2a 缓存BM25 | V2b +Milvus向量 | V2c +Rerank | **V3 自适应终版** |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Hard-1. 零专业词大白话口语题 (10题) | 70.0% | 20.0% | 80.0% | 90.0% | **90.0%** |
| Hard-2. 跨 2 篇文档多跳综合题 (8题) | 37.5% | 62.5% | 100.0% | 75.0% | **75.0%** |
| Hard-3. 近邻库外新能源陷阱拒答题 (6题) | 0.0% | 66.7% | 0.0% | 100.0% | **100.0%** |
| Hard-4. 旧版钓鱼与易混干扰题 (6题) | 66.7% | 83.3% | 66.7% | 100.0% | **100.0%** |

## 四、V3 终版剩余 Bad Case 归因清单（共 4 条）

- `Q28` [multi_hop] 储能电池舱 3 号簇充电末端压差 210mV 容量缩水的根本原因和最终修复后压差是多少？ -> Top4=['KB-CASE-004', 'KB-PDF-004', 'KB-XLSX-001', 'KB-CASE-004'] | missing_kw=['38mV'] | missing_docs=[] | reranks=[]
- `H08` [colloquial_semantic] 为啥大卡车来这把枪充不了电老握手失败，旁边小轿车却充得好好的？ -> Top4=['KB-MANUAL-001'] | missing_kw=[] | missing_docs=[] | reranks=[]
- `H12` [multi_doc_hop] 直流桩报 DC-E104 绝缘报警，国标硬停机红线是多少欧姆每伏？若是绝缘监测板坏了换哪个备件编号？ -> Top4=['KB-CASE-001', 'KB-XLSX-001', 'KB-FAULT-002', 'KB-XLSX-002'] | missing_kw=[] | missing_docs=['KB-PDF-001'] | reranks=[]
- `H14` [multi_doc_hop] 雷暴后发现防雷器窗口变红报 DC-E119，必须在多少小时内更换？对应的备件编号和额定放电电流是多少？ -> Top4=['KB-XLSX-001', 'KB-XLSX-002'] | missing_kw=[] | missing_docs=['KB-PDF-005'] | reranks=[]
