#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信公众号草稿直推（不经过言序）：access_token -> 固定封面 -> draft/add 或 draft/update -> draft/get 校验。
凭证优先从环境变量 WECHAT_APPID / WECHAT_APPSECRET 读取，其次读同目录未入库 config.json。
封面固定为同目录 assets/cover.jpg（缺省时才自动生成）。
推送前校验版式要素（三步标题、声明、分割线、来源），推送后回读草稿再次校验。
仅写草稿箱，严禁调用群发接口（freepublish/masssend/sendall）。
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

API = "https://api.weixin.qq.com"

REQUIRED_MARKERS = ["第一步：大盘位置", "第二步：市场情绪", "第三步：个股分析", "重要声明", "数据来源"]
SOURCE_KEYWORDS = ["腾讯财经", "新浪", "东方财富", "上交所", "深交所", "通达信等"]
FORBIDDEN_MARKERS = ["【待补"]
DIVIDER_TEXT = "-" * 30
DIVIDER_COUNT = 4


def http_json(url, params=None, payload=None, files=None, timeout=30):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    headers = {}
    if files:
        boundary = "----workbuddyboundary" + str(int(time.time() * 1000))
        body = io.BytesIO()
        for field, fname, fcontent, ftype in files:
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{fname}\"\r\n"
                       f"Content-Type: {ftype}\r\n\r\n".encode())
            body.write(fcontent)
            body.write(b"\r\n")
        body.write(f"--{boundary}--\r\n".encode())
        data = body.getvalue()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_credentials(script_dir):
    appid = os.environ.get("WECHAT_APPID")
    secret = os.environ.get("WECHAT_APPSECRET")
    if appid and secret:
        return appid, secret, "env"
    cfg = os.path.join(script_dir, "config.json")
    if os.path.exists(cfg):
        d = json.load(open(cfg, encoding="utf-8"))
        return d.get("appid"), d.get("appsecret"), "config.json"
    return None, None, None


def get_token(appid, secret, cache_path):
    if os.path.exists(cache_path):
        try:
            c = json.load(open(cache_path, encoding="utf-8"))
            if c.get("appid") == appid and c.get("expire_at", 0) > time.time() + 300:
                return c["token"]
        except Exception:
            pass
    r = http_json(f"{API}/cgi-bin/token", params={"grant_type": "client_credential", "appid": appid, "secret": secret})
    if r.get("access_token"):
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"appid": appid, "token": r["access_token"],
                       "expire_at": time.time() + r.get("expires_in", 7200) - 600}, f)
        return r["access_token"]
    raise RuntimeError(f"获取access_token失败: {r.get('errcode')} {r.get('errmsg')} "
                       f"（40164为IP白名单未配置，需在公众号后台\"设置与开发-基本配置\"加入服务器出口IP）")


def make_cover_png(title):
    """无固定封面时的兜底：生成一张简洁封面 900x383 JPEG"""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (900, 383), (24, 42, 78))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 150, 96, 156], fill=(212, 175, 55))
    font = None
    small = None
    for p in ("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"):
        if os.path.exists(p):
            try:
                font = ImageFont.truetype(p, 56)
                small = ImageFont.truetype(p, 26)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()
        small = font
    d.text((120, 120), title[:16], fill=(255, 255, 255), font=font)
    d.text((120, 210), "每日复盘 · 仅个人记录，不构成投资建议", fill=(180, 190, 210), font=small)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def validate_html(doc):
    # HTML 注释仅作来源明细留痕，不参与展示与校验（微信回读也可能去除注释）
    visible = re.sub(r"<!--.*?-->", "", doc, flags=re.S)
    missing = [m for m in REQUIRED_MARKERS if m not in visible]
    leftover = [m for m in FORBIDDEN_MARKERS if m in visible]
    if "http://" in visible or "https://" in visible:
        leftover.append("http链接")
    if visible.count("<h2") < 3:
        leftover.append(f"h2标题数={visible.count('<h2')}(应为3)")
    if "<strong>" not in visible:
        leftover.append("缺少加粗标签")
    dcount = visible.count(DIVIDER_TEXT)
    if dcount != DIVIDER_COUNT:
        leftover.append(f"分隔符数={dcount}(应为{DIVIDER_COUNT})")
    # 文末来源行固定为简短来源名单，六个来源须齐全
    for kw in SOURCE_KEYWORDS:
        if kw not in visible:
            missing.append(f"来源行缺「{kw}」")
    if visible.count("数据来源：") != 1:
        leftover.append(f"数据来源出现 {visible.count('数据来源：')} 次(应为1)")
    # 声明块三行（标题 + 两条序号）均需加粗
    m = re.search(r"background:#f6f6f6.*?</section>", visible, re.S)
    if not m:
        missing.append("声明框")
    elif m.group(0).count("font-weight:bold") != 3:
        leftover.append(f"声明加粗行数={m.group(0).count('font-weight:bold')}(应为3)")
    return missing, leftover


