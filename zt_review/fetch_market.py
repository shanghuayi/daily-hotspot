#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股涨停复盘数据采集：指数、涨跌停炸板池、全市场涨跌家数、昨日涨停表现、板块梯队、个股详情。
仅使用免费公开接口：腾讯财经(qt.gtimg.cn)、东方财富涨停池(push2ex.eastmoney.com)、新浪财经。
"""
import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import sys
import time

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}
EM_UA = {**UA, "Referer": "https://quote.eastmoney.com/zt/ztb.html"}
SINA_UA = {**UA, "Referer": "https://finance.sina.com.cn"}
EM_UT = "7eea3edcaed734bea9cbfc24409ed989"


def get(url, headers=UA, params=None, timeout=12, decode="utf-8"):
    r = requests.get(url, headers=headers, params=params, timeout=timeout)
    r.raise_for_status()
    if decode == "gbk":
        return r.content.decode("gbk", errors="ignore")
    return r.text


def sh_code(code):
    c = str(code).zfill(6)
    if c[0] in "569":
        return "sh" + c
    return "sz" + c


def tencent_quotes(codes, literal=False):
    """腾讯批量行情（并发分批），返回 {代码: dict}；literal=True 时代码已含 sh/sz 前缀"""
    out = {}
    batches = [codes[i:i + 60] for i in range(0, len(codes), 60)]

    def fetch(batch):
        q = ",".join(c if literal else sh_code(c) for c in batch)
        for attempt in range(3):
            try:
                txt = get("https://qt.gtimg.cn/q=" + q, headers=UA, timeout=15, decode="gbk")
                if txt.count('="') >= max(1, len(batch) // 3):
                    return txt
            except Exception as e:
                print(f"[warn] 行情批次 {batch[0]} 第{attempt + 1}次失败: {e}", file=sys.stderr)
            time.sleep(0.8 * (attempt + 1))
        return ""

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        texts = list(ex.map(fetch, batches))

    for txt in texts:
        for line in txt.split(";"):
            m = re.search(r'v_([a-z]{2}\d{6})="([^"]+)"', line)
            if not m:
                continue
            f = m.group(2).split("~")
            if len(f) < 50:
                continue
            try:
                out[m.group(1) if literal else m.group(1)[2:]] = {
                    "name": f[1], "code": f[2], "price": float(f[3]), "prev_close": float(f[4]),
                    "open": float(f[5]), "volume_lots": float(f[6]),
                    "time": f[30], "change": float(f[31]), "pct": float(f[32]),
                    "high": float(f[33]), "low": float(f[34]),
                    "amount_wan": float(f[37]), "turnover": float(f[38]),
                    "pe": float(f[39]) if f[39] else 0.0, "amplitude": float(f[43]) if f[43] else 0.0,
                    "float_mv": float(f[44]) if f[44] else 0.0, "total_mv": float(f[45]) if f[45] else 0.0,
                    "pb": float(f[46]) if f[46] else 0.0,
                    "limit_up": float(f[47]) if f[47] else 0.0, "limit_down": float(f[48]) if f[48] else 0.0,
                    "vol_ratio": float(f[49]) if f[49] else 0.0, "avg_price": float(f[51]) if f[51] else 0.0,
                }
            except (ValueError, IndexError):
                continue
    return out


def em_pool(api, date, sort="fbt:asc", pagesize=500, stable=True):
    """请求涨停池；东财接口偶发缓存抖动，默认重试至 tc 连续一致或取众数"""
    results = []
    tries = 3 if stable else 1
    for i in range(tries):
        txt = get("https://push2ex.eastmoney.com/" + api, headers=EM_UA, params={
            "ut": EM_UT, "dpt": "wz.ztzt", "Pageindex": 0, "pagesize": pagesize,
            "sort": sort, "date": date,
        }, timeout=15)
        d = json.loads(txt).get("data") or {}
        r = {"tc": d.get("tc", 0), "qdate": d.get("qdate"), "pool": d.get("pool") or []}
        results.append(r)
        if not stable:
            break
        if i > 0 and results[-1]["tc"] == results[-2]["tc"] and results[-1]["tc"] > 0:
            break
        time.sleep(0.5)
    if len(results) > 1:
        from collections import Counter
        tc_counts = Counter(r["tc"] for r in results)
        best_tc, _ = tc_counts.most_common(1)[0]
        for r in reversed(results):
            if r["tc"] == best_tc and r["pool"]:
                return r
    return results[-1]


def all_a_codes():
    """沪深A股代码（带市场前缀），用于全市场涨跌家数统计"""
    codes = []
    codes += [f"sh{n:06d}" for n in range(600000, 604000)]
    codes += [f"sh{n:06d}" for n in range(605000, 606000)]
    codes += [f"sh{n:06d}" for n in range(688000, 689000)]
    codes += [f"sh{n:06d}" for n in range(689000, 689010)]
    codes += [f"sz{n:06d}" for n in range(1, 4000)]
    codes += [f"sz{n:06d}" for n in range(300000, 302000)]
    return codes


def bj_codes():
    """北交所代码清单：优先读缓存文件；无缓存时枚举代码段探测并写缓存"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bj_codes.json")
    if os.path.exists(path):
        try:
            cached = json.load(open(path, encoding="utf-8"))
            if cached:
                return cached
        except Exception:
            pass
    codes = []
    codes += [f"bj{n:06d}" for n in range(430000, 431000)]
    codes += [f"bj{n:06d}" for n in range(830000, 840000)]
    codes += [f"bj{n:06d}" for n in range(870000, 880000)]
    codes += [f"bj{n:06d}" for n in range(920000, 921000)]
    q = tencent_quotes(codes, literal=True)
    valid = sorted(c for c, v in q.items() if v.get("name") and v["name"] not in ("", "-"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(valid, f, ensure_ascii=False)
    return valid


def sina_kline(code, datalen=180):
    symbol = code if code.startswith(("sh", "sz")) else sh_code(code)
    txt = get("https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20t=/CN_MarketDataService.getKLineData",
              headers=SINA_UA, params={"symbol": symbol, "scale": 240, "ma": "no", "datalen": datalen}, timeout=15)
    m = re.search(r"\((\[.*\])\)", txt, re.S)
    if not m:
        return []
    bars = json.loads(m.group(1))
    for b in bars:
        for k in ("open", "high", "low", "close", "volume"):
            b[k] = float(b[k])
    return bars


def sina_moneyflow(code):
    for attempt in range(3):
        try:
            txt = get("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssi_ssfx_flzjtj",
                      headers=SINA_UA, params={"daima": sh_code(code)}, timeout=12)
            d = json.loads(txt)
            # r0 超大单、r1 大单、r2 中单、r3 小单；主力 = r0 + r1 净额
            r0 = float(d.get("r0", 0)) / 10000.0  # 万元
            r1 = float(d.get("r1", 0)) / 10000.0
            return {"super_large_net_wan": round(r0, 2), "large_net_wan": round(r1, 2),
                    "main_net_wan": round(r0 + r1, 2),
                    "net_wan": round(float(d.get("netamount", 0)) / 10000.0, 2), "raw": d}
        except Exception as e:
            print(f"[warn] 资金流重试 {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(1.5)
    return {"main_net_wan": None, "error": "资金流接口暂不可用"}


def prev_trading_day(date_str):
    """用新浪指数日线取最近的前一交易日（自动跳过周末与法定节假日）"""
    bars = sina_kline("sh000001", 10)
    days = [b["day"].replace("-", "") for b in bars if b["day"].replace("-", "") < date_str]
    if days:
        return days[-1]
    d = dt.datetime.strptime(date_str, "%Y%m%d").date()
    while True:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            return d.strftime("%Y%m%d")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=dt.datetime.now().strftime("%Y%m%d"))
    ap.add_argument("--prev-date", default=None)
    ap.add_argument("--stock", default=None, help="第三步个股代码")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    date = args.date
    prev = args.prev_date or prev_trading_day(date)

    result = {"date": date, "prev_date": prev, "indices": {}, "pools": {}, "market": {}, "stock": {}}

    # 1. 指数（指数代码需显式带市场前缀，不可与个股 000001 平安银行混淆）
    idx = tencent_quotes(["sh000001", "sz399001", "sz399006"], literal=True)
    result["indices"] = {
        "sh": idx.get("sh000001"), "sz": idx.get("sz399001"), "cyb": idx.get("sz399006"),
        "sh_amount_yi": round(idx["sh000001"]["amount_wan"] / 10000, 2) if "sh000001" in idx else None,
        "sz_amount_yi": round(idx["sz399001"]["amount_wan"] / 10000, 2) if "sz399001" in idx else None,
    }
    if result["indices"]["sh_amount_yi"] and result["indices"]["sz_amount_yi"]:
        result["indices"]["total_amount_yi"] = round(
            result["indices"]["sh_amount_yi"] + result["indices"]["sz_amount_yi"], 2)

    # 两市成交额历史缓存（跨交易日计算放量/缩量）
    hist_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "amount_history.json")
    try:
        hist = json.load(open(hist_path, encoding="utf-8")) if os.path.exists(hist_path) else {}
    except Exception:
        hist = {}
    priors = sorted(k for k in hist.keys() if k < date)
    if priors:
        prev_amt = hist[priors[-1]]
        result["indices"]["prev_amount_yi"] = prev_amt
        result["indices"]["amount_change_yi"] = round(result["indices"]["total_amount_yi"] - prev_amt, 2)
    if result["indices"].get("total_amount_yi"):
        hist[date] = result["indices"]["total_amount_yi"]
        with open(hist_path, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=2)

    # 2. 涨停/跌停/炸板池
    zt = em_pool("getTopicZTPool", date, "fbt:asc")
    dt_pool = em_pool("getTopicDTPool", date, "zdp:asc")
    zb = em_pool("getTopicZBPool", date, "fbt:asc")
    result["pools"] = {"zt": zt, "dt": dt_pool, "zb": zb}

    # 3. 全市场涨跌家数、大面股（沪深A股口径，含科创板/创业板，不含北交所）
    all_q = tencent_quotes(all_a_codes(), literal=True)
    active = [v for v in all_q.values() if v["volume_lots"] > 0]
    # 涨跌家数按价格涨跌额符号判定（与通达信一致：避免 ±0.004% 级涨跌幅四舍五入到 0.00 被误记为平盘）
    up = sum(1 for v in active if v["change"] > 0)
    down = sum(1 for v in active if v["change"] < 0)
    flat = sum(1 for v in active if v["change"] == 0)
    big_loss = [v for v in active if v["pct"] < -7]
    result["market"] = {
        "active_count": len(active), "up": up, "down": down, "flat": flat,
        "scope": "沪深A股（含科创板、创业板，不含北交所）",
        "down_ratio_pct": round(down / len(active) * 100, 2) if active else None,
        "big_loss_count": len(big_loss),
        "big_loss_sample": [{"code": v["code"], "name": v["name"], "pct": v["pct"]} for v in big_loss[:10]],
        "bj_limit_up": sum(1 for v in active if v["code"].startswith(("43", "83", "87", "92")) and v["pct"] >= 29.5),
        "bj_limit_down": sum(1 for v in active if v["code"].startswith(("43", "83", "87", "92")) and v["pct"] <= -29.5),
    }

    # 4. 昨日涨停今日表现与连板晋级率
    yzt = em_pool("getTopicZTPool", prev, "fbt:asc")
    zt_today_codes = {x["c"] for x in zt["pool"]}
    y_pool = yzt["pool"]
    y_codes = [x["c"] for x in y_pool]
    y_q = tencent_quotes(y_codes)
    y_pcts = [y_q[c]["pct"] for c in y_codes if c in y_q and y_q[c]["volume_lots"] > 0]
    promoted = [c for c in y_codes if c in zt_today_codes]
    y_first = [x["c"] for x in y_pool if x.get("lbc", 1) == 1]
    first_promoted = [c for c in y_first if c in zt_today_codes]
    result["market"].update({
        "prev_zt_count": len(y_pool),
        "prev_zt_sample_n": len(y_pcts),
        "prev_zt_sample_degraded": len(y_pcts) < len(y_codes),
        "prev_zt_today_avg_pct": round(sum(y_pcts) / len(y_pcts), 2) if y_pcts else None,
        "promoted_count": len(promoted),
        "promotion_rate_pct": round(len(promoted) / len(y_pool) * 100, 2) if y_pool else None,
        "prev_first_count": len(y_first), "first_promoted_count": len(first_promoted),
        "first_promotion_rate_pct": round(len(first_promoted) / len(y_first) * 100, 2) if y_first else None,
    })

    # 5. 板块梯队
    from collections import defaultdict, Counter
    by_bk = defaultdict(list)
    for x in zt["pool"]:
        by_bk[x.get("hybk", "未知")].append(x)
    bk_list = []
    for bk, items in sorted(by_bk.items(), key=lambda kv: -len(kv[1])):
        lbs = sorted({it.get("lbc", 1) for it in items})
        bk_list.append({
            "sector": bk, "count": len(items),
            "level_set": lbs,
            "ladder": "好" if len(lbs) >= 3 else ("一般" if len(lbs) == 2 else "差"),
            "leaders": [it["n"] for it in sorted(items, key=lambda z: -z.get("lbc", 1))[:3]],
        })
    result["sectors"] = bk_list
    result["market"]["max_board"] = max((x.get("lbc", 1) for x in zt["pool"]), default=0)
    result["market"]["max_board_stocks"] = [x["n"] for x in zt["pool"]
                                             if x.get("lbc", 1) == result["market"]["max_board"]]
    result["market"]["lianban_count"] = sum(1 for x in zt["pool"] if x.get("lbc", 1) >= 2)
    result["market"]["zha_rate_pct"] = round(zb["tc"] / (zt["tc"] + zb["tc"]) * 100, 2) if (zt["tc"] + zb["tc"]) else None

    # 6. 个股详情
    if args.stock:
        code = str(args.stock).zfill(6)
        q = tencent_quotes([code]).get(code)
        zt_item = next((x for x in zt["pool"] if x["c"] == code), None)
        kline = sina_kline(code, 180)
        mf = sina_moneyflow(code)
        result["stock"] = {
            "code": code, "quote": q, "zt_pool": zt_item, "kline_180": kline, "moneyflow": mf,
        }

    out = args.output or f"/workspace/zt_analysis/market_{date}.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "date": date,
        "indices": {k: v for k, v in result["indices"].items() if k in ("sh_amount_yi", "sz_amount_yi", "total_amount_yi")},
        "zt": zt["tc"], "dt": dt_pool["tc"], "zb": zb["tc"],
        "market": {k: v for k, v in result["market"].items() if k != "big_loss_sample"},
        "top_sectors": bk_list[:5],
        "output": out,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
