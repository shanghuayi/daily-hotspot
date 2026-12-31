#!/usr/bin/env python3
"""Render the fixed WeChat '纯榜单' article from article_data.json.

Layout: uniform title + 10 ranked items (linked title + 2-3 sentence summary + 查看原文).
No intro, hot score, platform tags, trend emojis, stats, closing or CTA.
"""

import argparse
import datetime
import html
import json
import re
from pathlib import Path

RANK_COLORS = {1: "#c8161d", 2: "#e8792b", 3: "#d9a520"}
DEFAULT_DISCLAIMER = "免责声明：本文整理自公开报道，仅作资讯速览，如有侵权请联系删除。"


def load_disclaimer() -> str:
    root = Path(__file__).resolve().parent.parent
    # 固定模板唯一来源：templates/disclaimer.txt
    tpl = root / "templates" / "disclaimer.txt"
    try:
        text = tpl.read_text(encoding="utf-8").strip()
        if text:
            return text
    except Exception:
        pass
    try:
        text = json.loads((root / "config" / "filter_rules.json").read_text(encoding="utf-8")) \
            .get("template", {}).get("disclaimer", "")
        if text.strip():
            return text.strip()
    except Exception:
        pass
    return DEFAULT_DISCLAIMER


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=False)


def safe_url(value) -> str:
    url = html.unescape(str(value or "")).strip()
    if url.startswith("http://") or url.startswith("https://"):
        return html.escape(url, quote=True)
    return ""


def validate(data: dict, top_n: int = 10) -> None:
    items = data.get("items", [])
    if not (1 <= len(items) <= top_n):
        raise ValueError(f"条目数量须为 1 至 {top_n}（去重后不足 10 条据实输出，不补凑），当前为 {len(items)}")
    for idx, item in enumerate(items, 1):
        if not str(item.get("title", "")).strip():
            raise ValueError(f"第 {idx} 条缺少标题")
        if not str(item.get("summary", "")).strip():
            raise ValueError(f"第 {idx} 条缺少核心速读摘要")
        if int(item.get("rank", idx)) != idx:
            raise ValueError(f"第 {idx} 条排名不符：{item.get('rank')}")
    if not str(data.get("main_title", "")).strip():
        raise ValueError("缺少主标题")


def render_item(item: dict) -> str:
    rank = int(item["rank"])
    badge_bg = RANK_COLORS.get(rank, "#8f959e")
    title = esc(item["title"])
    url = safe_url(item.get("url"))
    title_html = (f'<a href="{url}" target="_blank" style="color:#1f2329;text-decoration:none;">{title}</a>'
                  if url else title)
    summary = esc(item.get("summary", ""))
    link_hint = (f'<a href="{url}" target="_blank" style="color:#c8161d;text-decoration:none;font-size:13px;">查看原文 ↗</a>'
                 if url else "")
    return f'''    <section style="margin:0 0 18px;padding:0 0 16px;border-bottom:1px solid #eceef2;">
      <section style="margin:0 0 8px;">
        <span style="display:inline-block;min-width:26px;height:26px;line-height:26px;text-align:center;border-radius:50%;background:{badge_bg};color:#ffffff;font-size:13px;font-weight:800;margin-right:8px;vertical-align:middle;">{rank}</span>
        <span style="font-size:17px;font-weight:700;color:#1f2329;vertical-align:middle;">{title_html}</span>
      </section>
      <p style="margin:0 0 6px;font-size:14px;color:#4e5969;line-height:1.85;">{summary}</p>
      {link_hint}
    </section>'''


def render_markdown(data: dict) -> str:
    lines = [f"# {data['main_title']}", ""]
    for item in data["items"]:
        url = safe_url(item.get("url"))
        title = f"[{item['title']}]({url})" if url else item["title"]
        lines.append(f"{item['rank']}. **{title}**")
        lines.append("")
        lines.append(item.get("summary", ""))
        if url:
            lines.append(f"[查看原文 ↗]({url})")
        lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(load_disclaimer())
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_links_page(data: dict, history: list = None) -> str:
    rows = []
    for item in data["items"]:
        url = safe_url(item.get("url"))
        title = esc(item["title"])
        link = (f'<a href="{url}" target="_blank" rel="noopener">{title}</a>' if url else title)
        rows.append(f'<li><span class="rank">{item["rank"]}</span>{link}</li>')
    nav = ""
    if history:
        links_html = " · ".join(
            f'<a class="hist" href="{esc(d)}/">{esc(d)}</a>' for d in history
        )
        nav = f'<nav class="history">往期：{links_html}</nav>'
    return f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(data["main_title"])} · 原文链接汇总</title>
