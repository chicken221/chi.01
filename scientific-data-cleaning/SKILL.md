---
name: scientific-data-cleaning
description: 科研数据清洗（非破坏、可复现）：先读数据字典与单位/QC规则，再按工单完成缺失分类、异常标记、近似去重、可逆单位/编码转换，并生成「数字由清洗后表统计而来」的字段级质量报告。适用于给定数据字典+清洗工单、要求交付可复核清洗结果与报告的科研表格任务；不插补缺失、不推断总体统计。
---

# 科研数据清洗与处理（非破坏 · 可复现 · 可核验）

## 定位与边界
- **适用**：给定数据字典 + 字段语义 + 单位/QC 规则 + 清洗工单，交付清洗表 + 字段级质量报告 + 可复算证据。
- **不适用**：统计建模/假设检验、图表美化、数据库运维、实验设计、论文写作。
- **硬边界**：本 Skill **不插补**缺失或非法源值、**不推断**总体统计量。缺失/异常只标注、只记录，不补造。

## 铁律（违反即错）
1. **先读字典再动数据**：必须先读 `/input/case.json` 的数据字典、字段语义、单位/QC 规则与清洗工单，再碰任何数据。禁止凭列名缩写猜语义。
2. **非破坏 + 全程留痕**：任何改动前先落盘原始快照；每个改动记 `(行/记录, 字段, 原值, 新值, 规则, 依据)`。禁止覆盖原始文件。
3. **缺失只标注不插补**：区分「未检测 / 低于检出限 / 录入缺失 / 真值 0」。禁止均值/中位数/众数填充；禁止把「检测为 0」当缺失。
4. **异常标记优先**：用物理上下限 + 分布（IQR）判定；默认「标记 + 说明理由」，是否剔除/盖帽严格按工单执行并记录。
5. **去重用真实主键**：样品编号/时间戳/受试者标识；先对大小写、空白、单位写法做归一化再识别近似重复；明确保留哪一条及依据。
6. **转换无损可逆**：单位/编码/日期/科学计数法转换用 `Decimal` 或字符串中间态，保留有效位，留映射表；禁止静默丢精度、禁止把日期转成纯文本。
7. **报告数字 = 结果表**：质量报告必须由清洗后表统计生成（用脚本，不手写数字），报告里每个数字都能在结果表里查到来源。
8. **诚实兜底**：空表/全列缺失/乱码/单位不明/主键冲突/文件损坏/权限不足，分别标「材料缺失 / 无法判断 / 运行失败」，不静默、不捏造。

## 标准工作流
1. 读 `/input/case.json` 与 `task.md`；用 `cleaning.py inspect` 定位数据文件路径、字典、单位/QC 规则、工单与 `output_contract`。
2. 建 `/app/work`，把原始输入**逐字节快照**到 `/app/work/raw/`，记录 sha256。
3. 用 `read-table` 把输入统一转成 UTF-8 CSV（中间格式），记录行列数。
4. 按工单顺序执行（子命令与工单动作一一对应；工单未覆盖的步骤用 pandas 等价实现并记录规则）：
   `fix-encoding` → `classify-missing` → `dedupe` → `convert-units` → `flag-outliers` → `make-report`。
5. 每步写独立变更日志（JSONL），最后合并为 `changes_all.jsonl`。
6. 跑 `verify.py` 三项自检（契约完整性 / 报告-表一致性 / 变更日志可定位），不通过就修，最多修 2 轮。
7. `assemble` 组装 `result.json`：保留 `output_contract` **全部字段** + `case_id`，把真实结果填入契约字段；脚本无法自动对应的字段由你按契约语义补全。
8. 把清洗表、原始快照、变更日志、规则表、质量报告、运行日志、`result.json` 全部写到 `/app/output/`。
9. `status` 诚实标 `success / partial / failed`；`partial` 必须写清未完成部分与原因。

## 输出契约
- **`/app/output/result.json`**：必须包含 `output_contract` 的每一个字段（键名与类型原样保留）+ `case_id`。可追加 `evidence_*` 证据字段，但不得删改契约原有字段。
- 同时落盘（都属 `/app/output/`）：清洗后表（CSV）、原始快照、`changes_all.jsonl`、规则/映射表、`quality_report.json`、`run.log`。
- 三态说明：`success` 全流程完成；`partial` 明确列出未完成项与原因；`failed` 写清失败点。

## 确定性微工具
```bash
SK=/skills/weekly-skill/scripts/cleaning.py
V=/skills/weekly-skill/scripts/verify.py
python3 "$SK" inspect --case /input/case.json
python3 "$SK" read-table --in <数据文件> --out /app/work/table.csv
python3 "$SK" fix-encoding --table t.csv --out fixed.csv --log changes_enc.jsonl [--mapping enc_map.json]
python3 "$SK" classify-missing --table fixed.csv --out missing.json [--rules rules.json]
python3 "$SK" dedupe --table fixed.csv --keys <主键列> --keep first --out dedup.csv --log changes_dedup.jsonl
python3 "$SK" convert-units --table dedup.csv --mapping units_map.json --out conv.csv --log changes_units.jsonl
python3 "$SK" flag-outliers --table conv.csv --out outliers.json [--limits limits.json]
python3 "$SK" make-report --cleaned conv.csv --changes changes_all.jsonl --missing missing.json --outliers outliers.json --out quality_report.json
python3 "$SK" assemble --contract /input/case.json --table conv.csv --report quality_report.json --missing missing.json --outliers outliers.json --changes changes_all.jsonl --out /app/output/result.json
python3 "$V" contract --result /app/output/result.json --contract /input/case.json
python3 "$V" report --cleaned conv.csv --report quality_report.json
python3 "$V" changelog --table conv.csv --changes changes_all.jsonl
```
脚本找不到时：先 `find / -name cleaning.py -path '*weekly-skill*' 2>/dev/null` 定位；仍找不到就按本 Skill 逻辑用 pandas 在 `/app/work` 等价实现，规则保持一致。脚本与工单冲突时**以工单为准**，脚本只是可复用工具，不是固定答案。

## 异常处置（可靠体验）
- **空表/全列缺失**：结果置空，`status=failed` 或 `partial` + 说明，不编造。
- **编码乱码**：`fix-encoding` 修复；改不了就保留乱码原文并标「待核」。
- **单位不明**：标「单位未报告」，不擅自换算。
- **主键冲突**：无法自动裁决时标「待人工确认」，不静默删。
- **文件损坏/权限不足**：记录错误信息，`partial/failed`，不假装成功。
