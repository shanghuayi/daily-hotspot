#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按定稿规则自动从当日涨停池选出一只首板平台箱体突破标的。
规则：首板 + 3~30元 + 非ST/非双创北交 + 成交额>=1亿 + 放量突破15日箱体(振幅<=20%,突破>=3%)
      + 前20日累计涨幅<=30%(位置不过高)
排序：封板时间(10:30前最佳) > 封板资金量与强度 > 一条线拉涨停 > 板块地位(辅)
"""
import argparse
import concurrent.futures
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_market import sh_code, sina_kline, tencent_quotes


def is_trading_day(date_str):
    """用腾讯行情时间戳判断当日是否为交易日（时间戳日期与 date_str 一致）"""
    q = tencent_quotes(["sh000001"], literal=True).get("sh000001")
    if not q:
        return False, "无法获取指数行情"
    stamp = q.get("time", "")[:8]
    return stamp == date_str, f"指数行情时间戳 {stamp}"


def calc_candidate(item, kline, quote):
    code, name = item["c"], item["n"]
    if not kline or len(kline) < 60:
        return None
    bars = kline[:-1]  # 涨停前历史基准
    close = float(item["p"]) / 1000.0
    prev_close = float(quote["prev_close"]) if quote and quote.get("prev_close") else bars[-1]["close"]
    low_today = float(quote["low"]) if quote and quote.get("low") else close
    vol_today = kline[-1]["volume"]
    vol20 = sum(b["volume"] for b in bars[-20:]) / 20
    box = bars[-15:]
    box_high = max(b["high"] for b in box)
    box_low = min(b["low"] for b in box)
    box_amp = (box_high - box_low) / box_low * 100
    closes = [b["close"] for b in bars]
    prev20_pct = (closes[-1] / closes[-21] - 1) * 100 if len(closes) > 21 else 999
    fund = float(item.get("fund", 0))          # 封单金额（元）
    amount = float(item.get("amount", 0))      # 成交额（元）
    ltsz = float(item.get("ltsz", 0))          # 流通市值（元）
    fbt = int(item.get("fbt", 150000))         # 首次封板时间 HHMMSS
    zbc = int(item.get("zbc", 0))              # 开板次数
    break_pct = (close / box_high - 1) * 100 if box_high else 0

    cond = {
        "首板": item.get("lbc", 1) == 1,
        "股价3-30元": 3 <= close <= 30,
        "非ST/非双创北交": "ST" not in name and code[:2] not in ("68", "43", "83", "87", "92"),
        "成交额>=1亿": amount >= 1e8,
        "突破15日箱体上沿": close > box_high,
        "箱体振幅<=20%": box_amp <= 20,
        "突破幅度>=3%": break_pct >= 3,
        "放量>=1.5倍": vol20 > 0 and vol_today / vol20 >= 1.5,
        "位置不过高(前20日涨<=30%)": prev20_pct <= 30,
    }
    if not all(cond.values()):
        return {"code": code, "name": name, "passed": False, "failed": [k for k, v in cond.items() if not v]}

    # 打分：封板时间 > 封板资金量/强度 > 一条线拉涨停 > 板块地位
    hhmm = fbt // 100
    if hhmm <= 930:
        s_time = 40
    elif hhmm <= 1000:
        s_time = 35
    elif hhmm <= 1030:
        s_time = 28
    elif hhmm <= 1130:
        s_time = 18
    else:
        s_time = 6

    fund_yi = fund / 1e8
    s_fund_amount = min(20, fund_yi * 20)  # 1亿=20分，5000万=10分
    fund_to_amount = fund / amount * 100 if amount else 0
    fund_to_float = fund / ltsz * 100 if ltsz else 0
    s_fund_strength = min(15, fund_to_amount * 1.5) + min(10, fund_to_float * 10)

    one_line = (zbc == 0 and low_today >= min(prev_close, float(quote["open"]) if quote else prev_close))
    if one_line:
        s_shape = 15
    elif zbc == 0:
        s_shape = 8
    else:
        s_shape = 0

    return {
        "code": code, "name": name, "passed": True,
        "price": close, "sector": item.get("hybk", ""),
        "fbt": f"{fbt // 10000:02d}:{fbt // 100 % 100:02d}:{fbt % 100:02d}",
        "zbc": zbc, "one_line": one_line,
        "fund_wan": round(fund / 1e4, 2), "amount_yi": round(amount / 1e8, 2),
        "turnover": round(float(item.get("hs", 0)), 2),
        "vol_ratio": round(float(quote["vol_ratio"]), 2) if quote and quote.get("vol_ratio") else None,
        "float_mv_yi": round(ltsz / 1e8, 2),
        "fund_to_amount_pct": round(fund_to_amount, 2), "fund_to_float_pct": round(fund_to_float, 3),
        "box_high": box_high, "box_amp_pct": round(box_amp, 2), "break_pct": round(break_pct, 2),
        "vol_ratio_20": round(vol_today / vol20, 2), "prev20_pct": round(prev20_pct, 2),
        "score": {"封板时间": s_time, "封单金额": round(s_fund_amount, 2),
                  "封单强度": round(s_fund_strength, 2), "一条线涨停": s_shape},
        "base_score": round(s_time + s_fund_amount + s_fund_strength + s_shape, 2),
    }


def fetch_one(item):
    for attempt in range(3):
        try:
            k = sina_kline(item["c"], 180)
            if k:
                return item["c"], k
        except Exception:
            time.sleep(0.6 * (attempt + 1))
    return item["c"], []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    m = json.load(open(args.market, encoding="utf-8"))
    zt = m["pools"]["zt"]["pool"]
    quotes = tencent_quotes([x["c"] for x in zt])
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        klines = dict(ex.map(fetch_one, zt))
    passed, failed = [], []
    for x in zt:
        r = calc_candidate(x, klines.get(x["c"], []), quotes.get(x["c"]))
        if not r:
            continue
        (passed if r["passed"] else failed).append(r)

    # 板块地位为辅：同板块涨停家数 + 板块内封板最早
    sector_cnt = {}
    for x in zt:
        b = x.get("hybk", "")
        sector_cnt[b] = sector_cnt.get(b, 0) + 1
    for r in passed:
        cnt = sector_cnt.get(r["sector"], 0)
        s_sector = min(8, cnt * 0.8)
        sector_min_fbt = min((int(c.get("fbt", 150000)) for c in zt if c.get("hybk") == r["sector"]), default=150000)
        if int(r["fbt"].replace(":", "")) <= sector_min_fbt:
            s_sector += 4
        r["score"]["板块地位(辅)"] = round(s_sector, 2)
        r["total_score"] = round(r["base_score"] + s_sector, 2)
    passed.sort(key=lambda r: -r["total_score"])

    out = {"date": args.date, "zt_count": len(zt), "passed_count": len(passed),
           "selected": passed[0] if passed else None, "passed": passed, "failed": failed}
    path = args.output or f"/workspace/zt_analysis/selected_{args.date}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({"date": args.date, "passed_count": len(passed),
                      "selected": out["selected"], "ranking": [
                          {"code": r["code"], "name": r["name"], "score": r["total_score"], "fbt": r["fbt"],
                           "fund_wan": r["fund_wan"], "one_line": r["one_line"]} for r in passed[:8]],
                      "output": path}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
