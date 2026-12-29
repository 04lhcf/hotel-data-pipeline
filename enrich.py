# -*- coding: utf-8 -*-
"""给已有的酒店属性表补字段（价格、评分、星级、设施、评论数）。

做法：把酒店页面另存为 HTML 放进一个文件夹，脚本解析后按“城市+名称”匹配，
只填当前为空的字段，已有内容不覆盖，改完自动备份。

用法：
    python enrich.py --csv 酒店属性.csv --html-dir 页面
"""

import argparse
import csv
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect as C  # noqa: E402  复用同一套解析逻辑

FIELDS = C.FIELDS
FILLABLE = ["price_min", "price_max", "star", "platform_score", "review_count",
            "facilities", "district", "address"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--html-dir", required=True)
    ap.add_argument("--config", default="config.json")
    args = ap.parse_args()

    csv_path = Path(args.csv)
    rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8-sig", newline="")))
    index = {}
    for r in rows:
        index.setdefault(C.norm_key(r.get("name", ""), r.get("city", "")), r)

    cfg = {}
    if Path(args.config).exists():
        import json
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))

    files = sorted(list(Path(args.html_dir).rglob("*.html")) + list(Path(args.html_dir).rglob("*.htm")))
    print("待处理页面：%d 个" % len(files))
    hit, miss, filled = 0, 0, 0
    for f in files:
        parsed = C.parse_html_file(f, cfg)
        key = C.norm_key(parsed.get("name", ""), parsed.get("city", ""))
        target = index.get(key)
        if target is None:                      # 名称不完全一致时退一步只按名称匹配
            for k, v in index.items():
                if v.get("name", "").replace(" ", "") == parsed.get("name", "").replace(" ", ""):
                    target = v
                    break
        if target is None:
            miss += 1
            print("  未匹配：%s" % parsed.get("name"))
            continue
        hit += 1
        for k in FILLABLE:
            if not str(target.get(k, "")).strip() and str(parsed.get(k, "")).strip():
                target[k] = parsed[k]
                filled += 1
                print("  %s ← %s = %s" % (target["name"], k, parsed[k]))

    bak = csv_path.with_suffix(".bak.csv")
    shutil.copyfile(csv_path, bak)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in FIELDS} for r in rows)
    print("匹配 %d 个页面，未匹配 %d 个，补写 %d 个字段" % (hit, miss, filled))
    print("原文件已备份为：%s" % bak.name)


if __name__ == "__main__":
    main()
