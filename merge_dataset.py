# -*- coding: utf-8 -*-
"""合并三份酒店表为一份主数据集：同城同名视为同一家，字段按优先级互补填充。

优先级：酒店属性.csv（含携程回填的评分/评论数/价格/星级/设施）
      > 酒店属性_高德.csv（23 城，评分/地址/区县）
      > 酒店属性_扩展_20261218.csv（本次扩展，评分 100%）
"""

import csv
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DATA = Path(__file__).resolve().parent / "data"
FIELDS = ["hotel_id", "name", "city", "district", "address", "price_min", "price_max",
          "star", "platform_score", "review_count", "lat", "lng", "facilities",
          "source_url", "collected_at"]
FILL = ["district", "address", "price_min", "price_max", "star", "platform_score",
        "review_count", "lat", "lng", "facilities"]
SOURCES = ["酒店属性.csv", "酒店属性_高德.csv", "酒店属性_扩展_20261218.csv"]


def clean_city(city):
    c = (city or "").strip()
    c = re.sub(r"(市|地区)$", "", c)
    c = c.replace("土家族苗族自治州", "").replace("朝鲜族自治州", "").replace("自治州", "")
    return c


def norm_key(name, city):
    s = (name or "").replace("（", "(").replace("）", ")")
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"^(iyou|如家|汉庭|7天|锦江之星|维也纳|全季|桔子|格林豪泰)", "", s)
    s = s.replace("酒店", "").replace("宾馆", "").replace("饭店", "").replace("公寓", "")
    return (clean_city(city) + "|" + s).lower()


def load(p):
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


merged, order = {}, []
for fn in SOURCES:
    p = DATA / fn
    if not p.exists():
        print("跳过（不存在）：%s" % fn)
        continue
    rows = load(p)
    new = 0
    for r in rows:
        k = norm_key(r.get("name"), r.get("city"))
        if not k.strip("|") or k.endswith("|"):
            continue
        if k not in merged:
            merged[k] = {f: str(r.get(f, "") or "").strip() for f in FIELDS}
            merged[k]["city"] = clean_city(merged[k]["city"])
            order.append(k)
            new += 1
        else:
            base = merged[k]
            for f in FILL:
                if not base.get(f) and str(r.get(f, "") or "").strip():
                    base[f] = str(r.get(f, "") or "").strip()
    print("%-28s 读入 %5d 条，新增 %5d 条" % (fn, len(rows), new))

rows = [merged[k] for k in order]
for i, r in enumerate(rows, 1):
    r["hotel_id"] = "H%05d" % i

out = DATA / "酒店属性_合并_20261218.csv"
with out.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=FIELDS)
    w.writeheader()
    w.writerows(rows)

print("\n合并后总计：%d 家" % len(rows))
cities = {}
for r in rows:
    cities[r["city"] or "空"] = cities.get(r["city"] or "空", 0) + 1
print("覆盖城市：%d 个" % len(cities))
top = sorted(cities.items(), key=lambda x: -x[1])
print("城市分布：" + "，".join("%s %d" % (k, v) for k, v in top))
print("\n字段完整率：")
for f in FIELDS:
    c = sum(1 for r in rows if r[f])
    print("  %-14s %6.1f%%" % (f, c * 100.0 / len(rows)))
print("\n文件：%s" % out)
