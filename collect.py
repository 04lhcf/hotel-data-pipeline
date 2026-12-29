# -*- coding: utf-8 -*-
"""酒店属性采集工具（无第三方依赖，仅需 lxml）。

两种采集方式：
    python collect.py amap  --key KEY --cities 长春 沈阳 --out 酒店属性.csv
    python collect.py local --html-dir 页面 --out 酒店属性.csv
    python collect.py check --file 酒店属性.csv

字段与《酒店字段模板.csv》一致，可直接作为第五章系统演示的候选库。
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

from lxml import html as lxml_html

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

FIELDS = [
    "hotel_id", "name", "city", "district", "address",
    "price_min", "price_max", "star", "platform_score", "review_count",
    "lat", "lng", "facilities", "source_url", "collected_at",
]

FACILITY_WORDS = [
    "免费停车", "停车场", "健身房", "游泳池", "含早餐", "空调", "洗衣",
    "会议室", "餐厅", "接机", "行李寄存", "24小时前台", "温泉",
    "儿童乐园", "可做饭", "宠物友好", "行李服务", "spa", "SPA",
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"


# ---------------------------------------------------------------- 基础工具
def norm_key(name, city=""):
    """去重用的归一化键：全角转半角、去括号内容、去空白、去常见后缀。"""
    if not name:
        return ""
    s = name
    for a, b in [("（", "("), ("）", ")"), ("　", "")]:
        s = s.replace(a, b)
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\s+", "", s)
    s = s.replace("酒店", "").replace("宾馆", "").replace("饭店", "")
    return (city.strip() + "|" + s).lower()


def today():
    return date.today().isoformat()


class Writer:
    """增量写 CSV，自带断点续传（已存在的行不重复写）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.seen = set()
        self.header_written = self.path.exists() and self.path.stat().st_size > 0
        if self.header_written:
            with self.path.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    self.seen.add(norm_key(row.get("name", ""), row.get("city", "")))
        self.fh = self.path.open("a", encoding="utf-8-sig", newline="")
        self.w = csv.DictWriter(self.fh, fieldnames=FIELDS)
        if not self.header_written:
            self.w.writeheader()
        self.added = 0
        self.skipped = 0

    def write(self, row):
        key = norm_key(row.get("name", ""), row.get("city", ""))
        if not key.strip("|") or key in self.seen:
            self.skipped += 1
            return False
        row["hotel_id"] = "H%05d" % (len(self.seen) + 1)
        row["collected_at"] = row.get("collected_at") or today()
        self.w.writerow({k: row.get(k, "") for k in FIELDS})
        self.fh.flush()
        self.seen.add(key)
        self.added += 1
        return True

    def close(self):
        self.fh.close()


def fetch_json(url, timeout=20, retries=3, interval=1.1):
    last = None
    for i in range(retries):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:          # 网络抖动、限流都走退避重试
            last = e
            time.sleep(interval * (i + 2))
    raise RuntimeError("请求失败：%s" % last)


# ---------------------------------------------------------------- 高德 POI 模式
def amap_rows(key, city, keyword, max_pages, interval):
    base = "https://restapi.amap.com/v3/place/text"
    for page in range(1, max_pages + 1):
        qs = urllib.parse.urlencode({
            "key": key, "keywords": keyword, "types": "100000",
            "city": city, "citylimit": "true", "offset": 25,
            "page": page, "extensions": "all",
        })
        data = fetch_json(base + "?" + qs)
        if data.get("status") != "1":
            print("  接口返回异常：%s" % data.get("info"))
            return
        pois = data.get("pois") or []
        if not pois:
            print("  第 %d 页无结果，结束" % page)
            return
        for p in pois:
            loc = (p.get("location") or "").split(",")
            biz = p.get("biz_ext") or {}
            addr = p.get("address")
            if isinstance(addr, list):
                addr = "".join(addr)
            yield {
                "name": p.get("name") or "",
                "city": p.get("cityname") or city,
                "district": p.get("adname") or "",
                "address": addr or "",
                "lng": loc[0] if len(loc) == 2 else "",
                "lat": loc[1] if len(loc) == 2 else "",
                "platform_score": biz.get("rating") if isinstance(biz.get("rating"), str) else "",
                "review_count": "",
                "price_min": "", "price_max": "", "star": "",
                "facilities": "",
                "source_url": "amap://poi?id=%s" % (p.get("id") or ""),
            }
        time.sleep(interval)


