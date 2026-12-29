# -*- coding: utf-8 -*-
"""按城市批量扩展酒店 POI（高德 Web 服务，公开 POI 接口，无需登录）。

与 collect.py amap 模式的区别：
1. 从 biz_ext 里多取星级与最低价；2. 地址拼成“市+区+街道”的完整写法；
3. 断点续传按“城市+名称”归一化去重；4. 每城结束即落盘。

用法：
    python extend_amap.py --key KEY --cities 上海市 广州市 --out 酒店属性_扩展.csv
"""

import argparse
import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

FIELDS = [
    "hotel_id", "name", "city", "district", "address",
    "price_min", "price_max", "star", "platform_score", "review_count",
    "lat", "lng", "facilities", "source_url", "collected_at",
]

STAR_MAP = {"五星级": "5", "四星级": "4", "三星级": "3", "二星级": "2", "一星级": "1"}


def norm_key(name, city):
    s = (name or "").replace("（", "(").replace("）", ")")
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("酒店", "").replace("宾馆", "").replace("饭店", "")
    return ((city or "").strip() + "|" + s).lower()


def fetch(url, timeout=20, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "thesis-collect/1.0 (academic)"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:
            last = e
            time.sleep(2.0 * (i + 1))
    raise RuntimeError(str(last))


def pick_price(biz):
    for k in ("lowest_price", "cost"):
        v = biz.get(k)
        if isinstance(v, list):
            v = v[0] if v else ""
        v = str(v or "").strip()
        nums = re.findall(r"\d{2,5}", v)
        if nums:
            return nums[0]
    return ""


def pick_star(biz, ptype):
    v = biz.get("star")
    if isinstance(v, list):
        v = v[0] if v else ""
    v = str(v or "").strip()
    if v:
        m = re.search(r"[1-5]", v)
        if m:
            return m.group(0)
    for k, s in STAR_MAP.items():
        if k in (ptype or ""):
            return s
    if "经济型" in (ptype or ""):
        return "经济型"
    return ""


def rows_of(key, city, keyword, max_pages, interval):
    base = "https://restapi.amap.com/v3/place/text"
    for page in range(1, max_pages + 1):
        qs = urllib.parse.urlencode({
            "key": key, "keywords": keyword, "types": "100000", "city": city,
            "citylimit": "true", "offset": 25, "page": page, "extensions": "all",
        })
        data = fetch(base + "?" + qs)
        if data.get("status") != "1":
            print("  接口异常：%s %s" % (data.get("info"), data.get("infocode")))
            return
        pois = data.get("pois") or []
        if not pois:
            return
        for p in pois:
            loc = (p.get("location") or "").split(",")
            biz = p.get("biz_ext") or {}
            district = p.get("adname") or ""
            if isinstance(district, list):
                district = "".join(district)
            street = p.get("address")
            if isinstance(street, list):
                street = "".join(street)
            cityname = p.get("cityname") or city
            if isinstance(cityname, list):
                cityname = "".join(cityname)
            addr = re.sub(r"\s+", "", (cityname or "") + (district or "") + (street or ""))
            ptype = p.get("type") or ""
            rating = biz.get("rating")
            if isinstance(rating, list):
                rating = rating[0] if rating else ""
            price = pick_price(biz)
            yield {
                "name": (p.get("name") or "").strip(),
                "city": (cityname or "").replace("市", ""),
                "district": district,
                "address": addr,
                "price_min": price,
                "price_max": "",
                "star": pick_star(biz, ptype),
                "platform_score": str(rating or ""),
                "review_count": "",
                "lat": loc[1] if len(loc) == 2 else "",
                "lng": loc[0] if len(loc) == 2 else "",
                "facilities": "",
                "source_url": "amap://poi?id=%s" % (p.get("id") or ""),
                "collected_at": date.today().isoformat(),
            }
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)
    ap.add_argument("--cities", nargs="+", required=True)
    ap.add_argument("--keywords", nargs="+", default=["酒店", "民宿"])
    ap.add_argument("--max-pages", type=int, default=20)
    ap.add_argument("--interval", type=float, default=1.1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    path = Path(args.out)
    seen = set()
    if path.exists():
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                seen.add(norm_key(r.get("name"), r.get("city")))
    new_file = not path.exists() or path.stat().st_size == 0
    fh = path.open("a", encoding="utf-8-sig", newline="")
    w = csv.DictWriter(fh, fieldnames=FIELDS)
    if new_file:
        w.writeheader()
    added = 0
    for city in args.cities:
        before = added
        for kw in args.keywords:
            try:
                for row in rows_of(args.key, city, kw, args.max_pages, args.interval):
                    key = norm_key(row["name"], row["city"])
                    if not key.strip("|") or key in seen:
                        continue
                    seen.add(key)
                    row["hotel_id"] = "X%05d" % (len(seen))
                    w.writerow(row)
                    added += 1
            except Exception as e:
                print("  %s/%s 中断：%s" % (city, kw, e))
        fh.flush()
        print("[%s] 新增 %d 条，累计 %d 条" % (city, added - before, added))
    fh.close()
    print("完成：新增 %d 条 → %s" % (added, args.out))


if __name__ == "__main__":
    main()
