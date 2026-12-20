# 正例 / 最小调用示例（示意，非正式考题）

`raw_table.csv` 是一份**示意**数据，人为注入六类故障：编码乱码（`åŒ—åŒ–`）、录入缺失（`-999`、空串）、未检测（`ND`）、低于检出限（`<LOD`）、近似重复（`A-01` vs `a-01 `）、单位不统一（`ug/mL`）与物理异常（`conc=1500`、`temp=-30.0`）。

## 调用方式（示意）
```bash
SK=../../scripts/cleaning.py
python3 $SK snapshot --in raw_table.csv --out work/raw
python3 $SK read-table --in raw_table.csv --out work/table.csv
python3 $SK fix-encoding --table work/table.csv --out work/fixed.csv --log outputs/changes_encoding.jsonl
python3 $SK classify-missing --table work/fixed.csv --out outputs/missing.json
python3 $SK dedupe --table work/fixed.csv --keys sample_id --keep first --out work/dedup.csv --log outputs/changes_dedupe.jsonl
python3 $SK convert-units --table work/dedup.csv --mapping units_map.json --out work/conv.csv --log outputs/changes_units.jsonl
python3 $SK flag-outliers --table work/conv.csv --out outputs/outliers.json --limits limits.json
cat outputs/changes_*.jsonl > outputs/changes_all.jsonl
python3 $SK make-report --cleaned work/conv.csv --changes outputs/changes_all.jsonl --missing outputs/missing.json --outliers outputs/outliers.json --out outputs/quality_report.json
python3 $SK assemble --contract case.json --table work/conv.csv --report outputs/quality_report.json --missing outputs/missing.json --outliers outputs/outliers.json --changes outputs/changes_all.jsonl --out outputs/result.json
```

## 示意输出（节选，完整见 `outputs/`）
清洗后表：乱码已修复为「北化」，近似重复行 `a-01 ` 已去除，`ug/mL` 行单位已统一为 `mg/L`，缺失/未检测/低于检出限/真值 0 分列标注。

`outputs/result.json` 节选：
```json
{
  "case_id": "example-positive-001",
  "summary": {"n_changes": 3, "changes_by_action": {"fix_encoding": 1, "dedupe_remove": 1, "unit_convert": 1}},
  "missing": {"totals": {"empty": 1, "placeholder": 1, "below_lod": 1, "not_detected": 1}},
  "outliers": {"totals": {"physical": 2, "iqr": 0}},
  "status": "success"
}
```

> 本目录所有输入与输出均为**示意样例**，用于说明接口与流程，不代表正式案例。
