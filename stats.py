"""今日头条作品数据统计。

用法：
    python stats.py collect     # 抓一次全部作品的展现/阅读，写入历史记录
    python stats.py analyze     # 分析历史数据，给出标题/场景的优化建议
    python stats.py report      # 打印最近一次快照的可读报告

设计要点：
- 数据来自创作者后台文章列表，按正则解析“展现 X 阅读 Y 点赞 Z 评论 W”。
- 每次抓取形成一次快照，累积成时间序列，便于观察数据延迟和趋势。
- 分析只给出**可验证的结论**：展现量样本充足时才下判断，
  阅读量全为 0 时明确提示“问题不在内容，无法基于点击率调优”。
"""

from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HISTORY_PATH = ROOT / "storage" / "stats_history.json"
ADVICE_PATH = ROOT / "storage" / "content_advice.json"

LIST_URL = "https://mp.toutiao.com/profile_v4/graphic/articles"

ROW_PATTERN = re.compile(
    r"([^\n]+)\n(\d\d-\d\d \d\d:\d\d)\n"
    r"(?:已发布|审核中|仅我可见|审核未通过)\n"
    r"(?:已推送\n)?(?:首发\n)?"
    r"展现 (\d+)阅读 (\d+)点赞 (\d+)评论 (\d+)"
)


def parse_rows(body_text):
    """从列表页文本里解析出作品数据。"""
    rows = []
    for m in ROW_PATTERN.finditer(body_text):
        rows.append(
            {
                "title": m.group(1).strip(),
                "date": m.group(2),
                "impressions": int(m.group(3)),
                "reads": int(m.group(4)),
                "likes": int(m.group(5)),
                "comments": int(m.group(6)),
            }
        )
    return rows


def collect(max_pages=10, settle_seconds=2.5):
    """登录后抓取列表页，翻页直到没有新增。返回本次快照。"""
    import toutiao_browser as tb
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()
    mode = browser = context = None
    collected = {}
    try:
        mode, browser, context, page = tb.open_session(playwright)
        logged_in, reason = tb.ensure_logged_in(page, context)
        if not logged_in:
            print(f"stats_login_required={reason}")
            return None
        page.goto(LIST_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(6000)

        page_numbers = set()
        for row in parse_rows(page.locator("body").inner_text()):
            collected[row["title"]] = row
        page_numbers.add(1)

        # 分页控件只显示 1..9 左右的页码，按页码顺序逐页点击。
        # 每页数据抓完再翻下一页，避免一次性全量渲染造成漏抓。
        for number in range(2, max_pages + 1):
            items = page.locator(".byte-pagination .byte-pagination-item")
            target = None
            for index in range(items.count()):
                if (items.nth(index).inner_text() or "").strip() == str(number):
                    target = items.nth(index)
                    break
            if target is None:
                break
            try:
                target.click()
                page.wait_for_timeout(int(settle_seconds * 1000))
            except Exception:
                break
            page_numbers.add(number)
            for row in parse_rows(page.locator("body").inner_text()):
                collected[row["title"]] = row
    finally:
        tb.close_session(mode, browser, context)
        playwright.stop()

    return list(collected.values())


def save_snapshot(rows):
    """把一次抓取结果追加进历史，返回快照。"""
    data = load_history()
    snapshot = {
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "articles": rows,
    }
    data["snapshots"].append(snapshot)
    # 只保留最近 200 次快照，避免文件无限增长
    data["snapshots"] = data["snapshots"][-200:]
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return snapshot


def load_history():
    if HISTORY_PATH.exists():
        try:
            return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"snapshots": []}


def latest_rows():
    history = load_history()
    if not history["snapshots"]:
        return []
    return history["snapshots"][-1]["articles"]


TITLE_FEATURES = {
    "含具体工具名": ["DeepSeek", "Kimi", "豆包", "通义", "ChatGPT", "Claude", "Excel", "WPS", "Perplexity", "Otter"],
    "含数字": ["三", "四", "两", "1", "2", "3", "4", "5", "10"],
    "疑问句": ["？", "?"],
    "否定/警示": ["别", "不", "没", "怕", "坑", "错", "问题"],
    "口语短标题": None,
}


def classify_title(title):
    labels = []
    for label, keys in TITLE_FEATURES.items():
        if keys is None:
            continue
        if any(k in title for k in keys):
            labels.append(label)
    if len(title) <= 12:
        labels.append("口语短标题")
    return labels


# 标题风格分两代，用于长期 A/B 对照：
# 旧风格 = 劝诫/泛经验式（别再把AI当搜索引擎用了）
# 新风格 = 具体工具 + 具体结果（用通义千问写 Excel 公式，3 分钟搞定多条件统计）
TOOL_NAMES = [
    "DeepSeek", "Kimi", "豆包", "通义千问", "通义听悟", "WPS AI", "飞书妙记",
    "ChatGPT", "Claude", "Otter", "Perplexity", "Gamma", "Canva", "Excel",
]


def title_style(title):
    """"具体工具+结果" 优先判定；否则归为旧风格。"""
    has_tool = any(name in title for name in TOOL_NAMES)
    has_result = any(
        k in title for k in ("分钟", "搞定", "一次算完", "出初稿", "怎么用", "多少", "快")
    )
    if has_tool and has_result:
        return "新风格:具体工具+结果"
    if has_tool:
        return "含工具名"
    return "旧风格:泛经验"