def run_amap(args):
    w = Writer(args.out)
    cities = args.cities
    keywords = args.keywords
    for city in cities:
        for kw in keywords:
            print("[%s] 关键词：%s" % (city, kw))
            for row in amap_rows(args.key, city, kw, args.max_pages, args.interval):
                if w.write(row):
                    print("  + %s | %s" % (row["name"], row["address"]))
    w.close()
    print("完成：新增 %d 条，跳过重复 %d 条 → %s" % (w.added, w.skipped, args.out))


# ---------------------------------------------------------------- 本地 HTML 模式
def find_jsonld(tree):
    out = []
    for s in tree.xpath('//script[@type="application/ld+json"]'):
        try:
            data = json.loads(s.text or "")
        except Exception:
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if "@graph" in node:
                    stack.extend(node["@graph"] if isinstance(node["@graph"], list) else [node["@graph"]])
                out.append(node)
                for v in node.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
    return out


def pick(obj, *keys):
    for k in keys:
        if isinstance(obj, dict) and obj.get(k):
            return obj[k]
    return ""


def deep(obj, *path):
    """按路径取值，任意一层缺失都返回空串。"""
    cur = obj
    for k in path:
        if not isinstance(cur, dict) or not cur.get(k):
            return ""
        cur = cur[k]
    return cur


def finish_row(row, text, cfg):
    """统一收尾：从地址与正文补齐城市、区县，清洗地址串。"""
    addr = re.sub(r"\s+", "", row.get("address") or "").replace("中国", "")
    if not addr:                                   # 正文里“地址：……”或“位于……”
        m = re.search(r"地址[：:]?\s*([^\s。;；]{6,50})", text) or \
            re.search(r"位于([^。；]{6,40})", text)
        if m:
            addr = m.group(1)
    addr = re.split(r"[，,。;；]", addr)[0].strip()   # 只留地址主干

    if not row.get("city"):
        hits = re.findall(r"([\u4e00-\u9fa5]{2,3})市", addr or text[:300])
        if hits:
            row["city"] = hits[-1]
    city = (row.get("city") or "").replace("市", "")
    row["city"] = city
    if city and city not in addr:
        addr = city + "市" + addr

    if not row.get("district"):
        m = re.search(r"市([\u4e00-\u9fa5]{2,3}?(?:区|县|旗))", addr) or \
            re.search(r"^([\u4e00-\u9fa5]{2,3}?(?:区|县|旗))", addr) or \
            re.search(r"市([\u4e00-\u9fa5]{2,3}?(?:区|县|旗))", text[:500])
        if m:
            row["district"] = m.group(1)
    row["address"] = addr
    if cfg.get("default_city") and not row["city"]:
        row["city"] = cfg["default_city"]
    return row


def parse_html_file(path, cfg):
    raw = path.read_bytes()
    tree = lxml_html.fromstring(raw)
    text = " ".join(tree.text_content().split())

    row = {"name": "", "city": "", "district": "", "address": "",
           "price_min": "", "price_max": "", "star": "",
           "platform_score": "", "review_count": "", "lat": "", "lng": "",
           "facilities": "", "source_url": ""}

    # 1) JSON-LD 结构化数据优先
    for node in find_jsonld(tree):
        t = str(pick(node, "@type")).lower()
        if not any(k in t for k in ("hotel", "lodging", "accommodation")):
            continue
        row["name"] = pick(node, "name")
        addr = pick(node, "address")
        if isinstance(addr, dict):
            region = str(pick(addr, "addressRegion") or "")
            locality = str(pick(addr, "addressLocality") or "")
            street = str(pick(addr, "streetAddress") or "")
            if locality and not locality.endswith("市"):
                locality += "市"
            row["address"] = "".join(filter(None, [region, locality, street]))
            row["city"] = locality
        elif isinstance(addr, str):
            row["address"] = addr
        geo = pick(node, "geo")
        if isinstance(geo, dict):
            row["lat"] = str(pick(geo, "latitude"))
            row["lng"] = str(pick(geo, "longitude"))
        rating = deep(node, "aggregateRating", "ratingValue")
        row["platform_score"] = str(rating) if rating else ""
        cnt = deep(node, "aggregateRating", "reviewCount")
        row["review_count"] = str(cnt) if cnt else ""
        star = pick(node, "starRating")
        row["star"] = str(deep(star, "ratingValue") or star) if star else ""
        pr = pick(node, "priceRange")
        if pr:
            nums = re.findall(r"\d{2,5}", str(pr))
            if nums:
                row["price_min"], row["price_max"] = nums[0], nums[-1]
            if isinstance(pr, str) and pr.startswith("CNY"):
                pass
        if row["name"]:
            break

    # 2) 名称兜底
    if not row["name"]:
        og = tree.xpath('//meta[@property="og:title"]/@content')
        row["name"] = (og[0] if og else (tree.xpath("//title/text()") or [""])[0]).strip()
        row["name"] = re.split(r"[-_|｜]", row["name"])[0].strip()
    # 3) 页面 URL
    can = tree.xpath('//meta[@property="og:url"]/@content') or tree.xpath('//link[@rel="canonical"]/@href')
    row["source_url"] = can[0] if can else path.name
    # 4) 价格、评分、星级、设施走正则
    prices = [int(x) for x in re.findall(r"[¥￥]\s*(\d{2,5})", text)]
    if prices:
        row["price_min"], row["price_max"] = str(min(prices)), str(max(prices))
    if not row["platform_score"]:
        m = re.search(r"评分[：:\s]*([0-9]\.[0-9])", text) or re.search(r"([0-9]\.[0-9])\s*分", text)
        row["platform_score"] = m.group(1) if m else ""
    if not row["star"]:
        m = re.search(r"([一二三四五1-5])\s*星级", text)
        row["star"] = m.group(1) if m else ""
    hits = [w for w in FACILITY_WORDS if w in text]
    row["facilities"] = "|".join(dict.fromkeys(hits))
    return finish_row(row, text, cfg)


