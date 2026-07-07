"""
出差助理 - 主入口

v1.1: 多账户管理 + 美团API集成 + 微信消息处理 + Web管理后端
"""
import os
import asyncio
import uvicorn
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

# ===== 加载环境变量 =====
env_path = Path(__file__).parent / '.env'
load_dotenv(dotenv_path=env_path)

from api.v1 import api_router

# ===== 初始化日志 =====
log_level = os.getenv("LOG_LEVEL", "INFO")
log_file = os.getenv("LOG_FILE", "./logs/app.log")
os.makedirs(os.path.dirname(log_file), exist_ok=True)

logger.add(
    log_file,
    level=log_level,
    rotation="10 MB",
    retention="7 days",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{function}:{line} | {message}",
)

# ===== 初始化 FastAPI 应用 =====
app = FastAPI(
    title="出差助理 API",
    description="基于多账户和美团API的微信出差助理(v1.1)",
    version="1.1.0",
)

# 注册 v1 路由
app.include_router(api_router)

# 挂载 Web 管理后端静态资源
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
if os.path.isdir(WEB_DIR):
    app.mount("/admin", StaticFiles(directory=WEB_DIR, html=True), name="admin")


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "version": "1.1.0"}


# ╔══════════════════════════════════════════════════════════════════════════╗
# ║  ⚠️ 临时测试用 WebSocket —— 仅供联调/测试，禁止随正式版本发布 ⚠️            ║
# ║  ------------------------------------------------------------------------  ║
# ║  用途：给 OpenClaw / Custom Bot 通道提供一个能跑通【项目全部业务功能】的      ║
# ║        WebSocket 入口，方便本地/联调测试。每帧消息都会经过与正式接口         ║
# ║        (POST /api/v1/wechat/incoming) 完全相同的 WechatService.handle_      ║
# ║        incoming 全功能链路：意图识别(Claude) → 机票/酒店/火车/门票/邮轮/      ║
# ║        度假 搜索与预订 → 支付 / 取消 / 余额 / 订单列表 / 审批状态查询 →       ║
# ║        多轮对话上下文。回复直接从本 WS 返回。                                 ║
# ║                                                                            ║
# ║  地址：ws://localhost:8000/ws/custom-bot                                    ║
# ║                                                                            ║
# ║  与正式版的区别（务必知悉）：                                                 ║
# ║   1. 出站回复不经 cc2wechat 真正推送微信，改用空操作桩，避免测试污染真实微信； ║
# ║      回复内容通过本 WS 以 JSON 帧返回给测试端。                               ║
# ║   2. 无 X-CC2Wechat-Token 来源鉴权，任何人可连——所以只能在受控环境使用。      ║
# ║   3. 账户校验仍然生效：user_id 必须是数据库中已开通且启用的账户，             ║
# ║      否则会返回"账户尚未开通/已禁用"（这是正式链路的一部分，非缺陷）。         ║
# ║                                                                            ║
# ║  ┌──────────────────────── 删除方法（上线前必做）────────────────────────┐  ║
# ║  │ 整块删除下方 "TEMP-WS BEGIN … TEMP-WS END" 之间的所有代码；            │  ║
# ║  │ 并检查顶部 import 是否还有其他地方使用 WebSocket / WebSocketDisconnect，│  ║
# ║  │ 若无则从 `from fastapi import ...` 中一并移除。                        │  ║
# ║  └──────────────────────────────────────────────────────────────────────┘  ║
# ╚══════════════════════════════════════════════════════════════════════════╝
# ------------------------------- TEMP-WS BEGIN -------------------------------
import json as _tmp_json      # 局部导入，删除本段时一并移除
import uuid as _tmp_uuid      # 局部导入，删除本段时一并移除


class _TempNoopCC2Wechat:
    """测试专用：空操作 cc2wechat 客户端，回复不真正推送微信（改由 WS 返回）。

    仅实现 WechatService 会用到的接口。删除临时 WS 段落时一并删除。
    """

    def send_text(self, user_id: str, content: str):  # noqa: D401
        logger.info(f"[custom-bot-ws] (noop cc2wechat) 拟发送给 {user_id}: {content[:80]!r}")
        return {"noop": True}

    def send_markdown(self, user_id: str, content: str):
        return self.send_text(user_id, content)

    def health_check(self) -> bool:
        return True


def _tmp_process_ws_message(user_id: str, session_id: str, content: str, message_type: str):
    """在工作线程中同步执行全功能链路（handle_incoming 为同步实现）。

    每条消息用独立 DB 会话，用完即关。返回 WechatProcessResult。
    """
    from database.base import SessionLocal
    from services.wechat_service import WechatService
    from schemas.wechat import WechatIncomingMessage

    db = SessionLocal()
    try:
        service = WechatService(db, cc2wechat=_TempNoopCC2Wechat())
        message = WechatIncomingMessage(
            user_id=user_id,
            message_type=message_type if message_type in ("text", "image", "voice", "event") else "text",
            content=content,
            session_id=session_id,
        )
        return service.handle_incoming(message)
    finally:
        db.close()


