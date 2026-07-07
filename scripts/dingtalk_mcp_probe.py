"""钉钉 MCP 网关工具探测脚本

用途：连接一个钉钉 MCP 网关，列出它暴露的全部工具；可选打印某个工具的完整
inputSchema，便于在接入前确认参数结构。**只做 initialize + tools/list，不调用
任何工具**，因此不会产生副作用（不会真的发起审批）。

用法：
    # 用 .env 里配置的 DINGTALK_MCP_URL
    python scripts/dingtalk_mcp_probe.py

    # 或临时指定网关地址
    python scripts/dingtalk_mcp_probe.py "https://mcp-gw.dingtalk.com/server/<id>?key=<key>"

    # 打印某工具的完整 schema
    python scripts/dingtalk_mcp_probe.py --tool <tool_name>
"""
import argparse
import json
import sys
from pathlib import Path

# 允许直接以脚本方式运行（把项目根目录加入 import 路径）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from config import settings  # noqa: E402
from integrations.dingtalk_mcp import DingTalkMCPClient, DingTalkMCPError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="探测钉钉 MCP 网关工具列表")
    parser.add_argument("url", nargs="?", default=None, help="网关地址（缺省用 .env 的 DINGTALK_MCP_URL）")
    parser.add_argument("--tool", default=None, help="打印指定工具的完整 inputSchema")
    parser.add_argument("--filter", default=None, help="仅显示名称/描述含该关键词的工具")
    args = parser.parse_args()

    url = args.url or settings.DINGTALK_MCP_URL
    if not url:
        print("未提供网关地址：请传参或在 .env 配置 DINGTALK_MCP_URL", file=sys.stderr)
        return 2

    try:
        with DingTalkMCPClient(url) as client:
            tools = client.list_tools()
    except DingTalkMCPError as e:
        print(f"探测失败: {e}", file=sys.stderr)
        return 1

    if args.tool:
        for t in tools:
            if t.get("name") == args.tool:
                print(json.dumps(t, ensure_ascii=False, indent=2))
                return 0
        print(f"未找到工具: {args.tool}", file=sys.stderr)
        return 1

    kw = args.filter.lower() if args.filter else None
    shown = 0
    print(f"网关共 {len(tools)} 个工具" + (f"（筛选: {args.filter}）" if kw else "") + "：\n")
    for t in tools:
        blob = (t.get("name", "") + t.get("title", "") + t.get("description", "")).lower()
        if kw and kw not in blob:
            continue
        shown += 1
        print(f"- {t.get('name')}  |  {t.get('title', '')}  |  {t.get('description', '')}")
    if kw:
        print(f"\n匹配 {shown} 个。用 --tool <name> 查看某工具完整参数结构。")
    else:
        print("\n用 --tool <name> 查看某工具完整参数结构。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
