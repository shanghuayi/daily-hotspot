"""把 article_data.json 转换成言序 compose_article 所需的扁平 blocks 载荷（纯榜单版）。

正文不输出长 URL，仅在精简概括末尾标注极简来源（如「（新浪）」）；
全部 10 条原文跳转由「阅读原文」指向的按日期归档落地页承载；
文末追加一段独立免责声明（非 heading，不占榜单条目）。

用法：
  python build_yanxu_payload.py --input article_data.json --raw raw_hotspots.json --output yanxu_payload.json
"""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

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

HOST_PLAT = [
    ("sina.com.cn", "新浪"),
    ("163.com", "网易"),
    ("baidu.com", "百度"),
    ("toutiao.com", "头条"),
    ("thepaper.cn", "澎湃"),
    ("qq.com", "腾讯"),
]


def trim(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip("，。、｜ ") + "…"


def build_source_map(raw_path: str) -> dict:
    """从原始热点数据建立 url -> 平台名映射。"""
    if not raw_path or not Path(raw_path).is_file():
        return {}
    try:
        raw = json.loads(Path(raw_path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {x.get("url"): x.get("platName") for x in raw.get("hotspots", []) if x.get("url")}


def source_of(item: dict, source_map: dict) -> str:
    url = item.get("url", "")
    plat = source_map.get(url)
    if not plat:
        host = urlparse(url).netloc.lower()
        for suffix, name in HOST_PLAT:
            if suffix in host:
                plat = name
                break
    return plat or ""


def build(data: dict, source_map: dict = None) -> dict:
    source_map = source_map or {}
    items = data.get("items", [])
    blocks = []
    for it in items:
        blocks.append({"type": "heading", "content": f"{it['rank']}. {it['title']}"})
        summary = (it.get("summary") or "").strip()
        if summary:
            plat = source_of(it, source_map)
            if plat and not re.search(r"（[^）]*）\s*$", summary):
                summary = f"{summary}（{plat}）"
            blocks.append({"type": "paragraph", "content": summary})
    blocks.append({"type": "paragraph", "content": load_disclaimer()})
    blocks.append({"type": "end", "data": {"text": "END"}})
    # abstract 必须留空：言序主题（如 magma 的「标签导语」）会把 abstract 渲染成正文开头
    # 的「导读」卡片，导致第一条标题前出现多余导读内容。
    return {
        "title": trim(data.get("main_title", "全网Top10新闻热点"), 30),
        "abstract": "",
        "blocks": blocks,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--raw", default="")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    payload = build(data, build_source_map(args.raw))
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    src_count = sum(1 for b in payload["blocks"] if b["type"] == "paragraph" and "（" in b["content"])
    headings = sum(1 for b in payload["blocks"] if b["type"] == "heading")
    has_disclaimer = any(b["type"] == "paragraph" and "免责声明" in b["content"] for b in payload["blocks"])
    print(f"OK: {args.output} | title={len(payload['title'])}字 abstract={len(payload['abstract'])}字 "
          f"blocks={len(payload['blocks'])} heading={headings} 极简来源={src_count}条 "
          f"免责声明={has_disclaimer} 长URL=0")


if __name__ == "__main__":
    main()