def upload_permanent_image(token, content, filename="cover.jpg", mime="image/jpeg"):
    r = http_json(f"{API}/cgi-bin/material/add_material",
                  params={"access_token": token, "type": "image"},
                  files=[("media", filename, content, mime)], timeout=60)
    if r.get("media_id"):
        return r["media_id"], r.get("url")
    raise RuntimeError(f"封面上传失败: {r.get('errcode')} {r.get('errmsg')}（41005 多为表单字段名不是 media）")


def add_draft(token, article):
    r = http_json(f"{API}/cgi-bin/draft/add", params={"access_token": token},
                  payload={"articles": [article]}, timeout=60)
    if r.get("media_id"):
        return r["media_id"]
    raise RuntimeError(f"草稿创建失败: {r.get('errcode')} {r.get('errmsg')}")


def update_draft(token, media_id, article):
    r = http_json(f"{API}/cgi-bin/draft/update", params={"access_token": token},
                  payload={"media_id": media_id, "index": 0, "articles": article}, timeout=60)
    if r.get("errcode", 0) == 0:
        return media_id
    raise RuntimeError(f"草稿更新失败: {r.get('errcode')} {r.get('errmsg')}")


def read_draft(token, media_id):
    r = http_json(f"{API}/cgi-bin/draft/get", params={"access_token": token},
                  payload={"media_id": media_id}, timeout=30)
    items = r.get("news_item") or []
    return items[0] if items else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--digest", default="")
    ap.add_argument("--author", default="shanghy")
    ap.add_argument("--html-file", required=True, help="正文HTML文件路径")
    ap.add_argument("--cover", default=None, help="封面图路径（默认固定使用 assets/cover.jpg）")
    ap.add_argument("--update-media-id", default=None, help="传入则更新已有草稿而非新建")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    script_dir = os.path.dirname(os.path.abspath(__file__))

    content = open(args.html_file, encoding="utf-8").read()
    missing, bad = validate_html(content)
    digest_plain = re.sub(r"\s", "", args.digest or "")
    if not digest_plain:
        missing.append("摘要")
    elif len(digest_plain) > 60:
        bad.append(f"摘要字数={len(digest_plain)}(应≤60)")
    elif "【待补" in digest_plain:
        bad.append("摘要残留【待补】")
    if missing or bad:
        print(json.dumps({"ok": False, "stage": "precheck",
                          "error": f"正文版式校验不通过：缺少 {missing}；异常 {bad}"}, ensure_ascii=False))
        sys.exit(2)

    appid, secret, src = load_credentials(script_dir)
    if not appid:
        print(json.dumps({"ok": False, "error": "缺少微信凭证：请配置环境变量 WECHAT_APPID/WECHAT_APPSECRET，"
                                          "或在脚本同目录放置未入库的 config.json"}, ensure_ascii=False))
        sys.exit(1)
    token = get_token(appid, secret, os.path.join(script_dir, ".token_cache.json"))

    cover_path = args.cover
    cover_mime, cover_name = "image/jpeg", "cover.jpg"
    if not cover_path:
        for cand, mime, name in ((os.path.join(script_dir, "assets", "cover.jpg"), "image/jpeg", "cover.jpg"),
                                 (os.path.join(script_dir, "assets", "cover.png"), "image/png", "cover.png")):
            if os.path.exists(cand):
                cover_path, cover_mime, cover_name = cand, mime, name
                break
    if cover_path and os.path.exists(cover_path):
        with open(cover_path, "rb") as f:
            cover_bytes = f.read()
    else:
        cover_bytes = make_cover_png(args.title)
    thumb_media_id, _ = upload_permanent_image(token, cover_bytes, cover_name, cover_mime)

    article = {
        "title": args.title, "author": args.author, "digest": args.digest,
        "content": content, "thumb_media_id": thumb_media_id,
        "need_open_comment": 1, "only_fans_can_comment": 0,  # 默认打开评论，所有人可评论
    }
    if args.update_media_id:
        media_id = update_draft(token, args.update_media_id, article)
        action = "update"
    else:
        media_id = add_draft(token, article)
        action = "add"

    # 推送后回读草稿，确认线上内容版式完整
    got = read_draft(token, media_id)
    stored = got.get("content", "")
    s_missing, s_bad = validate_html(stored)
    verified = not s_missing and not s_bad and got.get("title") == args.title

    out = {"ok": True, "action": action, "media_id": media_id, "appid": appid, "cred_source": src,
           "title": args.title,
           "cover": os.path.basename(cover_path) if cover_path and os.path.exists(cover_path) else "generated",
           "verified": verified}
    if not verified:
        out["verify_detail"] = {"missing": s_missing, "bad": s_bad,
                                "title_match": got.get("title") == args.title}
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if not verified:
        sys.exit(3)


if __name__ == "__main__":
    main()
