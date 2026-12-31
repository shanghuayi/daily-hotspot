#!/usr/bin/env python3
"""Resilient free portal hot-topic collector (no API key required).

Primary + fallback sources per portal, retry with backoff, rotating User-Agent,
per-source isolation, URL normalization, local snapshot degradation.
Output schema stays compatible with raw_hotspots.json used by downstream scripts.
"""

import argparse
import html
import json
import random
import re
import ssl
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
]
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

SCALE = {"新浪": 8_000_000, "网易": 8_000_000, "百度": 10_000_000, "头条": 10_000_000}
PLAT_CODE = {"新浪": 1, "网易": 2, "百度": 25, "头条": 11}
SEARCH_BASE = {
    "新浪": "https://search.sina.com.cn/?q=",
    "网易": "https://www.163.com/search?keyword=",
    "百度": "https://www.baidu.com/s?wd=",
    "头条": "https://www.toutiao.com/search/?keyword=",
}
NOISE_KEYWORDS = ("足彩", "竞彩", "开奖", "投注策略", "盈亏指数", "冷热指数", "大势：")


def fetch_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(UA_POOL),
        "Accept": "text/html,application/json,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.baidu.com/",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as resp:
        raw = resp.read()
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def clean_title(text: str) -> str:
    text = html.unescape(str(text or ""))
    return re.sub(r"\s+", " ", text).strip().replace(" ", "")


def clean_url(url: str, title: str, plat: str) -> tuple:
    """Return (safe_http_url, is_fallback). Missing/invalid URLs fall back to site search."""
    url = html.unescape(str(url or "")).strip().replace(" ", "%20")
    if url.startswith("http://") or url.startswith("https://"):
        return url, False
    return SEARCH_BASE.get(plat, "https://www.baidu.com/s?wd=") + urllib.parse.quote(title), True


def make_item(title, url, plat, raw_hot, rank, first_time, latest_time, window,
              estimated=False, desc="", window_precise=False, pub_time=""):
    safe_url, fallback = clean_url(url, title, plat)
    return {
        "title": title,
        "platName": plat,
        "url": safe_url,
        "url_fallback": fallback,
        "maxHotScore": int(raw_hot),
        "rawHotScore": int(raw_hot),
        "heat_estimated": estimated,
        "maxPosition": int(rank),
        "topOfTheDayTime": "24" if "小时" in window or "全天" in window else "0",
        "firstRankTime": first_time,
        "latestRankDate": latest_time,
        "window": window,
        "desc": desc,
        "window_precise": window_precise,
        "pub_time": pub_time or first_time,
    }


def estimated_hot(rank: int, total: int) -> int:
    """Fallback heat score when a source has no numeric heat value."""
    return max(1000, int(1_000_000 * max(0.25, 1.0 - (rank - 1) / max(50, total))))


# ---------- 新浪：主=按日点击榜，备=滚动新闻按昨日过滤 ----------

def fetch_sina_day(day: datetime) -> list:
    day_str = day.strftime("%Y%m%d")
    url = ("https://top.news.sina.com.cn/ws/GetTopDataList.php"
           f"?top_type=day&top_cat=www_www_all_suda_suda&top_time={day_str}"
           "&top_show_num=100&top_order=DESC&js_var=all_1_data01")
    text = fetch_text(url)
    obj = json.loads(text[text.find("{"):].rstrip().rstrip(";"))
    items = []
    for rank, it in enumerate(obj.get("data", []), 1):
        title = clean_title(it.get("title"))
        raw_hot = int(str(it.get("top_num", "0")).replace(",", "").strip() or 0)
        if not title or raw_hot <= 0 or title.startswith("[新浪彩票]") or any(k in title for k in NOISE_KEYWORDS):
            continue
        items.append(make_item(
            title, it.get("url", ""), "新浪", raw_hot, rank,
            f"{day.strftime('%Y-%m-%d')} 00:00:00", f"{day.strftime('%Y-%m-%d')} 23:59:59",
            "昨日全天点击排行", desc=str(it.get("media", ""))))
    return items


def fetch_sina_roll(day: datetime) -> list:
    items, seen = [], set()
    for page in range(1, 4):
        url = f"https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2509&k=&num=50&page={page}"
        data = json.loads(fetch_text(url))
        for it in data.get("result", {}).get("data", []):
            title = clean_title(it.get("title"))
            ctime = int(it.get("ctime", "0") or 0)
            pub = datetime.fromtimestamp(ctime)
            if title and title not in seen and pub.strftime("%Y-%m-%d") == day.strftime("%Y-%m-%d"):
                seen.add(title)
                items.append(make_item(
                    title, it.get("url", ""), "新浪", 0, len(items) + 1,
                    pub.strftime("%Y-%m-%d %H:%M:%S"), pub.strftime("%Y-%m-%d %H:%M:%S"),
                    "昨日全天滚动新闻", estimated=True, desc=str(it.get("media_name", ""))))
        time.sleep(0.3)
    return items


