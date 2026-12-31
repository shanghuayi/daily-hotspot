#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信公众号草稿直推（不经过言序）：access_token -> 封面上传 -> draft/add。
凭证优先从环境变量 WECHAT_APPID / WECHAT_APPSECRET 读取，其次读同目录未入库 config.json。
仅写草稿箱，严禁调用群发接口（freepublish/masssend/sendall）。
"""
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = "https://api.weixin.qq.com"


def http_json(url, params=None, payload=None, files=None, timeout=30):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    headers = {}
    if files:
        boundary = "----workbuddyboundary" + str(int(time.time() * 1000))
        body = io.BytesIO()
        for fname, fcontent, ftype in files:
            body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"media\"; filename=\"{fname}\"\r\n"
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
    """无封面时用 PIL 生成一张简洁封面 900x383 JPEG"""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (900, 383), (24, 42, 78))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 150, 96, 156], fill=(212, 175, 55))
    font = None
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


def upload_permanent_image(token, content, filename="cover.jpg"):
    r = http_json(f"{API}/cgi-bin/material/add_material",
                  params={"access_token": token, "type": "image"},
                  files=[(filename, content, "image/jpeg")], timeout=60)
    if r.get("media_id"):
        return r["media_id"], r.get("url")
    raise RuntimeError(f"封面上传失败: {r.get('errcode')} {r.get('errmsg')}")


def add_draft(token, article):
    r = http_json(f"{API}/cgi-bin/draft/add", params={"access_token": token},
                  payload={"articles": [article]}, timeout=60)
    if r.get("media_id"):
        return r["media_id"]
    raise RuntimeError(f"草稿创建失败: {r.get('errcode')} {r.get('errmsg')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--digest", default="")
    ap.add_argument("--author", default="")
    ap.add_argument("--html-file", required=True, help="正文HTML文件路径")
    ap.add_argument("--cover", default=None, help="封面图路径（可选，缺省自动生成）")
    ap.add_argument("--output", default=None)
    args = ap.parse_args()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    appid, secret, src = load_credentials(script_dir)
    if not appid:
        print(json.dumps({"ok": False, "error": "缺少微信凭证：请配置环境变量 WECHAT_APPID/WECHAT_APPSECRET，"
                                          "或在脚本同目录放置未入库的 config.json"}, ensure_ascii=False))
        sys.exit(1)
    token = get_token(appid, secret, os.path.join(script_dir, ".token_cache.json"))
    if args.cover and os.path.exists(args.cover):
        with open(args.cover, "rb") as f:
            cover_bytes = f.read()
    else:
        cover_bytes = make_cover_png(args.title)
    thumb_media_id, _ = upload_permanent_image(token, cover_bytes)
    content = open(args.html_file, encoding="utf-8").read()
    media_id = add_draft(token, {
        "title": args.title, "author": args.author, "digest": args.digest,
        "content": content, "thumb_media_id": thumb_media_id,
        "need_open_comment": 0, "only_fans_can_comment": 0,
    })
    out = {"ok": True, "media_id": media_id, "appid": appid, "cred_source": src, "title": args.title}
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
