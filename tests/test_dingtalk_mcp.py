"""钉钉 MCP 网关客户端测试

用 httpx.MockTransport 模拟网关，覆盖：
- 未配置 URL 的离线模式
- initialize 握手 + 会话号(Mcp-Session-Id)回带
- tools/list 的 SSE(text/event-stream) 解析
- tools/call 的内容合并与 JSON 结构化解析
- JSON-RPC error 字段被包装为 DingTalkMCPError
"""
import json

import httpx
import pytest

from integrations.dingtalk_mcp import DingTalkMCPClient, DingTalkMCPError

URL = "https://mcp-gw.example.com/server/abc?key=k"


class FakeGateway:
    """记录请求并按 method 返回预设响应的假网关。"""

    def __init__(self):
        self.seen_session_headers = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        self.seen_session_headers.append(request.headers.get("mcp-session-id"))

        if method == "initialize":
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "sess-123"},
                json={"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2024-11-05"}},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            # 以 SSE 形式返回，验证 SSE 解析
            payload = {
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"tools": [{"name": "start_process", "title": "发起审批"}]},
            }
            sse = f"event: message\ndata: {json.dumps(payload)}\n\n"
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
        if method == "tools/call":
            args = body["params"]["arguments"]
            if args.get("boom"):
                return httpx.Response(
                    200,
                    json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -1, "message": "bad"}},
                )
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {"content": [{"type": "text", "text": json.dumps({"instanceId": "I-9"})}]},
                },
            )
        return httpx.Response(404, json={"jsonrpc": "2.0", "id": body.get("id"), "error": {"message": "nf"}})


def _client_with(gateway: FakeGateway) -> DingTalkMCPClient:
    client = DingTalkMCPClient(URL)
    # 注入 MockTransport（_get_client 会复用已存在的 _client）
    client._client = httpx.Client(transport=httpx.MockTransport(gateway.handler))
    return client


def test_offline_when_no_url():
    client = DingTalkMCPClient("")
    assert client.enabled is False
    with pytest.raises(DingTalkMCPError):
        client.list_tools()


def test_list_tools_parses_sse_and_sends_session_id():
    gw = FakeGateway()
    with _client_with(gw) as client:
        tools = client.list_tools()

    assert tools == [{"name": "start_process", "title": "发起审批"}]
    # 首个请求(initialize)无会话号，握手后续请求应回带 sess-123
    assert gw.seen_session_headers[0] is None
    assert "sess-123" in gw.seen_session_headers[1:]


def test_call_tool_merges_content_and_parses_json():
    gw = FakeGateway()
    with _client_with(gw) as client:
        result = client.call_tool("start_process", {"title": "x"})

    assert result["is_error"] is False
    assert result["structured"] == {"instanceId": "I-9"}
    assert "instanceId" in result["text"]


def test_call_tool_error_raises():
    gw = FakeGateway()
    with _client_with(gw) as client:
        with pytest.raises(DingTalkMCPError):
            client.call_tool("start_process", {"boom": True})