def fetch_sina_roll_window(start: datetime, end: datetime, max_pages: int = 16) -> list:
    """按 ctime 严格过滤最近 N 小时滚动新闻（小时级精度）。"""
    items, seen = [], set()
    for page in range(1, max_pages + 1):
        url = f"https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2509&k=&num=50&page={page}"
        data = json.loads(fetch_text(url))
        batch = data.get("result", {}).get("data", [])
        if not batch:
            break
        oldest = None
        for it in batch:
            title = clean_title(it.get("title"))
            ctime = int(it.get("ctime", "0") or 0)
            pub = datetime.fromtimestamp(ctime)
            oldest = pub if oldest is None else min(oldest, pub)
            if not title or title in seen or not (start <= pub <= end):
                continue
            seen.add(title)
            pub_str = pub.strftime("%Y-%m-%d %H:%M:%S")
            items.append(make_item(
                title, it.get("url", ""), "新浪", estimated_hot(len(items) + 1, 50), len(items) + 1,
                pub_str, pub_str, f"近{int((end - start).total_seconds() // 3600)}小时滚动新闻",
                estimated=True, desc=str(it.get("media_name", "")),
                window_precise=True, pub_time=pub_str))
        if oldest and oldest < start:
            break
        time.sleep(0.25)
    return items


def fetch_sina_days(start: datetime, end: datetime) -> list:
    """跨自然日点击榜兜底（自然日粒度，未标记小时级精度）。"""
    days = sorted({start.date(), end.date()})
    items, seen = [], set()
    for day in days:
        for it in fetch_sina_day(datetime.combine(day, datetime.min.time())):
            if it["title"] not in seen:
                seen.add(it["title"])
                it["window"] = "近24小时跨日点击榜（自然日粒度）"
                it["window_precise"] = False
                it["pub_time"] = it["firstRankTime"]
                items.append(it)
    return items


# ---------- 网易：主=24小时点击榜，备=首页要闻 ----------

