#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 draft_YYYYMMDD.json 渲染为微信公众号可用的内联样式 HTML。

版式（固定，不随内容变化）：
  1) 文首灰色声明框：加粗「⚠️ 重要声明：」+ 两条序号行（三行均加粗）
  2) 分隔线（纯文本 ------------------------------ ，共 4 条）
  3) 「第一步：大盘位置」h2 红边标题 + 正文段落
  4) 分隔线
  5) 「第二步：市场情绪」h2 红边标题 + 正文段落
  6) 分隔线
  7) 「第三步：个股分析(...)」h2 红边标题 + 正文段落（标签加粗）
  8) 分隔线（第 4 条）
  9) 文末来源说明（小字灰，文章最后一行，仅列来源名称）
  10) 来源明细以 HTML 注释留痕（正文不展示），同时写入 sources_YYYYMMDD.json 便于回溯
step1/step2/step3 为纯文本，段落之间用换行分隔；若首行已带「第X步：」则直接用作标题，否则按固定标题补齐。
"""
import argparse
import html
import json
import os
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
DEFAULT_FOOTER = "数据来源：腾讯财经、新浪、东方财富、上交所、深交所、通达信"
# 正文只展示上面一行来源名称；明细不展示，以 HTML 注释留痕并写入 sources_YYYYMMDD.json，便于回溯
SOURCES_DETAIL_DEFAULT = [
    {"item": "指数点位与涨跌幅（沪指/深成指/创业板指）", "source": "腾讯财经",
     "detail": "qt.gtimg.cn 指数行情 sh000001/sz399001/sz399006，取现价、涨跌幅", "role": "主采集"},
    {"item": "两市成交额及较上一日放量/缩量", "source": "腾讯财经",
     "detail": "qt.gtimg.cn 指数行情成交额字段（沪市+深市，万元→亿元）；上一交易日成交额取 amount_history.json", "role": "主采集，口径与上交所/深交所公布数据交叉核对"},
    {"item": "涨跌家数、平盘、下跌占比、大面股（跌幅>7%）、在交易股票数", "source": "腾讯财经",
     "detail": "qt.gtimg.cn 沪深A股逐股行情（含科创板、创业板，不含北交所），按涨跌额符号判定", "role": "主采集，与通达信沪深A股统计交叉核对"},
    {"item": "交易日判定与上一交易日", "source": "新浪", "detail": "指数日K线最近交易日（sh000001）", "role": "主采集"},
    {"item": "涨停/跌停/炸板家数、炸板率、连板数、连板梯队、主线板块、封板时间、封单金额、换手等", "source": "东方财富",
     "detail": "push2ex.eastmoney.com 涨停池/跌停池/炸板池接口，date=YYYYMMDD 沪深A股口径", "role": "主采集"},
    {"item": "连板晋级率、首板晋级率、昨日涨停今日平均涨幅", "source": "东方财富 + 腾讯财经",
     "detail": "东方财富昨日涨停池（前交易日）+ 腾讯财经当日行情涨跌幅", "role": "主采集"},
    {"item": "个股日线（前15日箱体、前20日均量、前20日涨幅）", "source": "新浪",
     "detail": "quotes.sina.cn 日K接口（scale=240，180根）", "role": "主采集（选股形态计算）"},
    {"item": "个股资金流（超大单/大单/主力净额）", "source": "新浪",
     "detail": "vip.stock.finance.sina.com.cn MoneyFlow 接口（r0/r1/netamount）", "role": "主采集"},
    {"item": "市场成交额与交易日历复核", "source": "上交所、深交所",
     "detail": "沪深交易所公布的成交额与交易日作为口径基准", "role": "交叉核对"},
    {"item": "涨跌家数口径复核", "source": "通达信",
     "detail": "通达信沪深A股涨跌家数统计作为口径基准", "role": "交叉核对"},
]


def source_comment(detail):
    """正文不展示的来源明细，以 HTML 注释留痕（便于回溯，不影响微信排版）"""
    if not detail:
        return ""
    lines = ["<!-- 数据来源明细（仅留痕，不在正文展示）"]
    for i, s in enumerate(detail, 1):
        lines.append(f"{i}. {s.get('item')} | 来源：{s.get('source')} | {s.get('detail')} | {s.get('role')}")
    lines.append("-->")
    return "\n".join(lines)

P_STYLE = "margin:0 0 12px;font-size:15px;line-height:1.8;color:#333;"
H2_STYLE = ("font-size:18px;font-weight:bold;color:#1a1a1a;border-left:4px solid #c0392b;"
            "padding-left:8px;margin:0 0 14px;line-height:1.5;")
# 分隔符：与用户模板统一，纯文本 30 个半角减号，全篇共 4 条
DIVIDER_TEXT = "-" * 30
DIVIDER_STYLE = "margin:14px 0;font-size:15px;line-height:1.2;color:#999999;letter-spacing:0;"


def esc(s):
    return html.escape(str(s), quote=False)


def divider():
    return f'<p style="{DIVIDER_STYLE}">{DIVIDER_TEXT}</p>'


def render_declare():
    parts = ['<section style="background:#f6f6f6;border-radius:4px;padding:12px 14px;margin:0 0 4px;">',
             f'<p style="margin:0 0 6px;font-size:13px;line-height:1.7;color:#666;font-weight:bold;">{esc(DECLARE_TITLE)}</p>']
    for i, item in enumerate(DECLARE_ITEMS):
        margin = "0" if i == len(DECLARE_ITEMS) - 1 else "0 0 4px"
        parts.append(f'<p style="margin:{margin};font-size:13px;line-height:1.7;color:#666;font-weight:bold;">'
                     f'{esc(item)}</p>')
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
    detail = draft.get("sources_detail") or SOURCES_DETAIL_DEFAULT
    parts = [
        '<section style="font-size:15px;line-height:1.8;color:#333;">',
        render_declare(),
        divider(),
        render_step("step1", draft.get("step1")),
        divider(),
        render_step("step2", draft.get("step2")),
        divider(),
        render_step("step3", draft.get("step3"), bold_label=True),
        divider(),
        '<p style="margin:10px 0 0;font-size:12px;line-height:1.7;color:#999;">' + esc(footer) + "</p>",
        source_comment(detail),
        "</section>",
    ]
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--sources-out", default=None, help="来源明细留痕文件，默认写到输出目录 sources_YYYYMMDD.json")
    args = ap.parse_args()
    d = json.load(open(args.draft, encoding="utf-8"))
    doc = build_html(d)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(doc)
    detail = d.get("sources_detail") or SOURCES_DETAIL_DEFAULT
    src_path = args.sources_out or os.path.join(
        os.path.dirname(os.path.abspath(args.output)), f"sources_{d.get('date') or 'unknown'}.json")
    with open(src_path, "w", encoding="utf-8") as f:
        json.dump({"date": d.get("date"), "footer": d.get("footer") or DEFAULT_FOOTER,
                   "detail": detail}, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok": True, "title": d.get("title"), "html_chars": len(doc),
                      "dividers": doc.count(DIVIDER_TEXT), "output": args.output,
                      "sources_out": src_path}, ensure_ascii=False))


if __name__ == "__main__":
    main()