@app.websocket("/ws/custom-bot")
async def _custom_bot_ws(websocket: WebSocket):
    """测试端点：把每帧消息送入项目全功能链路，并把回复通过 WS 返回。

    入站帧支持两种格式：
      1) 纯文本："帮我查 6 月 25 日深圳到北京的机票"
         → 使用本连接的默认 user_id 与粘性 session_id。
      2) JSON：{"user_id": "...", "content": "...",
                 "session_id": "...", "message_type": "text"}
         → 缺省字段回退到本连接默认值；传入 session_id 会更新粘性会话，
           以便测试多轮对话（不传则整条连接共用同一会话，天然多轮）。
    出站帧统一为 JSON：
      {"type": "reply", "success": bool, "intent": str|null,
       "reply": str|null, "session_id": str, "user_id": str, "error": str|null}
    """
    await websocket.accept()
    client = websocket.client
    logger.info(f"[custom-bot-ws] 新连接 from={client} headers={dict(websocket.headers)}")

    # 每条连接的默认身份与粘性会话（支持多轮对话上下文）
    conn_user_id = "ws-test-user"
    conn_session_id = _tmp_uuid.uuid4().hex

    # 连接建立时先回一条使用说明，方便测试端确认协议
    try:
        await websocket.send_text(_tmp_json.dumps({
            "type": "hello",
            "message": "测试通道已连接。发送纯文本或 JSON({user_id,content,session_id}) 即可走全功能链路。",
            "default_user_id": conn_user_id,
            "session_id": conn_session_id,
            "note": "user_id 必须是数据库中已开通且启用的账户；回复不会真正推送微信。",
        }, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass

    try:
        while True:
            raw = await websocket.receive_text()

            # 解析入站帧：优先当 JSON，失败则当纯文本
            content = raw
            message_type = "text"
            parsed_json = None
            try:
                obj = _tmp_json.loads(raw)
                if isinstance(obj, dict):
                    parsed_json = obj
                    content = str(obj.get("content", "")).strip()
                    if obj.get("user_id"):
                        conn_user_id = str(obj["user_id"])
                    if obj.get("session_id"):
                        conn_session_id = str(obj["session_id"])
                    if obj.get("message_type"):
                        message_type = str(obj["message_type"])
            except (ValueError, TypeError):
                content = raw.strip()

            pretty = _tmp_json.dumps(parsed_json, ensure_ascii=False, indent=2) if parsed_json else content
            logger.info(
                f"[custom-bot-ws] << 收到 ({len(raw)} 字符) "
                f"user={conn_user_id} session={conn_session_id}:\n{pretty}"
            )

            # 在工作线程中执行同步的全功能链路，避免阻塞事件循环
            try:
                result = await asyncio.to_thread(
                    _tmp_process_ws_message,
                    conn_user_id, conn_session_id, content, message_type,
                )
                # handle_incoming 内部若生成了新 session_id，粘性回填到本连接
                if result.session_id:
                    conn_session_id = result.session_id
                payload = {
                    "type": "reply",
                    "success": result.success,
                    "intent": result.intent,
                    "reply": result.reply,
                    "session_id": result.session_id,
                    "user_id": result.user_id,
                    "error": result.error,
                }
            except Exception as e:  # noqa: BLE001 - 测试阶段要把异常回传，便于定位
                logger.exception(f"[custom-bot-ws] 处理消息异常: {type(e).__name__}: {e}")
                payload = {
                    "type": "reply",
                    "success": False,
                    "intent": None,
                    "reply": None,
                    "session_id": conn_session_id,
                    "user_id": conn_user_id,
                    "error": f"{type(e).__name__}: {e}",
                }

            await websocket.send_text(_tmp_json.dumps(payload, ensure_ascii=False))
            logger.info(f"[custom-bot-ws] >> 回复: {payload.get('reply')!r}")

    except WebSocketDisconnect as e:
        logger.info(f"[custom-bot-ws] 连接关闭 code={e.code}")
    except Exception as e:  # noqa: BLE001 - 联调阶段要看到一切异常
        logger.exception(f"[custom-bot-ws] 异常: {type(e).__name__}: {e}")
# -------------------------------- TEMP-WS END --------------------------------


async def _approval_poll_loop(interval: int):
    """后台轮询待审批订单：查询钉钉审批状态，通过则自动扣费出票。"""
    from config import settings
    from database.base import SessionLocal
    from services.prebook_approval_service import PrebookApprovalService

    logger.info(f"预订前审批后台轮询已启动，间隔 {interval}s")
    while True:
        await asyncio.sleep(interval)
        db = SessionLocal()
        try:
            results = await asyncio.to_thread(
                lambda: PrebookApprovalService(db).sync_all_pending()
            )
            changed = [r for r in results if r.get("status") in ("approved", "rejected")]
            if changed:
                logger.info(f"审批轮询：{len(changed)} 笔状态更新 / 共 {len(results)} 笔待审批")
        except Exception:
            logger.exception("审批轮询异常")
        finally:
            db.close()


@app.on_event("startup")
async def _start_background_tasks():
    from config import settings
    if settings.PREBOOK_APPROVAL_ENABLED and settings.APPROVAL_POLL_INTERVAL > 0:
        asyncio.create_task(_approval_poll_loop(settings.APPROVAL_POLL_INTERVAL))
    else:
        logger.info("预订前审批后台轮询未启用（仅按需触发）")


@app.get("/", include_in_schema=False)
async def root():
    """根路径跳转到管理后端"""
    index_path = os.path.join(WEB_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": "出差助理 API v1.1"}


@app.exception_handler(Exception)
async def global_exception_handler(_request, exc: Exception):
    """全局异常兜底,避免内部异常细节泄漏"""
    logger.exception(f"未处理异常: {exc}")
    return JSONResponse(
        status_code=500,
        content={"success": False, "message": "服务器内部错误"},
    )


if __name__ == "__main__":
    logger.info("启动出差助理服务 v1.1...")
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
    )
