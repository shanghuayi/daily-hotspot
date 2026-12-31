"""把按日期归档的落地页自动同步到 GitHub 仓库（供 GitHub Pages 发布）。

仅使用 Python 标准库，不依赖 git 或本机配置。
凭证来自云端环境变量 GITHUB_TOKEN / GITHUB_REPO / GITHUB_BRANCH，严禁打印或落盘。

用法：
  python scripts/publish_landing.py --date 2026-12-30
  python scripts/publish_landing.py --date 2026-12-30 --dry-run
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.github.com"


def api(method: str, path: str, token: str, body: dict = None):
    url = API + path
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "daily-hotspot-cloud/2.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            raw = r.read().decode("utf-8", "ignore")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if e.code == 404 and method == "GET":
            return None
        detail = e.read().decode("utf-8", "ignore")[:500]
        raise RuntimeError(f"GitHub API {method} {path} failed: HTTP {e.code} {detail}") from e


def upload_file(repo: str, branch: str, token: str, remote_path: str, local_path: Path, dry_run: bool):
    if not local_path.is_file():
        raise FileNotFoundError(f"local landing file missing: {local_path}")
    content = local_path.read_bytes()
    encoded = base64.b64encode(content).decode("ascii")
    q = urllib.parse.quote(remote_path, safe="/")
    old = api("GET", f"/repos/{repo}/contents/{q}?ref={urllib.parse.quote(branch)}", token)
    body = {
        "message": f"chore(landing): update {remote_path}",
        "content": encoded,
        "branch": branch,
    }
    if isinstance(old, dict) and old.get("sha"):
        body["sha"] = old["sha"]
    if dry_run:
        print(f"[dry-run] {remote_path} <- {local_path} ({len(content)} bytes)")
        return
    api("PUT", f"/repos/{repo}/contents/{q}", token, body)
    print(f"[uploaded] {remote_path} ({len(content)} bytes)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="归档槽位 YYYY-MM-DD / YYYY-MM-DD-am / YYYY-MM-DD-pm")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(-am|-pm)?", args.date):
        raise SystemExit("date 须为 YYYY-MM-DD / YYYY-MM-DD-am / YYYY-MM-DD-pm 格式")

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPO", "").strip()
    branch = os.environ.get("GITHUB_BRANCH", "main").strip() or "main"
    if not args.dry_run and (not token or not repo):
        raise SystemExit("GITHUB_TOKEN and GITHUB_REPO must be set in cloud environment")

    root = Path(__file__).resolve().parent.parent
    # GitHub Pages 仅提供 (root) 与 /docs 两种发布目录；使用 (root) 时
    # 本地 landing/<日期>/index.html -> 仓库根 <日期>/index.html，历史导航相对路径正好匹配
    targets = [
        (f"{args.date}/index.html", root / "landing" / args.date / "index.html"),
        ("index.html", root / "landing" / "index.html"),
    ]
    if not args.dry_run:
        for remote, local in targets:
            upload_file(repo, branch, token, remote, local, False)
    else:
        for remote, local in targets:
            print(f"[dry-run] {remote} <- {local} (exists={local.is_file()})")

    cfg_path = root / "cloud_config.json"
    base = ""
    if cfg_path.is_file():
        base = json.loads(cfg_path.read_text(encoding="utf-8")).get("pages_base_url", "").rstrip("/")
    read_more = f"{base}/{args.date}/" if base else f"<pages_base_url>/{args.date}/"
    print(f"READ_MORE_URL={read_more}")


if __name__ == "__main__":
    main()
