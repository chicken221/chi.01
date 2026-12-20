# 规则配置与输出格式（FORMAT）

本文件是 `SKILL.md` 的补充：规定脚本各子命令的规则文件格式、`result.json` 的字段约定与一个最小示例。所有示例均为**示意**，不冒充正式案例结果。

## 1. 规则文件格式

### 1.1 缺失标记覆盖（`--rules`，可选）
```json
{
  "default": {"missing_tokens": ["NA", "-999", "blank"]},
  "columns": {
    "conc": {"missing_tokens": ["<LOD", "ND", "n.d."]}
  }
}
```
默认已内置常见标记（空串、`-999`、`NA`、`NULL`、`ND`、`<LOD`、`未检测` 等），覆盖仅在字典另有约定时使用。

### 1.2 单位换算映射（`convert-units --mapping`）
```json
{
  "columns": {
    "conc": {
      "from_unit": "ug/mL",
      "to_unit": "mg/L",
      "unit_column": "conc_unit",
      "factor": 1,
      "offset": 0,
      "precision": 1
    }
  }
}
```
- `unit_column` 存在时只转换「该行单位 == from_unit」的单元格，并把该单位列改写为 `to_unit`；缺失则整列转换。
- 数值用 `Decimal` 运算，`precision` 为保留的小数位数；不设则 `normalize()`，不静默丢有效位。

### 1.3 异常判定上下限（`flag-outliers --limits`）
```json
{
  "columns": {
    "conc": {"min": 0, "max": 1000},
    "temp": {"min": -5, "max": 50}
  }
}
```
缺失/检出限标记（`-999`、`ND`、`<LOD`、空串）在异常检测前被跳过；其余数值按物理上下限 + IQR（1.5 倍四分位距）双重判定，只标记不删除。

### 1.4 编码显式映射（`fix-encoding --mapping`，可选）
```json
{"replacements": {"åŒ—åŒ–": "北化"}}
```
优先用字典给出的显式映射；否则只做「cp1252/latin-1 回绕 + UTF-8 优先、GB18030 兜底」的保守修复，宁可少改、不静默改错。

## 2. `result.json` 字段约定

`assemble` 会：1) 原样保留 `output_contract` 全部字段；2) 把能对应的字段填成实际结果。常见字段映射：

| 契约字段 | 填充来源 |
| --- | --- |
| `case_id` | case.json 的 case_id |
| `cleaned_table` | 清洗后 CSV 文件名 |
| `quality_report` | 质量报告文件名 |
| `summary` | 质量报告 `summary`（变更数、缺失/异常分类计数） |
| `missing` / `outliers` | 缺失/异常报告全文 |
| `duplicates` | `{"removed": N, "log": ...}` |
| `conversions` | `{"converted": N, "log": ...}` |
| `status` | `success / partial / failed` |
| `notes` | 变更数与来源定位一句话 |

**契约里无法自动对应的字段，由 Agent 按契约语义补全；不得留空占位冒充完成。**

## 3. 最小结果示例（示意）
```json
{
  "case_id": "example-positive-001",
  "cleaned_table": "conv.csv",
  "quality_report": "quality_report.json",
  "summary": {"n_changes": 3, "changes_by_action": {"fix_encoding": 1, "dedupe_remove": 1, "unit_convert": 1}},
  "missing": {"totals": {"empty": 1, "placeholder": 1, "below_lod": 1, "not_detected": 1}},
  "outliers": {"totals": {"physical": 2, "iqr": 0}},
  "duplicates": {"removed": 1},
  "conversions": {"converted": 1},
  "status": "success",
  "notes": "changes=3；详见 changes_all.jsonl 与 quality_report.json"
}
```
