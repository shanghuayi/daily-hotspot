#!/usr/bin/env python3
"""Collect verified source excerpts for each TOP10 item so the AI can write 2-3 sentence summaries.

Priority: exact/high-similarity hot-search desc > fetched article body > relevant Bing snippets > related headlines.
Strict core-token matching prevents unrelated stories from being mixed into an item.
"""

import argparse
import html
import json
import random
import re
import ssl
import urllib.parse
import urllib.request
from pathlib import Path

UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
]
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

STOPWORDS = {
    "回应", "官方", "通报", "消息", "疑似", "网传", "最新", "媒体", "记者", "如何", "为什么",
    "是什么", "怎么回事", "曝光", "发声", "表示", "称", "的", "了", "后", "被", "与", "和",
    "在", "将", "为", "对", "有", "这", "那", "个", "们", "人", "一", "二", "三", "上", "下",
    "中", "不", "没", "已", "正", "该", "其", "今", "昨", "日", "年", "月", "视频", "现场",
    "情况", "说明", "事件", "相关", "引发", "关注", "热议", "热搜", "网友", "回应称",
}


def plain(fragment: str) -> str:
    fragment = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", fragment)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", fragment))).strip()


def get_html(url: str, timeout: int = 10) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(UA_POOL),
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    raw = urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX).read()
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def extract_body(page: str) -> str:
    patterns = [
        r'<div[^>]*id=["\']article["\'][^>]*>(.*?)<div[^>]*id=["\']article-bottom',
        r'<div[^>]*id=["\']artibody["\'][^>]*>(.*?)</div>\s*<div',
        r'<div[^>]*class=["\'][^"\']*post_body[^"\']*["\'][^>]*>(.*?)</div>\s*<div',
        r'<article[^>]*>(.*?)</article>',
    ]
    for pat in patterns:
        m = re.search(pat, page, re.S)
        if m:
            txt = plain(m.group(1))
            if len(txt) >= 100:
                return txt[:800]
    paragraphs = [plain(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)]
    paragraphs = [p for p in paragraphs if len(p) >= 25]
    return " ".join(paragraphs)[:800] if paragraphs else ""


def core_tokens(title: str) -> set:
    clean = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", title)
    tokens = set()
    for n in (2, 3, 4):
        for i in range(len(clean) - n + 1):
            tok = clean[i:i + n]
            if tok not in STOPWORDS and not any(sw in tok for sw in ("回应", "通报", "网传", "疑似")):
                tokens.add(tok)
    long_tokens = {t for t in tokens if len(t) >= 3}
    return long_tokens if long_tokens else tokens


def is_same_topic(a: str, b: str, strict: bool = False) -> bool:
    ta, tb = core_tokens(a), core_tokens(b)
    if not ta or not tb:
        return False
    overlap = ta & tb
    if strict:
        return len(overlap) >= 2 and any(len(t) >= 3 for t in overlap)
    return len(overlap) >= 2 and any(len(t) >= 3 for t in overlap)


def related_items(title: str, raw_items: list, limit: int = 6) -> list:
    scored = []
    for it in raw_items:
        rt = it.get("title", "")
        if rt == title:
            continue
        if is_same_topic(title, rt):
            scored.append((len(core_tokens(title) & core_tokens(rt)), it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:limit]]


def relevant_caption(title: str, caption: str) -> bool:
    ta = core_tokens(title)
    tc = core_tokens(caption)
    return bool(ta & tc) and len(ta & tc) >= 2


def fetch_bing_snippet(title: str) -> str:
    url = "https://cn.bing.com/search?q=" + urllib.parse.quote(title)
    page = get_html(url, timeout=10)
    captions = re.findall(r'(?is)<div[^>]*class="[^"]*b_caption[^"]*"[^>]*>(.*?)</div>', page)
    texts = [plain(c) for c in captions]
    texts = [t for t in texts if len(t) >= 25 and relevant_caption(title, t)]
    return " | ".join(texts[:3])[:800]


def main():
    parser = argparse.ArgumentParser(description="Collect verified source excerpts for TOP10 summaries")
    parser.add_argument("--article", required=True, help="article_data.json path")
    parser.add_argument("--raw", required=True, help="raw_hotspots.json path")
    parser.add_argument("--output", default=None, help="excerpts.json path")
    args = parser.parse_args()

    article = json.loads(Path(args.article).read_text(encoding="utf-8"))
    raw = json.loads(Path(args.raw).read_text(encoding="utf-8")).get("hotspots", [])
    out = []
    for item in article["items"]:
        title = item["title"]
        url = item.get("url", "")
        rel = related_items(title, raw)
        source_type, text = "none", ""
        # 1) 仅采用标题相同或高度同主题的 desc，绝不跨事件借用
        desc_candidates = [r.get("desc", "") for r in [item] + rel
                           if r.get("desc") and (r["title"] == title or is_same_topic(title, r["title"], strict=True))]
        if desc_candidates:
            source_type, text = "baidu_desc", desc_candidates[0][:800]
        # 2) 抓取原文正文（并核对正文与标题主题一致）
        if len(text) < 60 and url.startswith("http"):
            try:
                body = extract_body(get_html(url))
                if len(body) > len(text) and (not body or relevant_caption(title, body[:300])):
                    source_type, text = "article_body", body
            except Exception as e:
                if source_type == "none":
                    source_type = f"fetch_failed:{type(e).__name__}"
        # 3) 必应搜索摘要（逐条做主题相关性过滤）
        if len(text) < 60:
            try:
                snippet = fetch_bing_snippet(title)
                if len(snippet) > len(text):
                    source_type, text = "bing_snippet", snippet
            except Exception as e:
                if source_type == "none":
                    source_type = f"bing_failed:{type(e).__name__}"
        # 4) 相关标题兜底
        related_titles = list(dict.fromkeys([r["title"] for r in rel]))
        if len(text) < 40 and related_titles:
            source_type = "related_titles"
            text = "；".join(related_titles[:5])
        out.append({
            "rank": item["rank"],
            "title": title,
            "url": url,
            "source_type": source_type,
            "source_text": text,
            "related_titles": related_titles[:5],
        })
        print(f"{item['rank']:2d}. {title[:28]:30s} <- {source_type:18s} {len(text):4d} chars")

    out_path = Path(args.output) if args.output else Path(args.article).with_name("excerpts.json")
    out_path.write_text(json.dumps({"items": out}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OK: {out_path}")


if __name__ == "__main__":
    main()
