# -*- coding: utf-8 -*-
"""从本地保存的酒店评论页面抽取评论正文，输出可直接入库的 评论.csv。

用法：
    python reviews.py --html-dir 评论页面 --hotels ..\\数据集\\酒店属性.csv --out ..\\数据集\\评论.csv
    python reviews.py --html-dir 评论页面 --hotels ..\\数据集\\酒店属性.csv --loose   # 页面结构不认识时放宽

匹配逻辑：页面标题（og:title / <title> / h1）里含酒店名，就归到该酒店；匹配不上时用文件名兜底。
抽取逻辑：先找 class/id 含 review、comment、评价、点评 的容器；找不到再退到正文里长短合适的中文段落。
"""

import argparse
import csv
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

from lxml import html as lxml_html

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

FIELDS = ["hotel_id", "hotel_name", "city", "review", "review_date",
          "score", "source_file", "collected_at"]

CONTAINER_HINTS = ("review", "comment", "remark", "pingjia", "comment-item",
                   "review-item", "commentlist", "reviewlist", "评价", "点评", "评论")

NOISE = ("版权所有", "客服电话", "预订热线", "广告", "登录", "注册", "APP",
         "隐私政策", "用户协议", "免费取消", "立即预订", "查看地图", "展开",
         "更多", "回复", "点赞", "举报", "加载中", "暂无")

DATE_RE = re.compile(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})")
SCORE_RE = re.compile(r"(?:评分|打分|综合)[：:\s]*([0-9]\.?[0-9]?)\s*(?:分|/5)?")
CJK_RE = re.compile(r"[\u4e00-\u9fa5]")


def norm(s):
    return re.sub(r"[（(].*?[)）]|酒店|宾馆|饭店|\s|·|-|－", "", s or "")


def page_title(tree):
    for xp in ('//meta[@property="og:title"]/@content', "//h1//text()", "//title/text()"):
        v = tree.xpath(xp)
        if v:
            return " ".join(str(x) for x in v).strip()
    return ""


def load_hotels(path):
    hotels = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            hotels.append(r)
    return hotels


def match_hotel(title, filename, hotels):
    hay = norm(title + " " + filename)
    best, best_len = None, 0
    for h in hotels:
        key = norm(h["name"])
        if len(key) >= 3 and key in hay and len(key) > best_len:
            best, best_len = h, len(key)
    return best


def is_noise(text):
    return any(w in text for w in NOISE)


def _is_container(el):
    if not isinstance(el.tag, str):
        return False
    attr = " ".join(filter(None, [el.get("class"), el.get("id")])).lower()
    return any(h in attr for h in CONTAINER_HINTS)


def candidates(tree, loose):
    """返回候选评论文本块，一条评论一块。"""
    blocks = []
    containers = [el for el in tree.iter() if _is_container(el)]
    # 只保留最内层容器，避免把整片评论区拼成一条
    leaf = [c for c in containers
            if not any(_is_container(d) for d in c.iterdescendants())]
    for c in leaf:
        parts = []
        for d in c.iter():
            if not isinstance(d.tag, str) or len(d) != 0:
                continue
            t = " ".join((d.text_content() or "").split())
            if len(t) >= 8 and CJK_RE.search(t):
                parts.append(t)
        if not parts:
            t = " ".join((c.text_content() or "").split())
            if len(t) >= 8 and CJK_RE.search(t):
                parts.append(t)
        blocks.extend(parts)
    if not blocks and loose:
        for p in tree.xpath("//p|//div|//li"):
            t = " ".join((p.text_content() or "").split())
            if 15 <= len(t) <= 400 and CJK_RE.search(t):
                blocks.append(t)
    # 去重、去噪、去掉互相包含的短块
    seen, out = set(), []
    for t in sorted(set(blocks), key=len, reverse=True):
        key = hashlib.md5(norm(t).encode("utf-8")).hexdigest()
        if key in seen or is_noise(t):
            continue
        if any(t in o for o in out):
            continue
        seen.add(key)
        out.append(t)
    return out


def parse_page(path, hotels, loose):
    tree = lxml_html.fromstring(path.read_bytes())
    title = page_title(tree)
    hotel = match_hotel(title, path.stem, hotels)
    page_text = " ".join(tree.text_content().split())
    ps = SCORE_RE.search(page_text)
    page_score = ps.group(1) if ps else ""
    rows = []
    for t in candidates(tree, loose):
        d = DATE_RE.search(t)
        rdate = "%s-%02d-%02d" % (d.group(1), int(d.group(2)), int(d.group(3))) if d else ""
        s = SCORE_RE.search(t)
        body = DATE_RE.sub("", t)
        body = re.sub(r"\s{2,}", " ", body).strip(" ，,。;；")
        rows.append({
            "hotel_id": hotel["hotel_id"] if hotel else "",
            "hotel_name": hotel["name"] if hotel else "",
            "city": hotel["city"] if hotel else "",
            "review": body,
            "review_date": rdate,
            "score": s.group(1) if s else page_score,
            "source_file": path.name,
            "collected_at": date.today().isoformat(),
        })
    return hotel, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html-dir", required=True)
    ap.add_argument("--hotels", required=True, help="酒店属性.csv，用于匹配 hotel_id")
    ap.add_argument("--out", default="评论.csv")
    ap.add_argument("--loose", action="store_true", help="容器识别不到时放宽到正文段落")
    ap.add_argument("--min-len", type=int, default=15)
    args = ap.parse_args()

    hotels = load_hotels(args.hotels)
    files = sorted(list(Path(args.html_dir).rglob("*.html")) + list(Path(args.html_dir).rglob("*.htm")))
    if not files:
        sys.exit("目录里没有 .html/.htm 文件")

    out_rows, all_text = [], set()
    for f in files:
        try:
            hotel, rows = parse_page(f, hotels, args.loose)
        except Exception as e:
            print("  解析失败 %s：%s" % (f.name, e))
            continue
        kept = 0
        for r in rows:
            if len(r["review"]) < args.min_len:
                continue
            key = hashlib.md5(norm(r["review"]).encode("utf-8")).hexdigest()
            if key in all_text:
                continue
            all_text.add(key)
            out_rows.append(r)
            kept += 1
        print("  %s → %s，抽出 %d 条（命中酒店：%s）" % (
            f.name, hotel["name"] if hotel else "未匹配", kept,
            hotel["hotel_id"] if hotel else "无"))

    with Path(args.out).open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(out_rows)

    hit = len({r["hotel_id"] for r in out_rows if r["hotel_id"]})
    print("合计 %d 条评论，覆盖 %d 家酒店 → %s" % (len(out_rows), hit, args.out))
    if not out_rows:
        print("提示：页面结构可能不认识，加 --loose 再试一次；仍为空说明评论是异步加载的，另存网页时需等评论出现后再保存。")


if __name__ == "__main__":
    main()
