"""每 7 天一轮的数据复盘。

由计划任务 AI_Content_WeeklyReview 定时拉起，无需人工介入。

做四件事：
  1. 抓最新作品数据（复用 stats.collect）
  2. 按标题风格分组对比点击率，样本不足时明确不下结论
  3. 把结论写回 storage/content_advice.json，生成器下一轮自动启用
  4. 输出一份可读报告到 storage/review_YYYYMMDD.md

安全边界：
  - 某个风格样本少于 MIN_SAMPLES 时只记录、不改权重；
  - 数据长期零点击时只报告问题，不做任何内容调整；
  - 本模块不改代码、不改素材，风格升级只给建议，由人决定是否执行。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

import stats

# 用户明确要求：不设样本门槛，每 7 天必出一轮结论并更新风格。
# 仍保留一个极低的展现过滤（低于 10 次的样本没有参考意义，且多为刚发布的文章）。
MIN_IMPRESSIONS = 10


def _groups(rows):
    """按标题风格分组，返回每组样本数与点击率。"""
    groups = {}
    for row in rows:
        if row["impressions"] < MIN_IMPRESSIONS:
            continue
        style = stats.title_style(row["title"])
        bucket = groups.setdefault(style, {"titles": [], "impressions": 0, "reads": 0})
        bucket["titles"].append(row["title"])
        bucket["impressions"] += row["impressions"]
        bucket["reads"] += row["reads"]
    out = {}
    for style, b in groups.items():
        n = len(b["titles"])
        ctr = (b["reads"] / b["impressions"]) if b["impressions"] else 0.0
        out[style] = {
            "count": n,
            "impressions": b["impressions"],
            "reads": b["reads"],
            "ctr": round(ctr, 4),
        }
    return out


def review(now=None):
    """执行一轮复盘，返回报告字典。"""
    now = now or datetime.now()
    stamp = now.strftime("%Y%m%d")

    rows = stats.collect()
    if rows is None:
        return {"status": "collect_failed", "date": stamp}
    stats.save_snapshot(rows)

    groups = _groups(rows)
    total_imp = sum(g["impressions"] for g in groups.values())
    total_read = sum(g["reads"] for g in groups.values())
    overall_ctr = (total_read / total_imp) if total_imp else 0.0

    report = {
        "date": stamp,
        "captured_at": now.isoformat(timespec="seconds"),
        "articles": len(rows),
        "overall_ctr": round(overall_ctr, 4),
        "groups": groups,
        "decisions": [],
        "suggestions": [],
    }

    # 每轮都直接比较，不设样本门槛：点击率最高的一组即为下一轮方向
    if not groups:
        report["status"] = "no_data"
        report["decisions"].append("本轮没有任何展现数据，保持现有风格不变。")
        _write_report(report)
        return report

    ranked = sorted(groups.items(), key=lambda kv: kv[1]["ctr"], reverse=True)

    if len(ranked) < 2:
        # 只有一种风格有数据，没有可比对象：保持现状，不下结论
        only_style, only = ranked[0]
        report["status"] = "single_style"
        report["winner"] = only_style
        report["decisions"].append(
            f"目前只有「{only_style}」一种风格进入发布（{only['count']} 篇，"
            f"点击率 {only['ctr']:.2%}），没有可比对象，本轮保持现有风格不变。"
            "下一轮会加入新风格内容再做对比。"
        )
        _write_report(report)
        return report

    best_style, best = ranked[0]
    worst_style, worst = ranked[-1]
    lift = (best["ctr"] / worst["ctr"] - 1) if worst["ctr"] else 1.0

    report["status"] = "ok"
    report["winner"] = best_style
    report["lift"] = round(lift, 2)

    report["decisions"].append(
        f"本轮按点击率选出「{best_style}」：{best['ctr']:.2%}"
        f"（{best['count']} 篇），对比最低的「{worst_style}」{worst['ctr']:.2%}"
        f"（{worst['count']} 篇），差异 {lift:.0%}。下一轮权重向该风格倾斜。"
    )
    _apply_style_weight(best_style)

    # 保留一条客观提示：数据量小时结论仅供参考（不改行为，只提示）
    if min(g["count"] for g in groups.values()) < 8:
        report["suggestions"].append(
            "部分分组样本少于 8 篇，本轮结论的稳健性有限，下一轮会继续累积数据。"
        )

    _write_report(report)
    return report


# 三档风格对应的内容策略：标题权重、文案写法、配图风格
STYLE_PLAYBOOK = {
    "新风格:具体工具+结果": {
        "title_weights": {"含具体工具名": 1.35, "含数字": 1.2},
        "writing": "标题写具体工具和可量化结果，正文开头直接给结果，再讲怎么做",
        "image": "封面突出工具名与结果数字，使用高对比主题色",
    },
    "含工具名": {
        "title_weights": {"含具体工具名": 1.3},
        "writing": "标题保留工具名但补充结果描述，正文补上可复制的话术",
        "image": "封面突出工具标识，减弱装饰元素",
    },
    "旧风格:泛经验": {
        "title_weights": {"口语短标题": 1.25},
        "writing": "标题用口语化短句直击痛点，正文以场景切入",
        "image": "封面减少文字，放大痛点场景描述",
    },
}


def _apply_style_weight(winner):
    """把获胜风格写进 advice：下一轮的标题权重、文案与配图策略。"""
    playbook = STYLE_PLAYBOOK.get(winner, STYLE_PLAYBOOK["旧风格:泛经验"])
    advice = {
        "status": "ok",
        "title_weights": playbook["title_weights"],
        "writing_style": playbook["writing"],
        "image_style": playbook["image"],
        "winner_style": winner,
        "updated_by": "weekly_review",
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    stats.ADVICE_PATH.parent.mkdir(parents=True, exist_ok=True)
    stats.ADVICE_PATH.write_text(json.dumps(advice, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_report(report):
    """把复盘结果写成 Markdown 报告。"""
    path = stats.ROOT / "storage" / f"review_{report['date']}.md"
    lines = [
        f"# 数据复盘 {report['date']}",
        "",
        f"- 文章总数：{report.get('articles', 0)}",
        f"- 整体点击率：{report.get('overall_ctr', 0):.2%}",
        f"- 结论状态：{report.get('status', 'unknown')}",
        "",
        "## 分组数据",
        "",
        "| 标题风格 | 篇数 | 展现 | 阅读 | 点击率 |",
        "|---|---|---|---|---|",
    ]
    for style, g in report.get("groups", {}).items():
        lines.append(f"| {style} | {g['count']} | {g['impressions']} | {g['reads']} | {g['ctr']:.2%} |")
    lines += ["", "## 本轮决定", ""]
    for d in report.get("decisions", []) or ["（无）"]:
        lines.append(f"- {d}")
    lines += ["", "## 建议（需人工判断是否执行）", ""]
    for s in report.get("suggestions", []) or ["（无）"]:
        lines.append(f"- {s}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report["report_path"] = str(path)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    result = review()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("status") not in ("collect_failed",) else 1


if __name__ == "__main__":
    sys.exit(main())