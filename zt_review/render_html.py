#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 draft_YYYYMMDD.json 渲染为微信公众号可用的内联样式 HTML。

版式（固定，不随内容变化）：
  1) 文首灰色声明框：加粗「⚠️ 重要声明：」+ 两条序号各占一行
  2) 分割线
  3) 「第一步：大盘位置」h2 红边标题 + 正文段落
  4) 分割线
  5) 「第二步：市场情绪」h2 红边标题 + 正文段落
  6) 分割线
  7) 「第三步：个股分析(...)」h2 红边标题 + 正文段落（标签加粗）
  8) 文末来源说明（小字灰）
step1/step2/step3 为纯文本，段落之间用换行分隔；若文本第一行已带「第X步：」则直接用作标题，否则按固定标题补齐。
"""
import argparse
import html
import json
import re

STEP_TITLES = {
    "step1": "第一步：大盘位置",
    "step2": "第二步：市场情绪",
    "step3": "第三步：个股分析",
}
DECLARE_TITLE = "⚠️ 重要声明："
DECLARE_ITEMS = [
    "1.本文仅为个人的复盘记录，不构成任何投资建议，不推荐个股，不提供买卖时机与价格判断。",
    "2.文中标的仅用于个人分析，不代表未来走势。股市有风险，投资需谨慎。",
]
DEFAULT_FOOTER = ("数据来源：腾讯财经（指数/行情/资金流向）、东方财富涨停池（涨停/跌停/炸板，沪深A股口径）、"
                  "新浪财经（历史日线）；涨跌家数为沪深A股口径（不含北交所）。仅个人复盘记录，不构成投资建议。")

P_STYLE = "margin:0 0 12px;font-size:15px;line-height:1.8;color:#333;"
H2_STYLE = ("font-size:18px;font-weight:bold;color:#1a1a1a;border-left:4px solid #c0392b;"
            "padding-left:8px;margin:0 0 14px;line-height:1.5;")
DIVIDER = ('<section style="margin:22px 0;height:0;line-height:0;font-size:0;'
           'border-top:1px solid #e3e3e3;overflow:hidden;">&nbsp;</section>')


def esc(s):
    return html.escape(str(s), quote=False)


def divider():
    return DIVIDER


def render_declare():
    parts = ['<section style="background:#f6f6f6;border-radius:4px;padding:12px 14px;margin:0 0 4px;">',
             f'<p style="margin:0 0 6px;font-size:13px;line-height:1.7;color:#666;font-weight:bold;">{esc(DECLARE_TITLE)}</p>']
    for i, item in enumerate(DECLARE_ITEMS):
        margin = "0" if i == len(DECLARE_ITEMS) - 1 else "0 0 4px"
        parts.append(f'<p style="margin:{margin};font-size:13px;line-height:1.7;color:#666;">{esc(item)}</p>')
    parts.append("</section>")
    return "\n".join(parts)


def render_paragraph(text, bold_label=False):
    t = text.strip()
    if not t:
        return ""
    if bold_label:
        m = re.match(r"^([^：:]{1,14}[：:])(.*)$", t)
        if m:
            return (f'<p style="{P_STYLE}"><strong>{esc(m.group(1))}</strong>'
                    f'{esc(m.group(2))}</p>')
    return f'<p style="{P_STYLE}">{esc(t)}</p>'


def render_step(key, text, bold_label=False):
    lines = [x.strip() for x in str(text or "").split("\n") if x.strip()]
    title = STEP_TITLES[key]
    if lines and re.match(r"^第[一二三]步[：:]", lines[0]):
        title = lines[0]
        lines = lines[1:]
    out = [f'<h2 style="{H2_STYLE}">{esc(title)}</h2>']
    for p in lines:
        out.append(render_paragraph(p, bold_label=bold_label))
    return "\n".join(x for x in out if x)


def build_html(draft):
    footer = draft.get("footer") or DEFAULT_FOOTER
    parts = [
        '<section style="font-size:15px;line-height:1.8;color:#333;">',
        render_declare(),
        divider(),
        render_step("step1", draft.get("step1")),
        divider(),
        render_step("step2", draft.get("step2")),
        divider(),
        render_step("step3", draft.get("step3"), bold_label=True),
        '<p style="margin:22px 0 0;font-size:12px;line-height:1.7;color:#999;'
        'border-top:1px solid #eee;padding-top:10px;">' + esc(footer) + "</p>",
        "</section>",
    ]
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    d = json.load(open(args.draft, encoding="utf-8"))
    doc = build_html(d)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(doc)
    print(json.dumps({"ok": True, "title": d.get("title"), "html_chars": len(doc),
                      "output": args.output}, ensure_ascii=False))


if __name__ == "__main__":
    main()
