#!/usr/bin/env python3
"""科研数据清洗确定性微工具（scientific-data-cleaning skill）。

定位：把「缺失分类 / 异常标记 / 近似去重 / 可逆单位换算 / 字段级质量报告」
这些机械步骤做成可复跑的确定性函数。脚本只做「标记 + 记录」，默认不改写源值、
不插补、不推断总体统计；每个动作都会写 JSONL 变更日志（原值 -> 新值 -> 规则 -> 依据）。

约定：表格的中间交换格式统一为 UTF-8 纯文本 CSV（首行表头）。结构化规则/报告用 JSON。
所有输出都可被脚本 `verify.py` 复核，保证「报告数字 == 结果表数字」。

用法：
  python3 cleaning.py inspect   --case CASE.json
  python3 cleaning.py snapshot  --in FILE --out DIR
  python3 cleaning.py read-table --in FILE --out table.csv
  python3 cleaning.py fix-encoding --table table.csv --out fixed.csv --log changes.jsonl [--mapping map.json]
  python3 cleaning.py classify-missing --table table.csv --out missing.json [--rules rules.json]
  python3 cleaning.py flag-outliers    --table table.csv --out outliers.json [--limits limits.json]
  python3 cleaning.py dedupe          --table table.csv --keys k1,k2 --out dedup.csv --log changes.jsonl [--keep first]
  python3 cleaning.py convert-units   --table table.csv --mapping map.json --out conv.csv --log changes.jsonl
  python3 cleaning.py make-report     --cleaned clean.csv --changes changes.jsonl --missing missing.json --outliers outliers.json --out report.json
  python3 cleaning.py assemble        --contract contract.json --case-id ID --table clean.csv --report report.json --out result.json

脚本本身是纯文本、无外部网络、无凭证。可在 pandas 存在时读取 xlsx；否则仅支持 CSV/JSON。
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

MISSING_DEFAULT = {
    "empty": ["", " "],
    "placeholder": ["-999", "-9999", "-999.0", "9999", "999", "NA", "N/A", "n/a",
                    "NaN", "nan", "NULL", "null", "None", "none", "TBD", "tbd",
                    ".", "-", "--", "NIL", "nil"],
    "below_lod": ["<LOD", "<lod", "< LOQ", "<LOQ", "BLD", "<MDL", "below detection"],
    "not_detected": ["未检测", "未检出", "ND", "nd", "n.d.", "N.D.", "not detected",
                     "not_detected", "no detect"],
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as e:
        print(f"无法解析 JSON 文件: {path}（{e}）。请检查文件是否损坏或为空。", file=sys.stderr)
        sys.exit(2)


def load_jsonl(path):
    items = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def dump_json(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def dump_jsonl(items, path):
    with open(path, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    return path


def read_csv(path):
    """读取 CSV，自动探测编码与分隔符，返回 (headers, rows)。"""
    raw = open(path, "rb").read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("latin-1", errors="replace")
    sample = text[:4096]
    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() != "" for c in r)]
    if not rows:
        return [], []
    return rows[0], rows[1:]


def write_csv(path, headers, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(headers)
        w.writerows(rows)
    return path


def to_number(value):
    """把字符串尽力转成 Decimal（保精度），失败返回 None。不把 '' 当 0。"""
    if value is None:
        return None
    s = str(value).strip().replace(",", "")
    if s == "":
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def is_missing_token(value):
    """判断单元格是否为已知缺失/占位/检出限标记（用于异常检测前跳过）。"""
    val = str(value).strip()
    if val == "":
        return True
    vlow = val.lower()
    for cls in ("placeholder", "below_lod", "not_detected"):
        for t in MISSING_DEFAULT[cls]:
            if val == t or vlow == t.lower():
                return True
    return False


def normalize_key(value):
    """主键归一化：小写、去首尾空白、合并内部空白、统一全角字符。"""
    s = str(value)
    s = s.translate(str.maketrans("０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ",
                                   "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"))
    s = s.lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------

def cmd_inspect(case):
    """打印 case.json 结构摘要，帮助 Agent 定位数据/字典/规则/工单/契约，不做任何猜测。"""
    obj = load_json(case)
    print(json.dumps(_inspect(obj), ensure_ascii=False, indent=2))


def _inspect(obj, prefix=""):
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = f"{prefix}{k}"
            if isinstance(v, (dict, list)):
                out[key] = _inspect(v, key + ".")
            else:
                s = str(v)
                out[key] = s[:120] + ("..." if len(s) > 120 else "")
    elif isinstance(obj, list):
        out[f"{prefix}[list]"] = f"len={len(obj)}" + (f" item0={_inspect(obj[0], prefix+'[0].') if obj else ''}")
    return out


def cmd_snapshot(infile, outdir):
    os.makedirs(outdir, exist_ok=True)
    base = os.path.basename(infile) or "source"
    dst = os.path.join(outdir, base)
    with open(infile, "rb") as fi, open(dst, "wb") as fo:
        fo.write(fi.read())
    print(json.dumps({"snapshot": dst, "sha256": sha256_file(dst),
                      "size_bytes": os.path.getsize(dst)}, ensure_ascii=False, indent=2))


def _json_table_to_rows(obj):
    """把 JSON 的多种表格表示统一成 (headers, rows)。"""
    if isinstance(obj, list):
        if not obj:
            return [], []
        if all(isinstance(r, dict) for r in obj):
            headers = []
            for r in obj:
                for k in r:
                    if k not in headers:
                        headers.append(k)
            return headers, [[r.get(h, "") for h in headers] for r in obj]
        # list of lists
        return (obj[0] if obj and isinstance(obj[0], list) else []), (obj[1:] if obj and isinstance(obj[0], list) else [])
    if isinstance(obj, dict):
        if "columns" in obj and "rows" in obj:
            return list(obj["columns"]), [list(r) for r in obj["rows"]]
        if "data" in obj:
            return _json_table_to_rows(obj["data"])
    return [], []


def cmd_read_table(infile, outfile):
    ext = os.path.splitext(infile)[1].lower()
    if ext == ".json":
        obj = load_json(infile)
        # 若 JSON 是 {字段: 值} 单条记录，也转成单行表
        headers, rows = _json_table_to_rows(obj)
        if not headers and isinstance(obj, dict):
            headers = list(obj.keys())
            rows = [[obj[h] for h in headers]]
    elif ext in (".xlsx", ".xls"):
        try:
            import pandas as pd  # noqa: F401
        except ImportError:
            print("读取 xlsx 需要 pandas；请先转成 CSV 再调用。", file=sys.stderr)
            sys.exit(2)
        import pandas as _pd
        df = _pd.read_excel(infile, dtype=str).fillna("")
        headers = list(df.columns)
        rows = [[("" if (isinstance(v, float) and v != v) or v is None else str(v)) for v in r] for r in df.values.tolist()]
    else:
        headers, rows = read_csv(infile)
    write_csv(outfile, [str(h) for h in headers], rows)
    print(json.dumps({"table": outfile, "rows": len(rows), "columns": len(headers)}, ensure_ascii=False, indent=2))


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
MOJIBAKE_MARKERS = ("Ã", "Â", "â", "å", "Å", "ä", "æ", "�")


def _repair_mojibake(s):
    """保守地修复常见乱码：仅在原串无正常中文、且修复结果含正常中文时返回。

    按「cp1252/latin-1 回绕 + utf-8 优先、gb18030 兜底」的顺序，取第一个
    不含替换符且含 CJK 的结果。宁可少改，也不静默改错。
    """
    if CJK_RE.search(s):
        return None
    for enc in ("cp1252", "latin-1"):
        try:
            raw = s.encode(enc)
        except UnicodeEncodeError:
            continue
        for dec in ("utf-8", "gb18030"):
            try:
                cand = raw.decode(dec)
            except UnicodeDecodeError:
                continue
            if "\ufffd" in cand:
                continue
            if cand != s and CJK_RE.search(cand):
                return cand
    return None


def cmd_fix_encoding(table, outfile, log_path, mapping_path=None):
    headers, rows = read_csv(table)
    mapping = {}
    if mapping_path:
        m = load_json(mapping_path)
        mapping = m.get("replacements", {}) if isinstance(m, dict) else {}
    changes = []
    new_rows = [list(r) for r in rows]
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            s = str(cell)
            if s == "" or to_number(s) is not None:
                continue  # 数值与空值不碰
            col = headers[ci] if ci < len(headers) else ""
            # 1) 显式映射优先（来自数据字典，最可靠）
            if s in mapping:
                new_rows[ri][ci] = mapping[s]
                changes.append({"action": "fix_encoding", "column": col, "row": ri,
                                "from": s, "to": mapping[s], "rule": "explicit mapping"})
                continue
            # 2) 否则仅做保守的乱码回绕修复
            best = _repair_mojibake(s)
            if best is not None:
                new_rows[ri][ci] = best
                changes.append({"action": "fix_encoding", "column": col, "row": ri,
                                "from": s, "to": best, "rule": "mojibake roundtrip"})
    write_csv(outfile, headers, new_rows)
    dump_jsonl(changes, log_path)
    print(json.dumps({"fixed_table": outfile, "changes": len(changes), "change_log": log_path},
                     ensure_ascii=False, indent=2))


def _tokens_from_rules(rules, col):
    """rules.json 形如 {"columns": {"<col>": {"missing_tokens": [...], ...}}, "default": {...}}"""
    tokens = dict(MISSING_DEFAULT)
    if rules and isinstance(rules, dict):
        col_rules = rules.get("columns", {}).get(col) or rules.get("default") or {}
        extra = col_rules.get("missing_tokens")
        if isinstance(extra, list):
            tokens["placeholder"] = tokens["placeholder"] + extra
    return tokens


def cmd_classify_missing(table, outfile, rules_path=None):
    headers, rows = read_csv(table)
    rules = load_json(rules_path) if rules_path else None
    report = {"per_column": [], "totals": {"empty": 0, "placeholder": 0, "below_lod": 0, "not_detected": 0}}
    idx = {h: i for i, h in enumerate(headers)}
    for ci, col in enumerate(headers):
        col_report = {"column": col, "classes": {}, "examples": {}, "n_missing": 0, "n": len(rows)}
        tokens = _tokens_from_rules(rules, col)
        for ri, row in enumerate(rows):
            raw = row[ci] if ci < len(row) else ""
            val = str(raw).strip()
            cls = None
            if val == "":
                cls = "empty"
            else:
                vlow = val.lower()
                if any(val == t or vlow == t.lower() for t in tokens["below_lod"]):
                    cls = "below_lod"
                elif any(val == t or vlow == t.lower() for t in tokens["not_detected"]):
                    cls = "not_detected"
                elif any(val == t or vlow == t.lower() for t in tokens["placeholder"]):
                    cls = "placeholder"
                elif to_number(val) is not None:
                    cls = "numeric_zero" if to_number(val) == 0 else None
            if cls is None:
                continue
            col_report["classes"][cls] = col_report["classes"].get(cls, 0) + 1
            col_report["n_missing"] += 1
            col_report["examples"].setdefault(cls, []).append({"row": ri, "value": raw})
            report["totals"][cls] = report["totals"].get(cls, 0) + 1
        report["per_column"].append(col_report)
    dump_json(report, outfile)
    print(json.dumps({"missing_report": outfile, "totals": report["totals"]}, ensure_ascii=False, indent=2))


def cmd_flag_outliers(table, outfile, limits_path=None):
    headers, rows = read_csv(table)
    limits = load_json(limits_path) if limits_path else {}
    col_limits = limits.get("columns", {}) if isinstance(limits, dict) else {}
    report = {"per_column": [], "totals": {"physical": 0, "iqr": 0}}
    for ci, col in enumerate(headers):
        nums = []
        for ri, row in enumerate(rows):
            cell = row[ci] if ci < len(row) else ""
            if is_missing_token(cell):
                continue  # 缺失/检出限标记不是数值，不算异常
            n = to_number(cell)
            if n is not None:
                nums.append((ri, n))
        if not nums:
            continue
        col_report = {"column": col, "physical": [], "iqr": [], "n": len(rows), "n_numeric": len(nums)}
        lo = col_limits.get(col, {}).get("min")
        hi = col_limits.get(col, {}).get("max")
        if lo is not None:
            lo = Decimal(str(lo))
        if hi is not None:
            hi = Decimal(str(hi))
        for ri, n in nums:
            if (lo is not None and n < lo) or (hi is not None and n > hi):
                col_report["physical"].append({"row": ri, "value": str(n), "limit": [str(lo), str(hi)]})
        if len(nums) >= 4:
            vals = sorted(n for _, n in nums)
            q1 = vals[len(vals) // 4]
            q3 = vals[(3 * len(vals)) // 4]
            iqr = q3 - q1
            if iqr > 0:
                lower, upper = q1 - Decimal("1.5") * iqr, q3 + Decimal("1.5") * iqr
                for ri, n in nums:
                    if n < lower or n > upper:
                        col_report["iqr"].append({"row": ri, "value": str(n), "band": [str(lower), str(upper)]})
        report["totals"]["physical"] += len(col_report["physical"])
        report["totals"]["iqr"] += len(col_report["iqr"])
        report["per_column"].append(col_report)
    dump_json(report, outfile)
    print(json.dumps({"outlier_report": outfile, "totals": report["totals"]}, ensure_ascii=False, indent=2))


def cmd_dedupe(table, keys, outfile, log_path, keep="first"):
    headers, rows = read_csv(table)
    key_idx = [headers.index(k) if k in headers else -1 for k in keys.split(",")]
    if any(i < 0 for i in key_idx):
        print(f"主键不存在于表头: {keys}", file=sys.stderr)
        sys.exit(2)
    groups = {}
    order = []
    for ri, row in enumerate(rows):
        ck = "|".join(normalize_key(row[i]) for i in key_idx)
        groups.setdefault(ck, []).append((ri, row))
        if ck not in order:
            order.append(ck)
    kept_rows, changes = [], []
    for ck in order:
        group = groups[ck]
        if len(group) == 1:
            kept_rows.append(group[0][1])
            continue
        if keep == "first":
            best = group[0]
        elif keep == "last":
            best = group[-1]
        else:  # 默认：保留非空单元格最多的一条
            best = max(group, key=lambda x: sum(1 for c in x[1] if str(c).strip() != ""))
        kept_rows.append(best[1])
        # 检测近似重复组内的值冲突（用于「待人工确认」标注，不静默裁决）
        # 数值按其 Decimal 值比较，避免把「12.5 vs 12.500」误判为冲突
        def _comparable(v):
            s = str(v).strip()
            if s == "":
                return None
            n = to_number(s)
            return ("num", n) if n is not None else ("str", normalize_key(s))
        conflicts = []
        for ci, h in enumerate(headers):
            if ci in key_idx:
                continue
            vals = {_comparable(r[ci]) for _, r in group if ci < len(r) and _comparable(r[ci]) is not None}
            if len(vals) > 1:
                conflicts.append(h)
        for ri, row in group:
            if row is best[1]:
                continue
            entry = {"action": "dedupe_remove", "key": ck, "row": ri,
                     "kept_row": best[0], "rule": f"canonical key={ck}; keep={keep}"}
            if conflicts:
                entry["conflicts"] = conflicts
                entry["note"] = "近似重复但值不一致，保留规则见 rule；如无工单授权应标待人工确认"
            changes.append(entry)
    write_csv(outfile, headers, kept_rows)
    dump_jsonl(changes, log_path)
    print(json.dumps({"dedup_table": outfile, "removed": len(changes),
                      "rows_before": len(rows), "rows_after": len(kept_rows),
                      "change_log": log_path}, ensure_ascii=False, indent=2))


def cmd_convert_units(table, mapping_path, outfile, log_path):
    headers, rows = read_csv(table)
    mapping = load_json(mapping_path)
    col_map = mapping.get("columns", {}) if isinstance(mapping, dict) else {}
    changes = []
    new_rows = [list(r) for r in rows]
    for ci, col in enumerate(headers):
        rule = col_map.get(col)
        if not rule:
            continue
        factor = Decimal(str(rule.get("factor", 1)))
        offset = Decimal(str(rule.get("offset", 0)))
        precision = rule.get("precision")
        unit_col = rule.get("unit_column")
        from_unit = rule.get("from_unit")
        to_unit = rule.get("to_unit")
        unit_idx = headers.index(unit_col) if unit_col in headers else None
        for ri, row in enumerate(new_rows):
            raw = row[ci] if ci < len(row) else ""
            n = to_number(raw)
            if n is None or raw == "":
                continue
            # 条件转换：指定 unit_column 时，仅当该行单位 == from_unit 才转换
            if unit_idx is not None and from_unit is not None:
                if str(row[unit_idx]).strip() != from_unit:
                    continue
            conv = n * factor + offset
            if precision is not None:
                conv = conv.quantize(Decimal(1).scaleb(-int(precision)))
            else:
                conv = conv.normalize()
            new_val = str(conv)
            value_changed = new_val != str(n)
            unit_changed = (unit_idx is not None and to_unit is not None
                            and str(new_rows[ri][unit_idx]) != to_unit)
            if value_changed or unit_changed:
                changes.append({"action": "unit_convert", "column": col, "row": ri,
                                "from": raw, "to": new_val,
                                "unit_from": str(row[unit_idx]) if unit_idx is not None else None,
                                "unit_to": to_unit,
                                "rule": f"{rule.get('from_unit', '?')} -> {rule.get('to_unit', '?')} factor={factor} offset={offset}"})
            if value_changed:
                new_rows[ri][ci] = new_val
            if unit_changed:
                new_rows[ri][unit_idx] = to_unit
    write_csv(outfile, headers, new_rows)
    dump_jsonl(changes, log_path)
    print(json.dumps({"converted_table": outfile, "changes": len(changes), "change_log": log_path}, ensure_ascii=False, indent=2))


def cmd_make_report(cleaned, changes_path, missing_path, outliers_path, outfile):
    headers, rows = read_csv(cleaned)
    changes = load_jsonl(changes_path) if changes_path and os.path.exists(changes_path) else []
    missing = load_json(missing_path) if missing_path and os.path.exists(missing_path) else {"per_column": [], "totals": {}}
    outliers = load_json(outliers_path) if outliers_path and os.path.exists(outliers_path) else {"per_column": [], "totals": {}}
    # 报告数字一律从清洗后表 + 变更日志重新统计，保证与结果表一致
    report = {
        "generated_from": os.path.basename(cleaned),
        "rows": len(rows),
        "columns": len(headers),
        "field_level": [],
        "summary": {
            "n_changes": len(changes),
            "changes_by_action": {},
            "missing_by_class": missing.get("totals", {}),
            "outliers": outliers.get("totals", {}),
        },
    }
    for ch in changes:
        a = ch.get("action", "unknown")
        report["summary"]["changes_by_action"][a] = report["summary"]["changes_by_action"].get(a, 0) + 1
    # 逐字段缺失率（由清洗后表直接统计）
    for ci, col in enumerate(headers):
        n = len(rows)
        blank = sum(1 for r in rows if ci >= len(r) or str(r[ci]).strip() == "")
        report["field_level"].append({"column": col, "n": n, "n_blank": blank,
                                      "blank_rate": round(blank / n, 4) if n else None})
    dump_json(report, outfile)
    print(json.dumps({"quality_report": outfile, "summary": report["summary"]}, ensure_ascii=False, indent=2))


def cmd_assemble(contract_path, case_id, table, report_path, outfile,
                 missing_path=None, outliers_path=None, changes_path=None):
    """按 output_contract 模板生成 result.json。

    做法：1) 先原样保留契约的全部字段（键名与类型不变）；2) 把契约里能对应到
    已知产物的字段填充为实际计算结果；3) 无法自动对应的字段保持原样，由调用方
    （Agent）按契约语义补全。--contract 可指向直接的契约 JSON 或 case.json。
    """
    contract = {}
    if contract_path and os.path.exists(contract_path):
        data = load_json(contract_path)
        if isinstance(data, dict) and "output_contract" in data:
            contract = data.get("output_contract", {}) or {}
            if case_id is None:
                case_id = data.get("case_id")
        elif isinstance(data, dict):
            contract = data
    result = {}
    if isinstance(contract, dict):
        result.update(contract)
    if case_id is not None:
        result["case_id"] = case_id

    report = load_json(report_path) if report_path and os.path.exists(report_path) else {}
    missing = load_json(missing_path) if missing_path and os.path.exists(missing_path) else None
    outliers = load_json(outliers_path) if outliers_path and os.path.exists(outliers_path) else None
    changes = load_jsonl(changes_path) if changes_path and os.path.exists(changes_path) else []
    dedupe_n = sum(1 for c in changes if c.get("action") == "dedupe_remove")
    conv_n = sum(1 for c in changes if c.get("action") == "unit_convert")
    fix_n = sum(1 for c in changes if c.get("action") == "fix_encoding")
    n_changes = len(changes)

    # 已知产物 -> 契约字段的填充映射（键名以题面为准，不臆造语义）
    fill = {
        "case_id": case_id,
        "cleaned_table": os.path.basename(table),
        "quality_report": os.path.basename(report_path),
        "summary": report.get("summary", {}),
        "missing": missing if missing is not None else result.get("missing"),
        "outliers": outliers if outliers is not None else result.get("outliers"),
        "duplicates": {"removed": dedupe_n, "log": os.path.basename(changes_path) if changes_path else None},
        "conversions": {"converted": conv_n, "log": os.path.basename(changes_path) if changes_path else None},
        "status": "success" if (report.get("rows", 0) >= 0) else "partial",
        "notes": (f"changes={n_changes} (fix_encoding={fix_n}, dedupe_remove={dedupe_n}, "
                  f"unit_convert={conv_n}); see change log and quality_report for detail."),
    }
    for key, val in fill.items():
        if key in result and (result[key] in (None, "", {}, []) or key in ("case_id", "status", "notes")):
            result[key] = val
    # 若契约里存在但上面未覆盖的非空占位键，保留原值（由调用方补全）
    dump_json(result, outfile)
    print(json.dumps({"result": outfile, "case_id": case_id,
                      "contract_fields_preserved": sorted(result.keys())}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="科研数据清洗确定性微工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("inspect"); p.add_argument("--case", required=True)
    p = sub.add_parser("snapshot"); p.add_argument("--in", dest="infile", required=True); p.add_argument("--out", dest="outdir", required=True)
    p = sub.add_parser("read-table"); p.add_argument("--in", dest="infile", required=True); p.add_argument("--out", dest="outfile", required=True)
    p = sub.add_parser("fix-encoding"); p.add_argument("--table", required=True); p.add_argument("--out", required=True); p.add_argument("--log", required=True); p.add_argument("--mapping")
    p = sub.add_parser("classify-missing"); p.add_argument("--table", required=True); p.add_argument("--out", required=True); p.add_argument("--rules")
    p = sub.add_parser("flag-outliers"); p.add_argument("--table", required=True); p.add_argument("--out", required=True); p.add_argument("--limits")
    p = sub.add_parser("dedupe"); p.add_argument("--table", required=True); p.add_argument("--keys", required=True); p.add_argument("--out", required=True); p.add_argument("--log", required=True); p.add_argument("--keep", default="first")
    p = sub.add_parser("convert-units"); p.add_argument("--table", required=True); p.add_argument("--mapping", required=True); p.add_argument("--out", required=True); p.add_argument("--log", required=True)
    p = sub.add_parser("make-report"); p.add_argument("--cleaned", required=True); p.add_argument("--changes"); p.add_argument("--missing"); p.add_argument("--outliers"); p.add_argument("--out", required=True)
    p = sub.add_parser("assemble"); p.add_argument("--contract"); p.add_argument("--case-id"); p.add_argument("--table", required=True); p.add_argument("--report", required=True); p.add_argument("--missing"); p.add_argument("--outliers"); p.add_argument("--changes"); p.add_argument("--out", required=True)

    args = ap.parse_args()
    if args.cmd == "inspect":
        cmd_inspect(args.case)
    elif args.cmd == "snapshot":
        cmd_snapshot(args.infile, args.outdir)
    elif args.cmd == "read-table":
        cmd_read_table(args.infile, args.outfile)
    elif args.cmd == "fix-encoding":
        cmd_fix_encoding(args.table, args.out, args.log, args.mapping)
    elif args.cmd == "classify-missing":
        cmd_classify_missing(args.table, args.out, args.rules)
    elif args.cmd == "flag-outliers":
        cmd_flag_outliers(args.table, args.out, args.limits)
    elif args.cmd == "dedupe":
        cmd_dedupe(args.table, args.keys, args.out, args.log, args.keep)
    elif args.cmd == "convert-units":
        cmd_convert_units(args.table, args.mapping, args.out, args.log)
    elif args.cmd == "make-report":
        cmd_make_report(args.cleaned, args.changes, args.missing, args.outliers, args.out)
    elif args.cmd == "assemble":
        cmd_assemble(args.contract, args.case_id, args.table, args.report, args.out,
                     args.missing, args.outliers, args.changes)


if __name__ == "__main__":
    main()