def run_local(args):
    folder = Path(args.html_dir)
    if not folder.is_dir():
        sys.exit("目录不存在：%s" % folder)
    cfg = {}
    if args.config and Path(args.config).exists():
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    files = sorted(list(folder.rglob("*.html")) + list(folder.rglob("*.htm")))
    if not files:
        sys.exit("目录里没有 .html/.htm 文件")
    w = Writer(args.out)
    for f in files:
        try:
            row = parse_html_file(f, cfg)
        except Exception as e:
            print("  解析失败 %s：%s" % (f.name, e))
            continue
        if w.write(row):
            print("  + %s | %s | ¥%s-%s" % (row["name"], row["address"][:20],
                                            row["price_min"], row["price_max"]))
    w.close()
    print("完成：新增 %d 条，跳过重复 %d 条 → %s" % (w.added, w.skipped, args.out))


# ---------------------------------------------------------------- 质量检查
def run_check(args):
    path = Path(args.file)
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("文件为空")
    print("总条数：%d" % len(rows))
    print("字段完整率：")
    for k in FIELDS:
        filled = sum(1 for r in rows if str(r.get(k, "")).strip())
        print("  %-14s %6.1f%%" % (k, filled * 100.0 / len(rows)))
    keys = [norm_key(r.get("name", ""), r.get("city", "")) for r in rows]
    dup = len(keys) - len(set(keys))
    print("重复条数：%d" % dup)
    bad_price = sum(1 for r in rows if r.get("price_min") and r.get("price_max")
                    and int(r["price_min"] or 0) > int(r["price_max"] or 0))
    print("价格区间异常（下限>上限）：%d" % bad_price)
    bad_geo = 0
    for r in rows:
        try:
            lat, lng = float(r["lat"]), float(r["lng"])
            if not (3 < lat < 54 and 73 < lng < 136):
                bad_geo += 1
        except Exception:
            if str(r.get("lat", "")).strip():
                bad_geo += 1
    print("坐标越界或非法：%d" % bad_geo)
    cities = {}
    for r in rows:
        cities[r.get("city", "")] = cities.get(r.get("city", ""), 0) + 1
    print("城市分布：" + "，".join("%s %d" % (k or "空", v) for k, v in
                              sorted(cities.items(), key=lambda x: -x[1])[:10]))


# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(description="酒店属性采集工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("amap", help="用高德开放平台 POI 接口按城市批量拉取")
    a.add_argument("--key", required=True)
    a.add_argument("--cities", nargs="+", required=True)
    a.add_argument("--keywords", nargs="+", default=["酒店", "宾馆", "民宿"])
    a.add_argument("--max-pages", type=int, default=10)
    a.add_argument("--interval", type=float, default=1.1)
    a.add_argument("--out", default="酒店属性.csv")
    a.set_defaults(func=run_amap)

    l = sub.add_parser("local", help="解析本地保存的酒店页面（离线）")
    l.add_argument("--html-dir", required=True)
    l.add_argument("--out", default="酒店属性.csv")
    l.add_argument("--config", default="config.json")
    l.set_defaults(func=run_local)

    c = sub.add_parser("check", help="检查已采集表格的完整率与异常")
    c.add_argument("--file", required=True)
    c.set_defaults(func=run_check)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
