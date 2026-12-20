# scientific-data-cleaning：使用与方法说明

面向科研表格的**非破坏、可复现**数据清洗 Skill。它把「缺失分类 / 异常标记 / 近似去重 / 可逆单位与编码转换 / 字段级质量报告」组织成一条先读字典、全程留痕、可独立复核的流水线，交付清洗表 + 质量报告 + 变更日志。

## 1. 用途与适用条件
- **解决什么问题**：科研数据进入分析前常见的脏数据——列名缩写、缺失写成 `-999`/空格、同一字段单位不统一（mg/L vs μg/mL）、近似重复记录、编码乱码、质量报告与结果表对不上。
- **适用**：输入包含**数据字典 + 字段语义 + 单位/QC 规则 + 清洗工单**的表格任务，要求交付可直接复算的清洗结果。
- **不适用**：统计建模与假设检验、图表美化与出版排版、数据库运维与权限治理、实验设计、论文写作；也不对缺失/非法源值做插补、不推断总体统计。

## 2. 调用方式
运行环境给定了 `/input/case.json`（含数据、字典、规则、工单、`output_contract`）与 `task.md`。加载本 Skill 后按 `SKILL.md` 的标准工作流执行；确定性微工具在 `scripts/` 下：

```bash
python3 scripts/cleaning.py inspect --case /input/case.json
python3 scripts/cleaning.py read-table --in <数据文件> --out /app/work/table.csv
python3 scripts/cleaning.py fix-encoding --table table.csv --out fixed.csv --log changes_enc.jsonl
python3 scripts/cleaning.py classify-missing --table fixed.csv --out missing.json
python3 scripts/cleaning.py dedupe --table fixed.csv --keys <主键列> --out dedup.csv --log changes_dedup.jsonl
python3 scripts/cleaning.py convert-units --table dedup.csv --mapping units_map.json --out conv.csv --log changes_units.jsonl
python3 scripts/cleaning.py flag-outliers --table conv.csv --out outliers.json --limits limits.json
python3 scripts/cleaning.py make-report --cleaned conv.csv --changes changes_all.jsonl --missing missing.json --outliers outliers.json --out quality_report.json
python3 scripts/cleaning.py assemble --contract /input/case.json --table conv.csv --report quality_report.json --missing missing.json --outliers outliers.json --changes changes_all.jsonl --out /app/output/result.json
```

## 3. 输入 / 输出
- **输入**：`/input/case.json`（数据文件路径、数据字典、单位/QC 规则、清洗工单、`output_contract`）。
- **输出**（均在 `/app/output/`）：`result.json`（契约全字段 + `case_id`）、清洗后 CSV、原始快照、`changes_all.jsonl`、规则/映射表、`quality_report.json`、`run.log`。

## 4. 关键方法
1. **字典先行**：每个字段的处理规则和依据都来自数据字典，不做无依据的通用脚本处理。
2. **非破坏留痕**：先快照原始文件；每个改动记录「行、字段、原值、新值、规则、依据」。
3. **缺失分类不插补**：区分未检测 / 低于检出限 / 录入缺失 / 真值 0，只标注。
4. **异常标记不删除**：物理上下限 + IQR 双重判定，默认只标记并说明理由。
5. **近似去重**：主键归一化（大小写/空白/单位写法）后识别近似重复，按「保留哪条」规则裁决。
6. **无损转换**：单位/编码/日期/科学计数法用 `Decimal` 与字符串中间态，留映射表，不丢精度。
7. **报告一致性自检**：质量报告数字由清洗后表重新统计生成，`verify.py` 逐项复核，保证报告数字与结果表一致。

## 5. 限制
- 仅处理表格型数据；跨表主键对齐、多源合并需要 Agent 结合字典额外编排，脚本提供单表原语。
- 脚本与工单冲突时以工单为准；脚本是复用工具，不是固定答案。
- 对「无法判断」的编码/单位/主键冲突只标注待核，不做无依据猜测。

## 6. 失败处理与自查
- 三态：`success`（全流程完成）/ `partial`（写清未完成项与原因）/ `failed`（写清失败点）。
- 自查命令（三项全 `pass` 才算通过）：
```bash
python3 scripts/verify.py contract --result result.json --contract /input/case.json
python3 scripts/verify.py report --cleaned conv.csv --report quality_report.json
python3 scripts/verify.py changelog --table conv.csv --changes changes_all.jsonl
```

## 7. 最小调用示例
见 `examples/`：`examples/positive/` 为一份含注入故障的正例（含调用与示意输出），`examples/negative/` 为异常反例。二者均**标记为示例**，不是正式考题结果。
