#!/usr/bin/env python3
"""科研数据清洗一致性自检（scientific-data-cleaning skill）。

两类检查：
1) result 契约检查：result.json 必须带 case_id，并保留 output_contract 的全部字段。
2) 报告一致性检查：把 quality_report 的关键数字从清洗后表重新计算一遍，和报告逐项比对。

用法：
  python3 verify.py contract      --result result.json --contract contract.json
  python3 verify.py report        --cleaned clean.csv --report report.json
  python3 verify.py changelog     --table clean.csv --changes changes.jsonl
退出码：0=通过；1=硬性不一致；2=缺少必要文件。只拦截硬伤，疑似问题仅输出 soft 告警。
"""
import argparse
import csv
import json
import os
import sys


def read_csv(path):
    with open(path, "r", encoding="utf-8") as f:
        rows = [r for r in csv.reader(f)]
    if not rows:
        return [], []
    return rows[0], rows[1:]


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def check_contract(result, contract):
    errors, warnings = [], []
    if not os.path.exists(result):
        print(json.dumps({"check": "contract", "status": "hard_fail",
                          "reason": f"missing result: {result}"}, ensure_ascii=False, indent=2))
        return 2
    res = load_json(result)
    if "case_id" not in res or res["case_id"] in (None, ""):
        errors.append("result.json 缺少 case_id")
    if contract and os.path.exists(contract):
        c = load_json(contract)
        # 允许传入 case.json：自动定位其中的 output_contract
        if isinstance(c, dict) and "output_contract" in c:
            c = c.get("output_contract", {}) or {}
        if isinstance(c, dict):
            for k in c.keys():
                if k not in res:
                    errors.append(f"output_contract 字段缺失: {k}")
    if errors:
        print(json.dumps({"check": "contract", "status": "hard_fail", "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"check": "contract", "status": "pass",
                      "case_id": res.get("case_id"), "warnings": warnings}, ensure_ascii=False, indent=2))
    return 0


def _num(v):
    try:
        s = str(v).strip().replace(",", "")
        return float(s) if s not in ("",) else None
    except ValueError:
        return None


def check_report(cleaned, report):
    if not (os.path.exists(cleaned) and os.path.exists(report)):
        print(json.dumps({"check": "report", "status": "skip",
                          "reason": "missing cleaned/report"}, ensure_ascii=False, indent=2))
        return 2
    headers, rows = read_csv(cleaned)
    rep = load_json(report)
    errors, ok = [], 0
    # 1) 行数一致
    declared = rep.get("rows")
    if declared is not None and declared != len(rows):
        errors.append(f"rows: report={declared} table={len(rows)}")
    # 2) 逐字段空白计数一致
    for fi, fl in enumerate(rep.get("field_level", [])):
        col = fl.get("column")
        if col in headers:
            ci = headers.index(col)
            blank = sum(1 for r in rows if ci >= len(r) or str(r[ci]).strip() == "")
            if fl.get("n_blank") != blank:
                errors.append(f"column {col}: n_blank report={fl.get('n_blank')} table={blank}")
            ok += 1
    if errors:
        print(json.dumps({"check": "report", "status": "hard_fail", "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"check": "report", "status": "pass", "rows_checked": len(rows),
                      "columns_cross_checked": ok}, ensure_ascii=False, indent=2))
    return 0


def check_changelog(table, changes):
    if not os.path.exists(changes):
        print(json.dumps({"check": "changelog", "status": "skip",
                          "reason": "no changelog"}, ensure_ascii=False, indent=2))
        return 0
    headers, rows = read_csv(table)
    logs = [json.loads(l) for l in open(changes, encoding="utf-8") if l.strip()]
    errors = []
    required = ["action", "rule"]
    for i, l in enumerate(logs):
        missing = [k for k in required if k not in l]
        if missing:
            errors.append(f"change #{i} 缺少字段: {missing}")
        # 变更必须能定位到记录与字段
        if "row" not in l and "column" not in l:
            errors.append(f"change #{i} 无法定位: 缺少 row/column")
    if errors:
        print(json.dumps({"check": "changelog", "status": "hard_fail", "errors": errors}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"check": "changelog", "status": "pass", "n_changes": len(logs)}, ensure_ascii=False, indent=2))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("contract"); p.add_argument("--result", required=True); p.add_argument("--contract")
    p = sub.add_parser("report"); p.add_argument("--cleaned", required=True); p.add_argument("--report", required=True)
    p = sub.add_parser("changelog"); p.add_argument("--table", required=True); p.add_argument("--changes", required=True)
    args = ap.parse_args()
    if args.cmd == "contract":
        sys.exit(check_contract(args.result, args.contract))
    elif args.cmd == "report":
        sys.exit(check_report(args.cleaned, args.report))
    elif args.cmd == "changelog":
        sys.exit(check_changelog(args.table, args.changes))


if __name__ == "__main__":
    main()
