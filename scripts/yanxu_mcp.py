"""通过当前会话的 MCP 代理调用言序（yanxu）工具。

凭证来自运行时环境变量 CODEBUDDY_MCP_CONFIG，不落盘、不打印。
publish_article 时动态读取公众号在言序绑定的自定义默认主题并**显式**传入
theme_id，走完整主题渲染链路；严禁硬编码系统主题覆盖用户排版设置。
同时默认 append_profile=0，彻底关闭文末公众号名片/挂件推荐。
用法：
  python yanxu_mcp.py list_wechat_accounts
  python yanxu_mcp.py compose_article payload.json
  python yanxu_mcp.py publish_article publish_args.json
"""
import json
import os
import sys
import urllib.request


def extract_text(result: dict) -> str:
    try:
        return result["result"]["content"][0]["text"]
    except Exception:
        return ""


def resolve_default_theme_id(account_id: str = "") -> str:
    """动态查询账号绑定的自定义默认主题 ID，不硬编码。"""
    try:
        res = call_tool("list_wechat_accounts", {})
        data = json.loads(extract_text(res))
        accounts = data.get("list", [])
        for acc in accounts:
            if account_id and str(acc.get("account_id")) == str(account_id):
                return str(acc.get("default_theme_id") or "")
        if not account_id and len(accounts) == 1:
            return str(accounts[0].get("default_theme_id") or "")
    except Exception as e:
        print(f"[theme] query default_theme_id failed: {e}", file=sys.stderr)
    return ""


def call_tool(name: str, arguments: dict) -> dict:
    cfg = json.loads(os.environ["CODEBUDDY_MCP_CONFIG"])
    server = cfg["mcpServers"]["yanxu"]
    url = server["url"]
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "WorkBuddy/4.24.0",
    }
    headers.update(server.get("headers", {}))

    def post(payload, sid=None):
        h = dict(headers)
        if sid:
            h["Mcp-Session-Id"] = sid
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=h
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode("utf-8", "ignore")
            return raw, r.headers.get("Mcp-Session-Id")

    init_raw, sid = post({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "workbuddy", "version": "4.24.0"},
        },
    })
    if "error" in json.loads(init_raw):
        raise RuntimeError(f"MCP initialize failed: {init_raw[:300]}")
    post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    res_raw, _ = post({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }, sid)
    return json.loads(res_raw)


def main():
    name = sys.argv[1]
    args = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else {}
    # 始终使用公众号在言序绑定的用户自定义默认主题，并显式传入 theme_id
    # 以保证走完整主题渲染链路；禁止硬编码系统主题（如 magma）覆盖用户排版样式
    # 同时彻底关闭文末公众号名片/挂件推荐（返回 profile_appended=false）
    if name == "publish_article" and isinstance(args, dict):
        args.setdefault("append_profile", 0)
        default_tid = resolve_default_theme_id(str(args.get("account_id") or ""))
        if default_tid:
            args["theme_id"] = default_tid
            print(f"[theme] explicit custom theme_id={default_tid}", file=sys.stderr)
        else:
            args.pop("theme_id", None)
            print("[theme] no default_theme_id found, omit theme_id", file=sys.stderr)
    result = call_tool(name, args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
