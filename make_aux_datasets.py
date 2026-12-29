# -*- coding: utf-8 -*-
"""生成两类辅助数据集：
1) 评测查询集.csv     —— 300 条自然语言住宿需求 + 槽位标注，供第 4 章对照实验使用；
2) 属性级标注候选.csv —— 从 ChnSentiCorp 抽 1000 条酒店评论，留出五个维度空列待标注。
"""

import csv
import random
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DATA = Path(__file__).resolve().parent / "data"

CITIES = {
    "长春": ["人民广场", "红旗街", "桂林路", "净月潭", "龙嘉机场"],
    "哈尔滨": ["中央大街", "索菲亚教堂", "哈尔滨站", "太阳岛", "群力"],
    "沈阳": ["中街", "太原街", "沈阳北站", "浑南", "桃仙机场"],
    "大连": ["星海广场", "中山广场", "大连站", "金石滩", "周水子机场"],
    "北京": ["国贸", "西单", "前门", "中关村", "首都机场"],
    "上海": ["外滩", "人民广场", "陆家嘴", "虹桥站", "浦东机场"],
    "广州": ["天河城", "北京路", "广州南站", "珠江新城", "白云机场"],
    "深圳": ["福田口岸", "华强北", "深圳北站", "南山科技园", "宝安机场"],
    "杭州": ["西湖", "武林广场", "杭州东站", "滨江", "萧山机场"],
    "成都": ["春熙路", "宽窄巷子", "成都东站", "天府广场", "双流机场"],
    "重庆": ["解放碑", "洪崖洞", "重庆北站", "观音桥", "江北机场"],
    "西安": ["钟楼", "大雁塔", "西安北站", "曲江", "咸阳机场"],
    "武汉": ["江汉路", "黄鹤楼", "武汉站", "光谷", "天河机场"],
}

BUDGETS = [(0, 200, "两百以内"), (200, 400, "两三百"), (300, 500, "四五百"),
           (500, 800, "六百左右"), (800, 1500, "一千上下"), (1500, 3000, "不设上限")]
COMPANIONS = ["一个人出差", "带父母", "带孩子", "和对象", "跟同事一起", "和朋友"]
FACILITIES = ["要有停车场", "最好含早餐", "得有健身房", "想要洗衣机", "带浴缸", "有亲子设施", "能开会"]
DISTRICTS_HINT = ["离地铁近", "安静一点", "靠商圈", "离景区近", "方便打车"]

random.seed(20261218)
rows, seen = [], set()
n = 0
while len(rows) < 300:
    city = random.choice(list(CITIES))
    spot = random.choice(CITIES[city])
    lo, hi, say = random.choice(BUDGETS)
    comp = random.choice(COMPANIONS)
    fac = random.choice(FACILITIES)
    hint = random.choice(DISTRICTS_HINT)
    nights = random.choice([1, 1, 2, 2, 3])
    q = "%s%s附近住%d晚，%s，%s，%s，%s。" % (comp, spot, nights, say, fac, hint,
                                       random.choice(["有没有合适的", "帮忙挑两家", "别太吵", "最好能退改"]))
    if q in seen:
        continue
    seen.add(q)
    n += 1
    rows.append({
        "query_id": "Q%04d" % n,
        "query": q,
        "city": city,
        "near": spot,
        "budget_min": lo,
        "budget_max": hi,
        "companion": comp,
        "facility": fac.replace("要有", "").replace("最好含", "").replace("得有", "")
                          .replace("想要", "").replace("带", "").replace("有", "").replace("能", ""),
        "nights": nights,
        "note": "",
    })

with (DATA / "评测查询集.csv").open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print("评测查询集：%d 条" % len(rows))

# ---- 属性级标注候选
src = DATA / "ChnSentiCorp_htl_all.csv"
with src.open("r", encoding="utf-8-sig", newline="") as f:
    sample = list(csv.DictReader(f))
print("ChnSentiCorp 原表：%d 条，列 %s" % (len(sample), list(sample[0].keys())))

random.shuffle(sample)
picked, used = [], set()
for r in sample:
    text = (r.get(list(r.keys())[1]) or "").strip()
    if not text or len(text) < 25 or text in used:
        continue
    used.add(text)
    picked.append((list(r.keys())[0], r))
    if len(picked) >= 1000:
        break

out = DATA / "属性级标注候选.csv"
k_label = picked[0][0]
k_text = list(sample[0].keys())[1]
with out.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["review_id", "review", "polarity", "pos", "service", "clean", "value", "facility"])
    for i, (_, r) in enumerate(picked, 1):
        w.writerow(["R%04d" % i, (r.get(k_text) or "").strip().replace("\n", " "), r.get(k_label, ""), "", "", "", "", ""])
print("属性级标注候选：%d 条" % len(picked))