def fetch_netease_24h() -> list:
    text = fetch_text("https://news.163.com/rank/")
    start = text.find('<div class="tabContents active">')
    if start < 0:
        start = text.find("24小时点击排行")
    end = text.find("</table>", start) if start >= 0 else -1
    block = text[start:end] if start >= 0 and end > start else ""
    rows = re.findall(
        r'<tr>\s*<td[^>]*><span>(\d+)</span><a[^>]+href="([^"]+)"[^>]*>([^<]+)</a></td>'
        r'\s*<td[^>]*>(\d+)</td>', block, re.S)
    now = datetime.now()
    items = []
    for rank, url, title, raw_hot in rows:
        items.append(make_item(
            clean_title(title), url, "网易", int(raw_hot), int(rank),
            (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"),
            now.strftime("%Y-%m-%d %H:%M:%S"), "近24小时点击排行"))
    return items


def fetch_netease_home() -> list:
    text = fetch_text("https://news.163.com/")
    links = re.findall(
        r'<a[^>]+href="(https?://[^"]*163\.com/(?:dy/article|article)/[^"]+\.html)"[^>]*>([^<]{8,80})</a>',
        text)
    seen, items = set(), []
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for url, title in links:
        t = clean_title(title)
        if not t or t in seen:
            continue
        seen.add(t)
        items.append(make_item(
            t, url, "网易", 0, len(items) + 1, now_str, now_str,
            "近24小时首页要闻", estimated=True))
        if len(items) >= 50:
            break
    return items


# ---------- 百度：主=PC热搜页(s-data)，备=wise JSON 接口 ----------

def fetch_baidu_pc() -> list:
    text = fetch_text("https://top.baidu.com/board?tab=realtime")
    match = re.search(r"<!--s-data:(.*?)-->", text, re.S)
    if not match:
        raise ValueError("baidu s-data not found")
    data = json.loads(match.group(1))
    cards = data.get("data", {}).get("cards", [])
    if not cards:
        raise ValueError("baidu cards empty")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    items = []
    for rank, it in enumerate(cards[0].get("content", []), 1):
        title = clean_title(it.get("word") or it.get("query"))
        raw_hot = int(str(it.get("hotScore", "0")).strip() or 0)
        if not title or raw_hot <= 0:
            continue
        items.append(make_item(
            title, it.get("url") or it.get("rawUrl") or "", "百度", raw_hot, rank,
            now_str, now_str, "实时热搜榜", desc=clean_title(it.get("desc", ""))[:400]))
    return items


def fetch_baidu_wise() -> list:
    text = fetch_text("https://top.baidu.com/api/board?platform=wise&tab=realtime")
    data = json.loads(text)
    lst = data.get("data", {}).get("cards", [{}])[0].get("content", [{}])[0].get("content", [])
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    items = []
    for rank, it in enumerate(lst, 1):
        title = clean_title(it.get("word") or it.get("query"))
        if not title:
            continue
        items.append(make_item(
            title, it.get("url", ""), "百度", 0, rank, now_str, now_str,
            "实时热搜榜（备份）", estimated=True))
    return items


# ---------- 头条：实时热榜 ----------

def fetch_toutiao() -> list:
    data = json.loads(fetch_text("https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"))
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    items = []
    for rank, it in enumerate(data.get("data", []), 1):
        title = clean_title(it.get("Title"))
        raw_hot = int(str(it.get("HotValue", "0")).strip() or 0)
        if not title or raw_hot <= 0:
            continue
        items.append(make_item(
            title, it.get("Url", ""), "头条", raw_hot, rank, now_str, now_str, "实时热榜"))
    return items


def with_retry(label: str, fn, attempts: int = 2):
    last_err = ""
    for i in range(1, attempts + 1):
        try:
            items = fn()
            if not items:
                raise ValueError("empty result")
            return items, i, ""
        except Exception as e:
            last_err = f"{type(e).__name__}: {str(e)[:90]}"
            if i < attempts:
                time.sleep(1.2 * i + random.random() * 0.4)
    return [], attempts, last_err


def normalize(items: list) -> list:
    tops = {}
    for it in items:
        if not it.get("heat_estimated"):
            plat = it["platName"]
            tops[plat] = max(tops.get(plat, 0), it["maxHotScore"])
    for idx, it in enumerate(items, 1):
        plat = it["platName"]
        if it.get("heat_estimated"):
            est = it["maxHotScore"] or estimated_hot(it.get("maxPosition", 1), 50)
            norm = int(SCALE.get(plat, 8_000_000) * est / 1_000_000)
        else:
            top = tops.get(plat, 1) or 1
            norm = int(SCALE.get(plat, 8_000_000) * it["maxHotScore"] / top)
        it["hotId"] = f"FREE{idx:05d}"
        it["plat"] = PLAT_CODE.get(plat, 0)
        it["source_keyword"] = ""
        it["normalizedHotScore"] = norm
        it["maxHotScore"] = norm
    return items


def main():
    parser = argparse.ArgumentParser(description="Resilient free portal hot-topic collector")
    parser.add_argument("--date", default=None, help="目标日期 YYYY-MM-DD（历史日榜模式，默认昨日）")
    parser.add_argument("--slot", choices=["morning", "evening"], default=None,
                        help="时段槽位：morning=07:00 早报 / evening=20:00 晚报；指定后启用最近24小时滚动窗口")
    parser.add_argument("--anchor", default=None,
                        help="滚动窗口右端点 YYYY-MM-DD HH:MM:SS（北京时间），默认当日 07:00/20:00")
    parser.add_argument("--window-hours", type=int, default=24, help="滚动窗口小时数，默认 24")
    parser.add_argument("--output", default=None, help="输出 raw_hotspots.json 路径")
    parser.add_argument("--cache", default=None, help="最近一次成功快照路径")
    parser.add_argument("--min-items", type=int, default=20, help="有效条目下限，低于则触发降级")
    parser.add_argument("--max-cache-age", type=int, default=48, help="缓存快照最长可用小时数")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    rolling = bool(args.slot or args.anchor)
    slot = args.slot
    if rolling:
        if args.anchor:
            anchor = datetime.strptime(args.anchor, "%Y-%m-%d %H:%M:%S")
            slot = slot or ("morning" if anchor.hour < 12 else "evening")
        else:
            slot = slot or "morning"
            anchor = datetime.now().replace(
                hour=7 if slot == "morning" else 20, minute=0, second=0, microsecond=0)
        start = anchor - timedelta(hours=args.window_hours)
        end = anchor
        start_str, end_str = start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
        cache_path = Path(args.cache) if args.cache else root / "cache" / f"last_good_raw_{slot}.json"
        groups = [
            ("新浪", ("滚动新闻(小时级)", lambda: fetch_sina_roll_window(start, end)),
             ("跨日点击榜", lambda: fetch_sina_days(start, end))),
            ("网易", ("24小时点击榜", fetch_netease_24h), ("首页要闻", fetch_netease_home)),
            ("百度", ("PC热搜页", fetch_baidu_pc), ("wise接口", fetch_baidu_wise)),
            ("头条", ("实时热榜", fetch_toutiao), None),
        ]
        query_range = {
            "type": "rolling_24h",
            "slot": slot,
            "window_hours": args.window_hours,
            "start": start_str,
            "end": end_str,
            "anchor": end.strftime("%Y-%m-%d %H:%M:%S"),
            "note": ("新浪滚动新闻按 ctime 精确过滤近24小时；新浪跨日点击榜为自然日粒度兜底；"
                     "网易24小时点击榜、百度与头条实时热榜为抓取时刻快照，由去重闸门控制与上一时段重叠"),
        }
    else:
        target = datetime.strptime(args.date, "%Y-%m-%d") if args.date else (datetime.now() - timedelta(days=1))
        start_str = target.strftime("%Y-%m-%d 00:00:00")
        end_str = (target + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
        cache_path = Path(args.cache) if args.cache else root / "cache" / "last_good_raw.json"
        groups = [
            ("新浪", ("按日点击榜", lambda: fetch_sina_day(target)), ("滚动新闻", lambda: fetch_sina_roll(target))),
            ("网易", ("24小时点击榜", fetch_netease_24h), ("首页要闻", fetch_netease_home)),
            ("百度", ("PC热搜页", fetch_baidu_pc), ("wise接口", fetch_baidu_wise)),
            ("头条", ("实时热榜", fetch_toutiao), None),
        ]
        query_range = {
            "type": "historical",
            "start_date": start_str,
            "end_date": end_str,
            "note": "新浪按日榜精确覆盖昨日全天；网易近24小时点击榜、百度与头条实时热榜为今晨抓取时的近24小时/实时热度",
        }

    all_items, status, degraded = [], {}, []
    for plat, primary, fallback in groups:
        items, tries, err = with_retry(f"{plat}/{primary[0]}", primary[1])
        label = f"{primary[0]}"
        if items:
            status[plat] = f"primary ok ({len(items)}, {tries}次)"
        elif fallback:
            time.sleep(0.3)
            items, ftries, ferr = with_retry(f"{plat}/{fallback[0]}", fallback[1])
            label = fallback[0]
            status[plat] = (f"fallback ok ({len(items)}, {ftries}次)"
                            if items else f"FAILED: primary[{err}] / fallback[{ferr}]")
            if items:
                degraded.append(f"{plat}主源失效，已切换{fallback[0]}")
        else:
            status[plat] = f"FAILED: {err}"
        if items:
            all_items.extend(items)

    if rolling and not any(it.get("window_precise") for it in all_items):
        degraded.append("无小时级精确时间源，窗口为实时快照近似，时效性下降")

    used_cache = False
    if len(all_items) < args.min_items:
        status["_aggregate"] = f"仅采集 {len(all_items)} 条，低于下限 {args.min_items}，尝试本地快照降级"
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                ts = datetime.strptime(cached["stat_time"], "%Y-%m-%d %H:%M:%S")
                age_h = (datetime.now() - ts).total_seconds() / 3600
                fresh_enough = (not rolling) or (ts >= start)
                if fresh_enough and age_h <= args.max_cache_age and cached.get("hotspots"):
                    all_items = cached["hotspots"]
                    used_cache = True
                    degraded.append(f"全部在线源不可用，使用 {age_h:.1f} 小时前的本地快照")
                    status["_aggregate"] = f"cache degraded ({len(all_items)} items, {age_h:.1f}h old)"
                elif rolling and not fresh_enough:
                    status["_aggregate"] += "; 本地快照早于当前24小时窗口起点，拒绝降级以避免跨时段重复"
            except Exception as e:
                status["_aggregate"] += f"; 快照读取失败: {e}"

    result = {
        "status": "success" if len(all_items) >= args.min_items else "error",
        "stat_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "free_web_portals_resilient",
        "query_range": query_range,
        "source_status": status,
        "degraded": degraded,
        "used_cache": used_cache,
        "normalization": "各平台原始热度按源内榜首归一化：新浪/网易→800万，百度/头条→1000万；无热度值的备份源按排名估算并标记 heat_estimated",
        "total_count": len(all_items),
        "hotspots": all_items,
    }

    if result["status"] == "success" and not used_cache:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"OK: {out} ({len(all_items)} items) | degraded={degraded} | status={status}")
    else:
        print(text)


if __name__ == "__main__":
    main()
