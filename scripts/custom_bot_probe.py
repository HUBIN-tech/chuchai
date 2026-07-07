"""
Custom Bot WebSocket 协议探针 (protocol probe)

用途：在 ws://localhost:3100 起一个 WebSocket 服务端，接收 OpenClaw
(或任何 Custom Bot 通道) 连进来后发送的每一帧，原样打印到控制台/日志。

这是一个"只观察、不猜测"的诊断工具：我们没有可信的协议规范，
所以先把对端实际发来的 JSON 全量记录下来，再据此写正式的处理逻辑。

运行：
    python scripts/custom_bot_probe.py
然后在另一个终端执行你的 openclaw config 命令，并给微信发一条测试消息。
把本脚本打印出的帧内容贴回来即可。

停止：Ctrl+C
"""
import asyncio
import json
from datetime import datetime

import websockets  # 已随 .venv 安装 (websockets 16.0)

HOST = "0.0.0.0"
PORT = 3100

# 记录到文件，方便复制粘贴
LOG_PATH = "logs/custom_bot_probe.log"


def _ts() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _log(line: str) -> None:
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _pretty(raw: str) -> str:
    """能解析成 JSON 就美化，否则原样返回。"""
    try:
        return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except (json.JSONDecodeError, TypeError):
        return raw


async def handler(ws):
    # websockets>=11 的 handler 只接收 connection 对象
    peer = getattr(ws, "remote_address", None)
    path = getattr(ws, "path", "")
    req_headers = dict(getattr(ws.request, "headers", {})) if getattr(ws, "request", None) else {}

    _log("=" * 70)
    _log(f"[{_ts()}] 新连接 from={peer} path={path!r}")
    if req_headers:
        _log(f"[{_ts()}] 握手 Headers: {json.dumps(req_headers, ensure_ascii=False)}")
    _log("=" * 70)

    try:
        async for message in ws:
            if isinstance(message, bytes):
                _log(f"[{_ts()}] << 收到二进制帧 ({len(message)} 字节): {message[:200]!r}")
                continue
            _log(f"[{_ts()}] << 收到文本帧 ({len(message)} 字符):")
            _log(_pretty(message))
            # 不主动回复：先纯观察对端是否要求 ack、要求什么格式的 ack。
            # 待看清协议后，再在这里返回正确的响应帧。
    except websockets.ConnectionClosed as e:
        _log(f"[{_ts()}] 连接关闭 code={e.code} reason={e.reason!r}")
    except Exception as e:  # noqa: BLE001 - 探针阶段要看到一切异常
        _log(f"[{_ts()}] handler 异常: {type(e).__name__}: {e}")


async def main():
    _log(f"[{_ts()}] Custom Bot 探针启动，监听 ws://{HOST}:{PORT}")
    _log(f"[{_ts()}] 等待 OpenClaw / Custom Bot 通道连入…（Ctrl+C 停止）")
    async with websockets.serve(handler, HOST, PORT, max_size=None):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n探针已停止。")
