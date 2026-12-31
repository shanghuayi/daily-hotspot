#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 draft_YYYYMMDD.json 渲染为微信公众号可粘贴的内联样式 HTML。
输入 draft: {title, declare, step1, step2, step3, footer?}
step1/step2/step3 为纯文本，多个段落用换行分隔；每个 step 的第一行若以「第X步：」开头则渲染为 h2 标题，其余行渲染为段落。
"""
import argparse
import html
import json
import re


def esc(s):
    return html.escape(s, quote=False)


def render_paragraph(text, bold_label=False):
    t = text.strip()
    if not t:
        return ""
    if bold_label:
        m = re.match(r"^([^：:]{1,12}[：:])(.*)$", t)
        if m:
            return (f'<p style="margin:0 0 12px;font-size:15px;line-height:1.8;color:#333;">'
                    f'<strong>{esc(m.group(1))}</strong>{esc(m.group(2))}</p>')
    return f'<p style="margin:0 0 12px;font-size:15px;line-height:1.8;color:#333;">{esc(t)}</p>'


def render_step(text, bold_label=False):
    lines = [x.strip() for x in str(text or "").split("\n") if x.strip()]
    if not lines:
        return ""
    out = []
    head = lines[0]
    if head.startswith("第") and "步" in head[:5]:
        out.append(f'<h2 style="font-size:18px;font-weight:bold;color:#1a1a1a;'
                   f'border-left:4px solid #c0392b;padding-left:8px;margin:26px 0 12px;">{esc(head)}</h2>')
        rest = lines[1:]
    else:
        rest = lines
    for p in rest:
        out.append(render_paragraph(p, bold_label=bold_label))
    return "\n".join(out)


def build_html(draft):
    declare = draft.get("declare") or ""
    footer = draft.get("footer") or "数据来源：腾讯财经（指数/行情/资金流向）、东方财富涨停池（涨停/跌停/炸板，沪深A股口径）、新浪财经（历史日线）；涨跌家数为沪深A股口径（不含北交所）。仅个人复盘记录，不构成投资建议。"
    parts = ['<div style="font-size:15px;line-height:1.8;color:#333;">']
    if declare:
        parts.append(
            '<p style="color:#8a8a8a;font-size:13px;line-height:1.75;background:#f6f6f6;'
            'padding:10px 12px;border-radius:4px;margin:0 0 18px;">' + esc(declare) + "</p>")
    parts.append(render_step(draft.get("step1")))
    parts.append(render_step(draft.get("step2")))
    parts.append(render_step(draft.get("step3"), bold_label=True))
    parts.append(
        '<p style="margin:22px 0 0;font-size:12px;line-height:1.7;color:#999;'
        'border-top:1px solid #eee;padding-top:10px;">' + esc(footer) + "</p>")
    parts.append("</div>")
    return "\n".join(x for x in parts if x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    d = json.load(open(args.draft, encoding="utf-8"))
    doc = build_html(d)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(doc)
    print(json.dumps({"ok": True, "title": d.get("title"), "html_chars": len(doc), "output": args.output}, ensure_ascii=False))


if __name__ == "__main__":
    main()
