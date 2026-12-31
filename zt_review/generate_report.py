#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按提示词模板生成第一、二步与第三步量化数据；第三步文字分析由智能体补充资料后定稿。"""
import argparse
import datetime as dt
import json
import os

from render_html import DEFAULT_FOOTER, SOURCES_DETAIL_DEFAULT


def date_cn(d):
    o = dt.datetime.strptime(d, "%Y%m%d")
    return f"{o.year}年{o.month}月{o.day}日"


def sign_pct(x):
    return ("上涨" if x >= 0 else "下跌") + f"{abs(x):.2f}%"


def make_digest(market):
    """摘要：仅从第一部分（大盘位置）与第二部分（市场情绪）提取，控制在 60 字内"""
    date = market["date"]
    idx = market["indices"]
    m = market["market"]
    sh = idx["sh"]
    parts = [f"{int(date[4:6])}月{int(date[6:8])}日沪指{'涨' if sh['pct'] >= 0 else '跌'}{abs(sh['pct']):.2f}%"]
    tot = idx.get("total_amount_yi") or 0
    ch = idx.get("amount_change_yi")
    if ch is not None:
        parts.append(f"两市成交{tot / 10000:.2f}万亿{'放量' if ch >= 0 else '缩量'}{abs(ch):.0f}亿")
    top = market["sectors"][0]["sector"] if market.get("sectors") else ""
    parts.append(f"涨停{market['pools']['zt']['tc']}家、最高{m['max_board']}板" + (f"，{top}领涨" if top else ""))
    d = "，".join(parts[:2]) + "；" + parts[2] + "。"
    return d[:61]


def build(market, selected):
    date = market["date"]
    idx = market["indices"]
    m = market["market"]
    sh, sz, cyb = idx["sh"], idx["sz"], idx["cyb"]
    if selected:
        title = f"{date_cn(date)}涨停复盘-{selected['code']}{selected['name']}"
    else:
        title = f"{date_cn(date)}涨停复盘"
    total_yi = idx.get("total_amount_yi") or 0
    amt_str = f"{total_yi / 10000:.2f}万亿"
    if idx.get("amount_change_yi") is not None:
        ch = idx["amount_change_yi"]
        amt_cmp = f"比上一日{'放量' if ch >= 0 else '缩量'}{abs(ch):.0f}亿"
    else:
        amt_cmp = "比上一日放量/缩量待核"

    step1 = (
        f"{date_cn(date)}收盘，沪指{sign_pct(sh['pct'])}报{sh['price']:.2f}点，"
        f"深成指{sign_pct(sz['pct'])}报{sz['price']:.2f}点，"
        f"创业板指{sign_pct(cyb['pct'])}报{cyb['price']:.2f}点。"
        f"沪深两市成交额{amt_str}，{amt_cmp}。"
    )

    zt, dt_n, zb = market["pools"]["zt"]["tc"], market["pools"]["dt"]["tc"], market["pools"]["zb"]["tc"]
    max_board = m["max_board"]
    mb_names = "、".join(m["max_board_stocks"][:3])
    yavg = m.get("prev_zt_today_avg_pct")
    yavg_str = ("上涨" if yavg >= 0 else "下跌") + f"{abs(yavg):.2f}%" if yavg is not None else "待核"
    step2_head = (
        f"两市涨停{zt}家，跌停{dt_n}家，炸板{zb}家，炸板率{m['zha_rate_pct']:.2f}%，"
        f"最高{max_board}板({mb_names})，连板股{m['lianban_count']}只，"
        f"连板晋级率{m['promotion_rate_pct']:.2f}%。昨日涨停今日平均{yavg_str}，"
        f"大面股(跌幅>7%){m['big_loss_count']}只，涨跌家数{m['up']}:{m['down']}，"
        f"下跌个股占比{m['down_ratio_pct']:.2f}%。"
    )
    top = market["sectors"][:3]
    sectors = "；".join(
        f"【{s['sector']}】：涨停{s['count']}家（代表股：{'、'.join(s['leaders'][:2])}），"
        f"梯队完整度【{s['ladder']}】" for s in top
    )
    # 主线板块与情绪定性合并为一段（第二步仅「数据行」+「合并段」两段）
    step2 = step2_head + "\n主线板块：" + sectors + "。情绪定性：【待补：情绪周期定性与赚钱效应描述】。"

    if selected:
        s = selected
        vr = f"{s['vol_ratio']:.2f}" if s.get("vol_ratio") else "待核"
        step3 = (
            f"第三步：个股分析({s['code']}-{s['name']})\n"
            f"公司概况：【待补：主营业务、所属板块、概念题材、近期业绩】\n"
            f"板块资金：板块地位【待补】，资金流向：主力净流入/流出【待补】万元\n"
            f"详细数据：封板{s['fbt'][:5]}｜开板{s['zbc']}次｜封单{s['fund_wan']:.2f}万元｜"
            f"封成比{s['fund_to_amount_pct'] / 100:.2f}｜封流比{s['fund_to_float_pct']:.2f}%｜"
            f"换手{s['turnover']:.2f}%｜量比{vr}｜成交额{s['amount_yi']:.2f}亿元。\n"
            f"涨停原因：【待补】\n风险因素：【待补】\n"
            f"技术分析与关键点位：压力位：{s['box_high']:.2f}元（箱体上沿，突破后压力转支撑）；"
            f"支撑位：【待补】\n关键观察：【待补】"
        )
    else:
        step3 = "第三步：个股分析-无"

    return {
        "date": date, "date_cn": date_cn(date), "title": title,
        "step1": step1, "step2": step2, "step3": step3,
        "selected": selected,
        "declare": "⚠️ 重要声明：\n1.本文仅为个人的复盘记录，不构成任何投资建议，不推荐个股，不提供买卖时机与价格判断。\n2.文中标的仅用于个人分析，不代表未来走势。股市有风险，投资需谨慎。",
        "sectors": market["sectors"][:6],
        "digest": make_digest(market),
        "footer": DEFAULT_FOOTER,
        "sources_detail": SOURCES_DETAIL_DEFAULT,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True)
    ap.add_argument("--selected", required=True)
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    m = json.load(open(args.market, encoding="utf-8"))
    s = json.load(open(args.selected, encoding="utf-8"))
    out = build(m, s.get("selected"))
    path = args.output or os.path.join(os.path.dirname(os.path.abspath(args.market)), f"draft_{m['date']}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
