#!/usr/bin/env python3
"""48-hour cross-edition deduplication for morning/evening hotspot editions.

Checks candidate items against titles published in the last N hours (default 48),
reading from (1) local fingerprint store, (2) local dated landing pages / article_data,
and (3) remote GitHub Pages landing pages via the public contents API.

Usage:
  python scripts/dedup_hotspots.py --candidate output/2026-12-31-pm/candidates.json \
      --raw output/2026-12-31-pm/raw_hotspots.json \
      --output output/2026-12-31-pm/dedup_report.json

  # After final article_data.json is written, record published fingerprints:
  python scripts/dedup_hotspots.py --record output/2026-12-31-pm/article_data.json \
      --slot evening
"""
import argparse
import base64
import html
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

STOPWORDS = {
    "回应", "官方", "通报", "消息", "疑似", "网传", "最新", "媒体", "记者", "如何",
    "为什么", "是什么", "怎么回事", "曝光", "发声", "表示", "称", "的", "了", "后",
    "被", "与", "和", "在", "将", "为", "对", "有", "这", "那", "个", "们", "人",
    "一", "二", "三", "上", "下", "中", "不", "没", "已", "正", "该", "其", "今",
    "昨", "日", "年", "月", "视频", "现场", "情况", "说明", "事件", "相关", "引发",
    "关注", "热议", "热搜", "网友", "回应称", "全网", "新闻", "热点",
}
SLOTS = ("", "-am", "-pm")
DATE_SLOT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(-am|-pm)?$")


def norm_title(text: str) -> str:
    text = html.unescape(str(text or ""))
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text).lower()


def core_tokens(title: str) -> set:
    clean = norm_title(title)
    tokens = set()
    for n in (2, 3, 4):
        for i in range(len(clean) - n + 1):
            tok = clean[i:i + n]
            if re.fullmatch(r"\d{1,4}年?", tok):
                continue  # 年份/纯数字不单独作为主题重合依据，避免误报
            if tok not in STOPWORDS and not any(sw in tok for sw in ("回应", "通报", "网传", "疑似")):
                tokens.add(tok)
    long_tokens = {t for t in tokens if len(t) >= 3}
    return long_tokens if long_tokens else tokens


def anchors(title: str) -> set:
    """Numeric/entity anchors such as 200万元, 814公里, 2027年, 5个最."""
    return set(re.findall(r"\d+(?:\.\d+)?(?:年|月|日|时|万|亿|元|美元|公里|米|架|人|家|起|次|个|%)", str(title or "")))


def topic_id(url: str) -> str:
    m = re.search(r"topic_id=(\d+)", str(url or ""))
    return m.group(1) if m else ""


def parse_time(text: str):
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(text or "").strip(), fmt)
        except ValueError:
            continue
    return None


def compare(candidate: dict, history: list) -> dict:
    """Return best match with score and decision: duplicate / review / keep."""
    ct = core_tokens(candidate.get("title", ""))
    ca = anchors(candidate.get("title", ""))
    cu = str(candidate.get("url", "") or "")
    c_tid = topic_id(cu)
    best = {"decision": "keep", "score": 0.0, "reason": "", "matched_title": "", "matched_at": ""}
    for h in history:
        ht = core_tokens(h.get("title", ""))
        ha = anchors(h.get("title", ""))
        hu = str(h.get("url", "") or "")
        h_tid = topic_id(hu)
        score, reason = 0.0, ""
        if cu and cu == hu:
            score, reason = 1.0, "URL完全一致"
        elif c_tid and c_tid == h_tid:
            score, reason = 1.0, "同一话题topic_id"
        else:
            inter = ct & ht
            union = ct | ht
            jac = len(inter) / len(union) if union else 0.0
            shared_anchor = len(ca & ha)
            max_tok = max((len(t) for t in inter), default=0)
            score = round(jac + 0.08 * min(shared_anchor, 2), 3)
            if jac >= 0.35 or (len(inter) >= 2 and max_tok >= 3 and jac >= 0.20) or (shared_anchor >= 2 and len(inter) >= 2):
                reason = "标题核心语义高度重合"
            elif jac >= 0.18 or (len(inter) >= 1 and max_tok >= 4) or (shared_anchor >= 1 and jac >= 0.10):
                reason = "标题/锚点存在重合，需人工复核"
        decision = "keep"
        if reason == "标题核心语义高度重合" or score >= 1.0:
            decision = "duplicate"
        elif reason:
            decision = "review"
        if decision == "duplicate":
            if best["decision"] != "duplicate" or score > best["score"]:
                best = {"decision": "duplicate", "score": score, "reason": reason,
                        "matched_title": h.get("title", ""), "matched_at": h.get("published_at", "")}
            if score >= 1.0:
                break
        elif decision == "review" and best["decision"] == "keep":
            best = {"decision": "review", "score": score, "reason": reason,
                    "matched_title": h.get("title", ""), "matched_at": h.get("published_at", "")}
    return best


