#!/usr/bin/env python3
"""提交包合规体检（对应赛题硬红线）。

检查项：
  - 无二进制文件（pdf/docx/pptx/xlsx/png/jpg 等）
  - 无凭证/API Key 泄漏（常见密钥模式）
  - 无 symlink
  - 文件数 <= 50，单文件 <= 500KB，总大小 <= 2MB
  - 所有文件为 UTF-8 文本
  - SKILL.md 的 YAML frontmatter 含合法 name/description
  - 必备文档：SKILL.md、SUBMISSION.md、GITHUB_URL.txt

用法：python3 check_submission.py <提交目录>
退出码：0=全部通过；1=存在硬伤。
"""
import os
import re
import sys


BINARY_EXT = {
    ".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg",
    ".zip", ".tar", ".gz", ".bz2", ".7z", ".rar",
    ".so", ".dll", ".dylib", ".exe", ".bin", ".pyc", ".pkl", ".npy",
}
SECRET_PATTERNS = [
    re.compile(r"(?i)api[_-]?key\s*[:=]\s*['\"]?[a-z0-9]{16,}"),
    re.compile(r"(?i)bearer\s+[a-z0-9_\-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[a-zA-Z0-9]{20,}"),
    re.compile(r"ghp_[a-zA-Z0-9]{20,}"),
]
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
REQUIRED = {"SKILL.md", "SUBMISSION.md", "GITHUB_URL.txt"}


def is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def check_frontmatter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---"):
        return ["SKILL.md 缺少 YAML frontmatter（必须以 --- 开头）"], None
    end = text.find("\n---", 3)
    if end < 0:
        return ["SKILL.md frontmatter 未闭合"], None
    fm = text[3:end].strip()
    name = re.search(r"(?m)^name:\s*(.+)$", fm)
    desc = re.search(r"(?m)^description:\s*(.+)$", fm)
    errs = []
    if not name or not name.group(1).strip():
        errs.append("frontmatter 缺少 name")
    if not desc or not desc.group(1).strip():
        errs.append("frontmatter 缺少 description")
    return errs, fm


def main(root):
    errors, warnings = [], []
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".venv", "venv", "node_modules"}]
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            if os.path.islink(p):
                errors.append(f"symlink 不允许: {p}")
                continue
            files.append(p)

    if len(files) > MAX_FILES:
        errors.append(f"文件数 {len(files)} > {MAX_FILES}")

    total = 0
    for p in files:
        size = os.path.getsize(p)
        total += size
        if size > MAX_FILE_BYTES:
            errors.append(f"单文件超 500KB: {p} ({size} bytes)")
        ext = os.path.splitext(p)[1].lower()
        if ext in BINARY_EXT:
            errors.append(f"二进制文件不允许: {p}")
            continue
        with open(p, "rb") as f:
            data = f.read()
        if not is_text(data):
            errors.append(f"非 UTF-8 文本: {p}")
            continue
        text = data.decode("utf-8")
        for pat in SECRET_PATTERNS:
            m = pat.search(text)
            if m:
                errors.append(f"疑似凭证泄漏: {p} 匹配 {m.group(0)[:24]}...")

    if total > MAX_TOTAL_BYTES:
        errors.append(f"总大小 {total} bytes > 2MB")

    names = {os.path.basename(p) for p in files}
    for req in REQUIRED:
        if req not in names:
            errors.append(f"缺少必备文档: {req}")

    skill_md = os.path.join(root, "SKILL.md")
    if os.path.exists(skill_md):
        fe, _ = check_frontmatter(skill_md)
        errors.extend(fe or [])

    # 提示（非硬伤）
    if "GITHUB_URL.txt" in names:
        with open(os.path.join(root, "GITHUB_URL.txt"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        url = lines[0] if lines else ""
        if "github.com/" not in url:
            warnings.append("GITHUB_URL.txt 第一行仍为占位符，提交前请替换为公开仓库链接")

    print(f"文件数: {len(files)}  总大小: {total} bytes")
    if warnings:
        print("[提示]")
        for w in warnings:
            print("  -", w)
    if errors:
        print("[FAIL]")
        for e in errors:
            print("  -", e)
        return 1
    print("[PASS] 全部硬红线通过")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