<script async src="https://cdn.jsdelivr.net/npm/@tencent-ai/workbuddy-analytics@latest/lib/analytics.global.js"></script>
<style>body{{max-width:720px;margin:0 auto;padding:24px 18px;font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;color:#1f2329;line-height:1.7;background:#fafbfc}}
h1{{font-size:21px;margin:0 0 20px}}
.history{{font-size:12px;color:#86909c;margin:0 0 16px}}a.hist{{color:#86909c;font-weight:400;text-decoration:none}}a.hist:hover{{color:#c8161d;text-decoration:underline}}
ol{{list-style:none;padding:0;margin:0}}li{{background:#fff;border:1px solid #eceef2;border-radius:10px;padding:14px 16px;margin-bottom:10px;display:flex;gap:10px;align-items:baseline}}
.rank{{display:inline-block;min-width:24px;height:24px;line-height:24px;text-align:center;border-radius:50%;background:#c8161d;color:#fff;font-size:12px;font-weight:700}}
a{{color:#1f2329;font-weight:600;text-decoration:none;flex:1}}a:hover{{color:#c8161d;text-decoration:underline}}
.disclaimer{{margin:22px 0 0;padding:12px 14px;border-top:1px dashed #dcdfe6;font-size:12px;color:#86909c;line-height:1.7}}</style></head>
<body><h1>{esc(data["main_title"])}</h1>
{nav}
<ol>{"".join(rows)}</ol>
<p class="disclaimer">{esc(load_disclaimer())}</p></body></html>'''


def main():
    parser = argparse.ArgumentParser(description="Render WeChat hot-topic morning article")
    parser.add_argument("--input", required=True, help="article_data.json path")
    parser.add_argument("--output-dir", required=True, help="output directory")
    parser.add_argument("--template", default=None, help="HTML template path")
    parser.add_argument("--landing-date", default=None,
                        help="落地页归档槽位 YYYY-MM-DD / YYYY-MM-DD-am / YYYY-MM-DD-pm（默认北京时间今日早报）")
    args = parser.parse_args()

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    validate(data)

    root = Path(__file__).resolve().parent.parent
    template_path = Path(args.template) if args.template else root / "templates" / "wechat_article.html"
    template = template_path.read_text(encoding="utf-8")
    rendered = template.replace("{{MAIN_TITLE}}", esc(data["main_title"]))
    rendered = rendered.replace("{{ITEMS}}", "\n".join(render_item(i) for i in data["items"]))
    disclaimer = load_disclaimer()
    disclaimer_html = (
        f'    <p style="margin:6px 0 0;padding:12px 0 0;border-top:1px dashed #e5e6eb;'
        f'font-size:12px;color:#86909c;line-height:1.75;">{esc(disclaimer)}</p>'
    )
    rendered = rendered.replace("{{DISCLAIMER}}", disclaimer_html)

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "article.html").write_text(rendered, encoding="utf-8")
    (out_dir / "article.md").write_text(render_markdown(data), encoding="utf-8")
    landing = root / "landing"
    landing.mkdir(parents=True, exist_ok=True)
    landing_date = args.landing_date or datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8))
    ).strftime("%Y-%m-%d")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(-am|-pm)?", landing_date):
        raise ValueError("landing-date 须为 YYYY-MM-DD / YYYY-MM-DD-am / YYYY-MM-DD-pm 格式")

    # 同时纳入 landing/<槽位>/index.html 与仓库根 <槽位>/index.html：
    # 云端会话从仓库克隆后 landing/ 为空，历史归档实际位于仓库根目录（GitHub Pages /(root) 发布源）
    slot_order = {"": 0, "-am": 1, "-pm": 2}
    history_dirs = set()
    for base in (landing, root):
        for p in base.glob("*/index.html"):
            name = p.parent.name
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}(-am|-pm)?", name) and (p.parent / "index.html").is_file():
                history_dirs.add(name)
    if landing_date not in history_dirs:
        history_dirs.add(landing_date)
    history = sorted(
        history_dirs,
        key=lambda s: (s[:10], slot_order.get(s[10:], 0), s),
        reverse=True,
    )

    links_page = render_links_page(data)
    dated_page = render_links_page(data, history)
    (out_dir / "article_links.html").write_text(links_page, encoding="utf-8")

    dated_dir = landing / landing_date
    dated_dir.mkdir(parents=True, exist_ok=True)
    (dated_dir / "index.html").write_text(dated_page, encoding="utf-8")
    if landing_date == history[0] or not (landing / "index.html").exists():
        (landing / "index.html").write_text(dated_page, encoding="utf-8")
    links = [{"rank": i["rank"], "title": i["title"], "url": safe_url(i.get("url"))}
             for i in data["items"]]
    meta = {
        "title": data["main_title"],
        "digest": " ｜ ".join(i["title"] for i in data["items"][:3])[:100],
        "item_count": len(data["items"]),
        "publish_mode": "draft_then_notify",
        "linked_items": sum(1 for l in links if l["url"]),
        "links": links,
    }
    (out_dir / "article_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"OK: {out_dir / 'article.html'} ({len(data['items'])} items, "
          f"{meta['linked_items']} linked) | landing_date={landing_date} "
          f"| dated_page={dated_dir / 'index.html'}")


if __name__ == "__main__":
    main()