def extract_titles_from_html(text: str) -> list:
    """Extract item titles from render_links_page output (<ol><li>...<a>TITLE</a>)."""
    m = re.search(r"<ol>(.*?)</ol>", text, re.S)
    if not m:
        return []
    return [html.unescape(t).strip() for t in re.findall(r"<a[^>]*>(.*?)</a>", m.group(1), re.S)]


def github_get(path: str, owner: str, repo: str, branch: str, token: str = ""):
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={branch}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "daily-hotspot-dedup/2.1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
            obj = json.loads(r.read().decode("utf-8", "ignore"))
        if obj.get("encoding") == "base64":
            return base64.b64decode(obj.get("content", "")).decode("utf-8", "ignore")
        return None
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError):
        return None


def github_put(path: str, content: bytes, owner: str, repo: str, branch: str, token: str, message: str):
    """Put a file into the repo via Contents API; credential only in header, never logged."""
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "daily-hotspot-dedup/2.1",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    sha = ""
    try:
        with urllib.request.urlopen(urllib.request.Request(url + f"?ref={branch}", headers=headers), timeout=20) as r:
            sha = json.loads(r.read().decode("utf-8", "ignore")).get("sha", "")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    body = {
        "message": message,
        "content": base64.b64encode(content).decode("ascii"),
        "branch": branch,
    }
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="PUT")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def load_history(root: Path, ref: datetime, hours: int, cfg: dict, token: str = "") -> tuple:
    """Load published titles within the last `hours` from local and remote sources."""
    cutoff = ref - timedelta(hours=hours)
    history, sources = [], []

    # 1) 本地指纹库（首选，含精确发布时间）
    fp_path = root / "config" / "published_fingerprints.json"
    if fp_path.is_file():
        try:
            data = json.loads(fp_path.read_text(encoding="utf-8"))
            recs = data.get("items", []) if isinstance(data, dict) else data
            added = 0
            for r in recs:
                ts = parse_time(r.get("published_at", ""))
                if ts and ts >= cutoff and r.get("title"):
                    history.append(r)
                    added += 1
            if added:
                sources.append(f"local:config/published_fingerprints.json ({added})")
        except Exception:
            pass

    # 2) 本地 article_data.json 与 landing 归档（兼容历史版本、无指纹库时）
    seen_keys = {(norm_title(h.get("title", "")), h.get("published_at", "")) for h in history}
    local_dirs = set()
    for base in (root / "landing", root):
        for p in base.glob("*/index.html"):
            if DATE_SLOT_RE.fullmatch(p.parent.name):
                local_dirs.add(p.parent.name)
    for d in sorted(local_dirs):
        m = DATE_SLOT_RE.fullmatch(d)
        day = parse_time(m.group(1))
        suffix = m.group(2) or ""
        pub = f"{m.group(1)} {'20:00:00' if suffix == '-pm' else '07:00:00'}"
        ts = parse_time(pub)
        if not ts or ts < cutoff:
            continue
        titles = []
        ad = root / "output" / d / "article_data.json"
        if ad.is_file():
            try:
                titles = [i.get("title", "") for i in json.loads(ad.read_text(encoding="utf-8")).get("items", [])]
            except Exception:
                titles = []
        if not titles:
            for base in (root / "landing", root):
                page = base / d / "index.html"
                if page.is_file():
                    try:
                        titles = extract_titles_from_html(page.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                    if titles:
                        break
        added = 0
        for t in titles:
            k = (norm_title(t), pub)
            if t and k not in seen_keys:
                seen_keys.add(k)
                history.append({"title": t, "published_at": pub, "source": f"local:{d}"})
                added += 1
        if added:
            sources.append(f"local:{d} ({added})")

    # 3) 远端 GitHub 归档（跨云端会话的关键基准，公开仓库无需 token）
    owner = cfg.get("github_owner", "shanghuayi")
    repo = cfg.get("github_repo", "daily-hotspot")
    branch = cfg.get("github_branch", "main")
    remote_fp = github_get("config/published_fingerprints.json", owner, repo, branch, token)
    if remote_fp:
        try:
            data = json.loads(remote_fp)
            recs = data.get("items", []) if isinstance(data, dict) else data
            added = 0
            for r in recs:
                ts = parse_time(r.get("published_at", ""))
                k = (norm_title(r.get("title", "")), r.get("published_at", ""))
                if ts and ts >= cutoff and r.get("title") and k not in seen_keys:
                    seen_keys.add(k)
                    history.append(r)
                    added += 1
            if added:
                sources.append(f"remote:config/published_fingerprints.json ({added})")
        except Exception:
            pass
    # 近两天涉及的最多 6 个归档槽位
    remote_days = sorted({(cutoff + timedelta(days=i)).strftime("%Y-%m-%d")
                          for i in range(4)} | {ref.strftime("%Y-%m-%d")})
    for day in remote_days:
        for suffix in SLOTS:
            path = f"{day}{suffix}/index.html"
            pub = f"{day} {'20:00:00' if suffix == '-pm' else '07:00:00'}"
            ts = parse_time(pub)
            if not ts or ts < cutoff:
                continue
            text = github_get(path, owner, repo, branch, token)
            if not text:
                continue
            added = 0
            for t in extract_titles_from_html(text):
                k = (norm_title(t), pub)
                if t and k not in seen_keys:
                    seen_keys.add(k)
                    history.append({"title": t, "published_at": pub, "source": f"remote:{path}"})
                    added += 1
            if added:
                sources.append(f"remote:{path} ({added})")
    return history, sources


def record(article_path: Path, slot: str, root: Path, hours: int = 72):
    data = json.loads(article_path.read_text(encoding="utf-8"))
    fp_path = root / "config" / "published_fingerprints.json"
    try:
        obj = json.loads(fp_path.read_text(encoding="utf-8")) if fp_path.is_file() else {"version": 1, "items": []}
    except Exception:
        obj = {"version": 1, "items": []}
    items = obj.get("items", [])
    now = datetime.now()
    cutoff = now - timedelta(hours=hours)
    title = data.get("main_title", "")
    # 同一批次重复写入时先移除旧记录
    items = [r for r in items if r.get("edition_title") != title]
    published_at = now.strftime("%Y-%m-%d %H:%M:%S")
    for it in data.get("items", []):
        items.append({
            "edition_title": title,
            "slot": slot,
            "published_at": published_at,
            "rank": it.get("rank"),
            "title": it.get("title", ""),
            "url": it.get("url", ""),
            "tokens": sorted(core_tokens(it.get("title", ""))),
        })
    items = [r for r in items if (parse_time(r.get("published_at", "")) or now) >= cutoff]
    obj["version"] = 1
    obj["updated_at"] = published_at
    obj["items"] = items
    fp_path.parent.mkdir(parents=True, exist_ok=True)
    fp_bytes = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    fp_path.write_bytes(fp_bytes)
    print(f"OK: {fp_path} | recorded={len(data.get('items', []))} | retained={len(items)}")

    # 同步指纹库到远端，供后续云端会话（全新沙箱）读取 48h 去重基准
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    cfg = json.loads((root / "cloud_config.json").read_text(encoding="utf-8")) if (root / "cloud_config.json").is_file() else {}
    dedup_cfg = cfg.get("dedup", {})
    repo_env = os.environ.get("GITHUB_REPO", "").strip()
    if repo_env and "/" in repo_env:
        owner, repo = repo_env.split("/", 1)
    else:
        owner = dedup_cfg.get("github_owner", "shanghuayi")
        repo = dedup_cfg.get("github_repo", "daily-hotspot")
    branch = os.environ.get("GITHUB_BRANCH", "main").strip() or "main"
    if token and owner and repo:
        try:
            github_put("config/published_fingerprints.json", fp_bytes, owner, repo, branch, token,
                       f"chore(dedup): update fingerprints for {title} ({slot})")
            print(f"OK: remote fingerprints synced -> {owner}/{repo}:{branch}")
        except Exception as e:
            print(f"WARNING: 远端指纹同步失败（本地已写入）: {type(e).__name__}")
    else:
        print("WARNING: 未注入 GITHUB_TOKEN，指纹仅写入本地；跨会话去重基准依赖远端落地页")


def main():
    ap = argparse.ArgumentParser(description="48h cross-edition deduplication")
    ap.add_argument("--candidate", default=None, help="candidates.json / article_data.json path")
    ap.add_argument("--raw", default=None, help="raw_hotspots.json（可选，用于补充URL映射）")
    ap.add_argument("--output", default=None, help="dedup_report.json 路径")
    ap.add_argument("--hours", type=int, default=48, help="去重回溯小时数，默认 48（最近两天）")
    ap.add_argument("--reference-time", default=None, help="基准时间 YYYY-MM-DD HH:MM:SS，默认当前北京时间")
    ap.add_argument("--slot", choices=["morning", "evening"], default=None, help="slot（--record 时使用）")
    ap.add_argument("--record", default=None, help="把已定稿 article_data.json 写入指纹库")
    ap.add_argument("--github-token", default="", help="可选 GitHub token，提高远端读取限额")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent
    cfg = json.loads((root / "cloud_config.json").read_text(encoding="utf-8"))
    if args.record:
        record(Path(args.record), args.slot or "morning", root)
        return

    if not args.candidate:
        raise SystemExit("--candidate is required unless --record is used")

    ref = parse_time(args.reference_time) if args.reference_time else datetime.now()
    cand = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    items = cand.get("items", [])
    url_map = {}
    if args.raw and Path(args.raw).is_file():
        try:
            raw = json.loads(Path(args.raw).read_text(encoding="utf-8"))
            url_map = {x.get("title"): x.get("url") for x in raw.get("hotspots", [])}
        except Exception:
            pass
    history, sources = load_history(root, ref, args.hours, cfg, args.github_token)
    kept, removed, review = [], [], []
    for it in items:
        c = dict(it)
        if not c.get("url") and c.get("title") in url_map:
            c["url"] = url_map[c["title"]]
        res = compare(c, history)
        if res["decision"] == "duplicate":
            removed.append({"rank": c.get("rank"), "title": c.get("title"),
                            "reason": res["reason"], "score": res["score"],
                            "matched_title": res["matched_title"],
                            "matched_at": res["matched_at"]})
        elif res["decision"] == "review":
            c["dedup_review"] = {"score": res["score"], "matched_title": res["matched_title"]}
            review.append(c)
            kept.append(c)
        else:
            kept.append(c)
    report = {
        "reference_time": ref.strftime("%Y-%m-%d %H:%M:%S"),
        "window_hours": args.hours,
        "history_sources": sources,
        "history_count": len(history),
        "baseline_ok": bool(sources),
        "candidate_count": len(items),
        "kept_count": len(kept),
        "removed_count": len(removed),
        "review_count": len(review),
        "kept": kept,
        "removed": removed,
        "review": [{"rank": c.get("rank"), "title": c.get("title"),
                    "score": c.get("dedup_review", {}).get("score"),
                    "matched_title": c.get("dedup_review", {}).get("matched_title")} for c in review],
    }
    out = Path(args.output) if args.output else Path(args.candidate).with_name("dedup_report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {out} | history={len(history)} | kept={len(kept)} | removed={len(removed)} | review={len(review)}")
    if not sources:
        print("WARNING: 未取得最近48小时历史基准，去重无法保证，须在摘要中提示")


if __name__ == "__main__":
    main()
