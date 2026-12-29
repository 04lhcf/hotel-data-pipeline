# -*- coding: utf-8 -*-
"""从 OpenStreetMap 批量采集酒店基础属性（无需 Key，公开数据）。

用法：
    python collect_osm.py --areas 长春市 吉林市 沈阳市 --out 酒店属性.csv --limit 500

数据来源为 OpenStreetMap（ODbL 许可），可公开核验、可复现，适合作为论文的候选库底稿。
字段对齐《酒店字段模板.csv》：价格、评分、评论数在 OSM 中通常没有，留空并在论文中说明缺失率。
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

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

TOURISM = ["hotel", "guest_house", "motel", "hostel", "apartment"]


def build_query(area):
    parts = "\n".join('  node["tourism"="%s"](area.a);\n  way["tourism"="%s"](area.a);' % (t, t)
                      for t in TOURISM)
    return """[out:json][timeout:180];
area["name"="%s"]->.a;
(
%s
);
out center tags;""" % (area, parts)


def overpass(query, retries=3):
    data = urllib.parse.urlencode({"data": query}).encode()
    last = None
    for ep in ENDPOINTS:
        for i in range(retries):
            try:
                req = urllib.request.Request(ep, data=data,
                                             headers={"User-Agent": "thesis-collect/1.0 (academic)"})
                with urllib.request.urlopen(req, timeout=200) as r:
                    return json.loads(r.read().decode("utf-8"))
            except Exception as e:
                last = e
                print("    %s 第%d次失败：%s" % (ep.split("/")[2], i + 1, e))
                time.sleep(5 * (i + 1))
    raise RuntimeError("全部节点请求失败：%s" % last)


def clean_name(raw):
    s = (raw or "").strip()
    s = re.sub(r"\s+", "", s)
    return s


def pick_city(tags, area):
    for k in ("addr:city", "addr:town", "addr:county", "addr:province"):
        v = tags.get(k)
        if v and ("市" in v or "区" in v or "县" in v):
            return v.replace("市辖区", "").replace("市", "").replace("县", "")
    return area.replace("市", "")


def pick_district(tags, addr):
    v = tags.get("addr:district") or tags.get("addr:subdistrict")
    if v:
        return v.replace("区", "").replace("县", "")
    m = re.search(r"([\u4e00-\u9fa5]{2,4}?(?:区|县|旗))", addr or "")
    return m.group(1) if m else ""


def build_addr(tags, city, district):
    street = tags.get("addr:street") or ""
    num = tags.get("addr:housenumber") or ""
    full = tags.get("addr:full") or ""
    if street:
        return "%s市%s%s%s" % (city, district, street, num)
    if full:
        return re.sub(r"\s+", "", full)
    return ""


def build_facilities(tags):
    out = []
    if tags.get("parking") in ("yes", "underground", "surface", "multi-storey"):
        out.append("停车场")
    if tags.get("internet_access") in ("wlan", "wired", "yes", "terminal"):
        out.append("无线网络")
    if tags.get("wheelchair") == "yes":
        out.append("无障碍")
    if tags.get("air_conditioning") == "yes":
        out.append("空调")
    if tags.get("swimming_pool") == "yes" or tags.get("leisure") == "swimming_pool":
        out.append("游泳池")
    if tags.get("fitness_station") or tags.get("sport") == "fitness":
        out.append("健身房")
    if tags.get("restaurant") == "yes" or tags.get("amenity") == "restaurant":
        out.append("餐厅")
    return "|".join(out)


def parse_price(tags):
    raw = tags.get("price") or tags.get("charge") or ""
    nums = [int(x) for x in re.findall(r"\d{2,5}", raw)]
    if not nums:
        return "", ""
    return str(min(nums)), str(max(nums))


def write_csv(path, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for i, r in enumerate(rows, 1):
            r["hotel_id"] = "H%05d" % i
            w.writerow({k: r.get(k, "") for k in FIELDS})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--areas", nargs="+", required=True, help="行政区名称，如 长春市 吉林市")
    ap.add_argument("--out", default="酒店属性.csv")
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--per-area", type=int, default=0, help="每个行政区最多保留多少家，0 表示不限")
    args = ap.parse_args()

    rows, seen = [], set()
    for area in args.areas:
        print("[%s] 查询中……" % area)
        try:
            obj = overpass(build_query(area))
        except Exception as e:
            print("  本次跳过 %s：%s" % (area, e))
            continue
        els = obj.get("elements", [])
        kept = 0
        for e in els:
            tags = e.get("tags") or {}
            name = clean_name(tags.get("name:zh") or tags.get("name"))
            if not name or len(name) < 3:
                continue
            if not re.search(r"酒店|宾馆|旅馆|民宿|饭店|大厦|公寓|客栈|招待所|度假|连锁", name):
                continue
            city = pick_city(tags, area)
            district = pick_district(tags, tags.get("addr:full") or "")
            addr = build_addr(tags, city, district)
            if not addr:                       # 无街道信息时至少保留城市+区县，便于筛选
                addr = "%s市%s" % (city, district)
            district = pick_district(tags, addr)
            key = (city, re.sub(r"[（(].*?[)）]|酒店|宾馆|饭店|\s", "", name))
            if key in seen:
                continue
            if e.get("type") == "node":
                lat, lon = e.get("lat"), e.get("lon")
            else:
                c = e.get("center") or {}
                lat, lon = c.get("lat"), c.get("lon")
            pmin, pmax = parse_price(tags)
            rows.append({
                "name": name,
                "city": city,
                "district": district,
                "address": addr,
                "price_min": pmin,
                "price_max": pmax,
                "star": tags.get("stars") or "",
                "platform_score": "",
                "review_count": "",
                "lat": ("%.6f" % lat) if lat else "",
                "lng": ("%.6f" % lon) if lon else "",
                "facilities": build_facilities(tags),
                "source_url": "https://www.openstreetmap.org/%s/%s" % (e.get("type"), e.get("id")),
                "collected_at": date.today().isoformat(),
            })
            seen.add(key)
            kept += 1
            if args.per_area and kept >= args.per_area:
                break
            if len(rows) >= args.limit:
                break
        print("  原始 %d 条，保留 %d 条，累计 %d 条" % (len(els), kept, len(rows)))
        write_csv(args.out, rows)          # 每个行政区结束就落盘，避免后续失败丢数据
        if len(rows) >= args.limit:
            break
        time.sleep(2)

    write_csv(args.out, rows)
    print("已写入 %d 条 → %s" % (len(rows), args.out))


if __name__ == "__main__":
    main()
