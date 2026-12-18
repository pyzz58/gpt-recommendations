# M08 检验报告识别与一致性核对

版本：6；状态：W08已完成文字PDF与清晰合成PNG的实际读取、来源坐标、实例匹配、确定性比较、集中复核和范围跳过；W14新增两页图像扫描、续页表头复用和轻度旋转JPEG的独立合成验证。真实医院版式及临床用途仍待后续验证。代码位置：`backend/cra_app/laboratory/`。

## 对应理论和任务

理论：CRA-R013、CRA-R015、CRA-R016、CRA-R017、CRA-R034、CRA-R035、CRA-R038。完整内容及出处见[理论清单](../../theory/REQUIREMENTS.md)与[对照表](../../traceability/INDEX.md)。

工作包：CRA-W08、CRA-W14。验收场景：CRA-S19、CRA-S20、CRA-S21、CRA-S22、CRA-S36、CRA-S39。依赖模块：M01、M03、M04、M07、M12。

## 输入、输出和负责的数据

- 输入：检验报告图像或人工源字段、EDC快照、实例映射、单位和逻辑规则。
- 输出：可回查候选字段、人工确认/跳过、匹配状态、字段比对结果及具体差异。
- 负责的数据：LabReportVersion、LabObservation、FieldConfirmation、MatchDecision、Comparison。

## 实现方法

V1A/W08自动读取源文件→提取/定位与结构校验→对象匹配→确定性比对；低可信和歧义集中复核，少量失败补录或跳过。V1B/W14增强复杂格式，复用同一管道。先对象、采样、项目、初检复查和修订对应，再用Decimal和批准单位映射比较。歧义候选供用户核实，不能按最接近数值自动选。

具体服务路径和字段共同遵守[接口](../API_CONTRACTS.md)及[数据模型](../DATA_MODEL.md)。实现时本模块通过公开服务调用依赖，不直接改对方数据表。异步处理、幂等、权限、版本及历史适用共同约定。

## 工作边界

自动提取候选不冒称CRA核实；跳过不标正常；未知单位不猜换算；一致只指本次字段。图像自动核对仅此模块，不扩至其他临床原始资料。

## 验收与变更

本模块验收采用场景：CRA-S19、CRA-S20、CRA-S21、CRA-S22。场景期望见[质量验收](../QUALITY.md)，实现证据在完成任务后追加；本文件存在不等于功能实现。

换OCR只替adapter和识别验证；单位/逻辑规则内容版本化。若匹配身份契约变更，必须同步M07、M09和报告范围。

理论变更先从固定编号定位到本文件，再确认是否改变配置、服务策略、供应商adapter或数据/API契约，按[同步规则](../../traceability/SYNC_POLICY.md)留下记录。

## 2026-10-29用户决定对应修订

W08包含支持格式的实际自动读取、提取/定位和EDC比较；W14只增强复杂格式。结构/身份/字段检查通过可形成自动比较候选，低可信/歧义/异常集中复核，正常范围批量确认。少量失败可补录或跳过依赖路径，不能以全量手录/机械逐字段确认交付减负。自动候选不冒称人工核实。

详细输入、状态、边界与开发阶段按[WORKFLOW_CONTRACTS](../WORKFLOW_CONTRACTS.md)。本节与旧实现方法不一致时采用本节；设计更新不等于功能已经完成。

## v0.4技术实施补齐

文字/图像/表格结构/实例匹配/比较完整管道，实际自动化及负担评估。 实现契约见[LAB_AUTOMATION.md](../LAB_AUTOMATION.md)，当前任务的进入条件/交接见[完整实施路径](../../plan/IMPLEMENTATION_PATH.md)。理论和任务编号保持；本轮文档不是业务功能完成证据。

## v0.5成熟组件复用

PaddleOCR/表格结构为首候选，Docling作对照；界面复用AG Grid Community和React-PDF，仅定制临床匹配、差异/未知和坐标适配。 具体上游、许可、替代范围和任务接法见[复用评估](../REUSE_ASSESSMENT.md)及[目录](../reuse-catalog.json)。本轮仅选型和来源核对，尚未安装/集成验证。

## W08实际实现

- 文字PDF由pdfplumber直接读取可定位表格；清晰PNG由Docling 2.145.0在隔离Python 3.12进程中读取，主应用仍为Python 3.13，不把provider依赖混入业务环境。
- 每份报告创建持久`lab_recognition_jobs`记录并保存provider/model版本；识别候选保留源页、表格、行、字段cell bbox和原文。
- 来源字段、CRA更正、确认和跳过分别追加保存。通过结构/身份/实例校验的候选可批量确认，低可信、歧义、差异和未知集中复核。
- 先按中心、受试者、项目、采样日/可用时间、访视、样本和初检/复查实例匹配，再按Decimal、比较符和单位比较。多候选返回ambiguous，不按数值近似挑选。
- 比较结果区分agreement、value_difference、logic_difference、unit_review、not_seen_in_export、not_comparable、unreadable和not_checked_by_user；不输出全局安全结论，也不自动判PD。
- 差异可显式关联M06的`edc_correction`待办，保留比较范围、未知和来源；关联动作本身不完成问题。

W08支持的合成范围、关键字段结果、耗时和限制见[LAB_AUTOMATION_SCOPE](../../validation/LAB_AUTOMATION_SCOPE.md)。该证据是synthetic/provider工程验证，不是真实临床性能或全版式支持。

2026-11-01复核补充：人工更正按完整有效决策链折叠，confirm不会恢复原OCR值；参考上下限和报告级上下文分别保留。检验上传改为持久Job/Outbox/Procrastinate worker，带租约和显式重试；页眉身份/日期可一次校验后供不重复这些字段的结果行复用。隔离Docling环境使用`provider-locks/ocr-*.txt`完整哈希锁。

独立复核再次补充：`succeeded`作业的重复投递直接返回既有报告，不读取源文件、不调用provider、不追加候选或完成审计。公开retry只在running租约仍有效时返回冲突；租约过期后重排同一Job。每次claim的attempt、worker owner和未过期租约共同构成fencing条件，旧attempt迟到不能写入新结果，已存在的CRA更正和候选保持。

## W14复杂格式实现记录

SupportProfile升级为`synthetic-lab-v2`：新增图像型两页扫描PDF和轻度旋转JPEG的声明范围。扫描样本包含独立键值报告上下文表；识别层将其绑定到结果行并保留页码、表格和单元格坐标。后续表格没有可识别表头时，只在列结构兼容的条件下继承紧邻前一表头，来源记录`header_inherited`、原表号和页码；列结构不兼容时不猜测。

跨格说明文字不再被当作检验行。无字母的可疑单位、逗号小数和其他未稳定解释的数值保留`needs_review`，不进入自动比较。实际Docling评估中，6/6行恢复、关键字段零错误、5/6行结构可用、1行集中复核、0人工补录；比较结果为5项一致、1项不可直接比较。证据只覆盖已声明合成格式，详见[OCR_EVALUATION](../../validation/OCR_EVALUATION.md)。

## 2026-12-18边界复核

CRA-R046仅增加筛选期文字可提取病历的入排证据核对，使用独立`eligibility/`确定性provider和病历文字锚点。它不复用或扩展检验报告图片OCR，不把普通病历照片当检验报告识别，也不改变既有W08/W14识别、比较和人工复核链路。
