# -*- coding: utf-8 -*-
"""给 1000 条候选评论做属性级弱标注（词典+句内否定规则），产出可直接用于训练/校对的标注集。

维度：位置(pos)、服务(service)、卫生(clean)、性价比(value)、设施(facility)
取值：1 正面 / -1 负面 / 0 未提及
方法说明：按标点切分子句，命中维度词表后取就近情感词；否定词翻转极性。
"""

import csv
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DATA = Path(__file__).resolve().parent / "data"

DIM_WORDS = {
    "pos": ["位置", "地段", "交通", "地铁", "机场", "车站", "周边", "离", "附近", "出行", "逛街", "购物"],
    "service": ["服务", "前台", "态度", "接待", "办理", "入住", "退房", "客服", "行李", "打扫", "响应"],
    "clean": ["卫生", "干净", "整洁", "床单", "毛巾", "浴室", "洗手间", "厕所", "异味", "灰尘", "脏"],
    "value": ["价格", "性价比", "房价", "便宜", "贵", "划算", "收费", "押金", "花", "值"],
    "facility": ["设施", "空调", "热水", "wifi", "WIFI", "无线", "电梯", "停车", "早餐", "隔音", "床", "电视", "泳池", "健身"],
}

POS_WORDS = ["好", "很好", "不错", "方便", "干净", "满意", "舒适", "安静", "热情", "贴心", "快",
             "齐全", "丰富", "划算", "便宜", "新", "宽敞", "明亮", "周到", "细致", "推荐", "赞"]
NEG_WORDS = ["差", "很差", "不好", "脏", "吵", "贵", "旧", "破", "慢", "冷漠", "难吃", "异味",
             "潮湿", "小", "挤", "坏", "投诉", "退", "失望", "糟糕", "不行", "没有", "缺"]
NEGATORS = ["不", "没", "无", "未", "别", "毫无", "谈不上", "不算"]

SPLIT = re.compile(r"[，。！？；、,.!?;\n]+")


def score_clause(clause, dim):
    if not any(w in clause for w in DIM_WORDS[dim]):
        return 0
    p = sum(1 for w in POS_WORDS if w in clause)
    n = sum(1 for w in NEG_WORDS if w in clause)
    if p == 0 and n == 0:
        return 0
    val = 1 if p > n else -1
    # 否定词紧邻情感词则翻转
    for neg in NEGATORS:
        for w in (POS_WORDS if val == 1 else NEG_WORDS):
            if (neg + w) in clause or (w + neg) in clause:
                val = -val
                break
    return val


def label(text):
    out = {d: 0 for d in DIM_WORDS}
    for clause in SPLIT.split(text):
        clause = clause.strip()
        if len(clause) < 2:
            continue
        for d in DIM_WORDS:
            v = score_clause(clause, d)
            if v and out[d] == 0:
                out[d] = v
    return out


src = DATA / "属性级标注候选.csv"
rows = list(csv.DictReader(open(src, encoding="utf-8-sig", newline="")))
for r in rows:
    lab = label(r["review"])
    for d in DIM_WORDS:
        r[d] = lab[d]
    r["polarity"] = r.get("polarity", "")

dst = DATA / "属性级标注集_弱标注1000.csv"
with dst.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["review_id", "review", "polarity", "pos", "service", "clean", "value", "facility"])
    w.writeheader()
    w.writerows(rows)

hit = {d: sum(1 for r in rows if r[d] != 0) for d in DIM_WORDS}
print("已写入 %s，共 %d 条" % (dst.name, len(rows)))
for d, c in hit.items():
    print("  %-9s 提及 %4d 条（%.1f%%），正 %d / 负 %d" % (
        d, c, c * 100.0 / len(rows),
        sum(1 for r in rows if r[d] == 1), sum(1 for r in rows if r[d] == -1)))
multi = sum(1 for r in rows if sum(1 for d in DIM_WORDS if r[d] != 0) >= 2)
print("  同时命中 2 个及以上维度的样本：%d 条" % multi)