def analyze():
    """基于历史快照给出可验证的优化建议。"""
    rows = latest_rows()
    if not rows:
        return {"status": "no_data", "message": "还没有采集数据，先运行 python stats.py collect"}

    total = len(rows)
    with_impressions = [r for r in rows if r["impressions"] > 0]
    with_reads = [r for r in rows if r["reads"] > 0]

    result = {
        "status": "ok",
        "articles": total,
        "with_impressions": len(with_impressions),
        "with_reads": len(with_reads),
    }

    # 关键判断：完全没有点击时，任何标题/正文调优都无法被验证
    if len(with_impressions) >= 5 and len(with_reads) == 0:
        result["status"] = "no_clicks"
        result["message"] = (
            f"有 {len(with_impressions)} 篇文章获得展现但阅读量全部为 0。"
            "这说明问题不在正文质量——读者根本没点进来。"
            "此刻对内容做 A/B 调优无法验证效果，应优先排查账号权重、"
            "领域垂直度、标题与封面在列表页的竞争力。"
        )
        return result

    # 有足够展现样本时，按标题特征分组比较展现量
    groups = {}
    for row in with_impressions:
        for label in classify_title(row["title"]):
            groups.setdefault(label, []).append(row["impressions"])
    ranked = []
    for label, values in groups.items():
        if len(values) < 3:
            continue
        ranked.append(
            {
                "label": label,
                "count": len(values),
                "avg_impressions": round(sum(values) / len(values), 1),
            }
        )
    ranked.sort(key=lambda x: x["avg_impressions"], reverse=True)

    result["title_features"] = ranked

    # 点击率维度：样本够 3 篇的特征才纳入，避免把偶然当规律
    click_groups = {}
    for row in with_impressions:
        if row["impressions"] < 300:
            continue
        ctr = row["reads"] / row["impressions"]
        for label in classify_title(row["title"]):
            click_groups.setdefault(label, []).append(ctr)
    click_ranked = []
    for label, values in click_groups.items():
        if len(values) < 3:
            continue
        click_ranked.append(
            {
                "label": label,
                "count": len(values),
                "avg_ctr": round(sum(values) / len(values), 4),
            }
        )
    click_ranked.sort(key=lambda x: x["avg_ctr"], reverse=True)
    result["title_click_features"] = click_ranked

    # 新旧标题风格对照：每篇单独归一类，避免一篇算进两组造成重复计数
    style_stats = {}
    for row in with_impressions:
        style = title_style(row["title"])
        bucket = style_stats.setdefault(style, {"count": 0, "impressions": 0, "reads": 0})
        bucket["count"] += 1
        bucket["impressions"] += row["impressions"]
        bucket["reads"] += row["reads"]
    for style, bucket in style_stats.items():
        bucket["avg_impressions"] = round(bucket["impressions"] / bucket["count"], 1) if bucket["count"] else 0
        bucket["ctr"] = round(bucket["reads"] / bucket["impressions"], 4) if bucket["impressions"] else 0.0
    result["title_style_compare"] = style_stats

    if len(with_reads) >= 5:
        by_read = sorted(with_reads, key=lambda r: r["reads"], reverse=True)[:5]
        result["top_by_reads"] = [
            {"title": r["title"], "reads": r["reads"], "impressions": r["impressions"]}
            for r in by_read
        ]
    else:
        result["message"] = f"仅有 {len(with_reads)} 篇有阅读数据，样本不足以做点击率调优"
    return result


def build_weights(result):
    """"把分析结果换算成标题特征的权重，供生成器加权选稿。

    规则（保守）：
    - 只对样本数 >= 3 的特征给权重；
    - 权重上限 1.35，避免某个特征靠几篇偶然样本独大；
    - 完全没有任何可用特征时返回空权重，生成器按默认顺序轮转。
    """
    weights = {}
    features = result.get("title_click_features") or []
    if features:
        best = max(f["avg_ctr"] for f in features)
        avg = sum(f["avg_ctr"] for f in features) / len(features)
        scale = (best / avg) if avg > 0 else 1.0
        for f in features:
            raw = 1.0 + (f["avg_ctr"] - avg) / avg * 0.5 if avg > 0 else 1.0
            weights[f["label"]] = round(min(max(raw, 0.85), 1.35), 3)
    else:
        for f in result.get("title_features") or []:
            weights[f["label"]] = 1.1

    result["title_weights"] = weights
    result["weight_basis"] = {
        "samples": result.get("articles", 0),
        "note": "数据量偏小时权重仅供参考，生成器仅用于排序微调",
    }
    return result


def write_advice(result):
    build_weights(result)
    ADVICE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ADVICE_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def report():
    rows = latest_rows()
    if not rows:
        print("no_data 先运行 python stats.py collect")
        return
    print(f"articles={len(rows)}")
    for r in sorted(rows, key=lambda x: x["impressions"], reverse=True)[:20]:
        rate = (r["reads"] / r["impressions"] * 100) if r["impressions"] else 0.0
        print(f"{r['date']}  展现{r['impressions']:>6}  阅读{r['reads']:>5}  {rate:>5.1f}%  {r['title']}")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "collect"
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if command == "collect":
        rows = collect()
        if rows is None:
            return 1
        save_snapshot(rows)
        print(f"collected={len(rows)}")
        result = analyze()
        write_advice(result)
        print(f"status={result['status']}")
        if result.get("message"):
            print("message=" + result["message"])
        return 0
    if command == "analyze":
        result = analyze()
        write_advice(result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if command == "report":
        report()
        return 0
    print("usage: python stats.py [collect|analyze|report]")
    return 2


if __name__ == "__main__":
    sys.exit(main())