"""钉钉 MCP 网关客户端（Streamable HTTP 传输）

用于对接钉钉 MCP 市场提供的 MCP Server（mcp-gw.dingtalk.com）。
一个网关地址形如：
    https://mcp-gw.dingtalk.com/server/<server_id>?key=<key>

不同 server 暴露的工具不同（考勤 server 只能查考勤/审批单，OA 审批 server 才有
"发起审批实例"类工具）。本客户端只负责 MCP 协议传输，不关心具体工具语义：

    client = DingTalkMCPClient(url)
    tools = client.list_tools()                 # 发现可用工具
    result = client.call_tool("xxx", {...})     # 调用某工具

协议要点（MCP 2024-11-05 / Streamable HTTP）：
- 所有请求 POST 到同一个网关 URL，body 为 JSON-RPC 2.0；
- 首次 initialize 后，服务端可能通过响应头 Mcp-Session-Id 下发会话号，
  后续请求需在同名请求头回带；
- 响应 Content-Type 可能是 application/json，也可能是 text/event-stream(SSE)，
  两者都要能解析。

未配置网关 URL 时进入离线模式：enabled=False，调用直接抛 DingTalkMCPError，
由上层决定是否降级（与 integrations/dingtalk.py 的离线策略一致）。
"""
import json
import logging
from typing import Any, Dict, List, Optional

import httpx

from config import settings

logger = logging.getLogger(__name__)

_PROTOCOL_VERSION = "2024-11-05"
_ACCEPT = "application/json, text/event-stream"


class DingTalkMCPError(Exception):
    """钉钉 MCP 调用异常"""

    pass


class DingTalkMCPClient:
    """钉钉 MCP 网关客户端（非线程安全，按请求/任务创建即可）。

    维护单条 httpx.Client 连接与一次 initialize 握手，之后可多次 call_tool。
    用完请 close()，或用作上下文管理器：`with DingTalkMCPClient(url) as c: ...`
    """

    def __init__(self, url: Optional[str] = None, timeout: float = 15.0):
        self.url = url if url is not None else settings.DINGTALK_MCP_URL
        self.timeout = timeout
        self._client: Optional[httpx.Client] = None
        self._session_id: Optional[str] = None
        self._initialized = False
        self._request_id = 0

    @property
    def enabled(self) -> bool:
        """配置了网关 URL 才视为启用（否则离线模式）。"""
        return bool(self.url)

    # ==================== 生命周期 ====================

    def __enter__(self) -> "DingTalkMCPClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
        self._initialized = False
        self._session_id = None

    # ==================== 内部：传输 ====================

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": _ACCEPT}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout)
        return self._client

    @staticmethod
    def _parse_response(resp: httpx.Response, expect_id: Optional[int]) -> Dict[str, Any]:
        """解析 JSON 或 SSE 响应，返回匹配 expect_id 的 JSON-RPC 消息。

        SSE 中可能有多条 data 事件，逐条尝试解析并挑出目标 id（或首个带
        result/error 的消息）。
        """
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" not in ctype:
            try:
                return resp.json()
            except json.JSONDecodeError as e:
                raise DingTalkMCPError(f"响应非合法 JSON: {resp.text[:200]}") from e

        fallback: Optional[Dict[str, Any]] = None
        for line in resp.text.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk:
                continue
            try:
                msg = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if expect_id is not None and msg.get("id") == expect_id:
                return msg
            if fallback is None and ("result" in msg or "error" in msg):
                fallback = msg
        if fallback is not None:
            return fallback
        raise DingTalkMCPError(f"SSE 响应未包含可解析的 JSON-RPC 消息: {resp.text[:200]}")

    def _rpc(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """发送一次带 id 的 JSON-RPC 请求，返回 result 字段。"""
        req_id = self._next_id()
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        try:
            resp = self._get_client().post(self.url, headers=self._headers(), json=payload)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise DingTalkMCPError(f"MCP 请求失败({method}): {e}") from e

        # 捕获（可能新下发的）会话号
        session_id = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
        if session_id:
            self._session_id = session_id

        msg = self._parse_response(resp, req_id)
        if "error" in msg and msg["error"]:
            raise DingTalkMCPError(f"MCP 返回错误({method}): {msg['error']}")
        return msg.get("result", {}) or {}

    def _notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        """发送无需响应的通知（无 id）。"""
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        try:
            self._get_client().post(self.url, headers=self._headers(), json=payload)
        except httpx.HTTPError as e:
            # 通知失败不致命，仅记录
            logger.warning(f"MCP 通知发送失败({method}): {e}")

    def _ensure_initialized(self) -> None:
        """确保完成一次 initialize 握手。"""
        if self._initialized:
            return
        if not self.enabled:
            raise DingTalkMCPError("未配置钉钉 MCP 网关地址（离线模式）")

        self._rpc(
            "initialize",
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "business-trip-assistant", "version": "1.1.0"},
            },
        )
        self._notify("notifications/initialized")
        self._initialized = True

    # ==================== 公共接口 ====================

    def list_tools(self) -> List[Dict[str, Any]]:
        """列出网关暴露的全部工具（含 name / title / description / inputSchema）。"""
        self._ensure_initialized()
        result = self._rpc("tools/list")
        return result.get("tools", [])

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """调用一个工具。

        Returns:
            {
              "is_error": bool,          # 工具是否报错（result.isError）
              "text": str,               # 合并后的文本内容（便于日志/回写）
              "structured": Any | None,  # 若 text 可解析为 JSON 则给出对象
              "raw": dict,               # 原始 result
            }
        """
        self._ensure_initialized()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})

        content = result.get("content") or []
        texts = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        text = "\n".join(t for t in texts if t)

        structured: Any = result.get("structuredContent")
        if structured is None and text:
            try:
                structured = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                structured = None

        return {
            "is_error": bool(result.get("isError", False)),
            "text": text,
            "structured": structured,
            "raw": result,
        }
