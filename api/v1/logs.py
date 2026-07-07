"""
日志查看 API 路由

读取 loguru 写入的日志文件，供 Web 管理后台查看。需要管理员认证。
日志格式（见 main.py）：
    {time:YYYY-MM-DD HH:mm:ss} | {level} | {name}:{function}:{line} | {message}
"""
import logging
from collections import deque
from pathlib import Path
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from config import settings
from core.deps import get_current_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/logs", tags=["logs"])

# 单次最多扫描的行数上限，避免超大日志文件拖垮内存
_MAX_SCAN_LINES = 20000


class LogEntry(BaseModel):
    """单条日志"""
    time: str = ""
    level: str = ""
    source: str = ""
    message: str = ""


class LogResponse(BaseModel):
    """日志查询响应"""
    total: int
    items: List[LogEntry]
    log_file: str
    exists: bool = True


def _read_tail(path: Path, max_lines: int) -> List[str]:
    """读取文件末尾最多 max_lines 行（流式，避免整文件载入）。"""
    with path.open("r", encoding="utf-8", errors="replace") as f:
        return list(deque(f, maxlen=max_lines))


def _parse_lines(lines: List[str]) -> List[Dict[str, Any]]:
    """把原始日志行解析为结构化条目；无法匹配前缀的行作为上一条的续行（如堆栈）。"""
    entries: List[Dict[str, Any]] = []
    for raw in lines:
        line = raw.rstrip("\n")
        parts = line.split(" | ", 3)
        if len(parts) == 4:
            ts, level, source, msg = parts
            entries.append({
                "time": ts.strip(),
                "level": level.strip(),
                "source": source.strip(),
                "message": msg,
            })
        elif entries:
            # 多行消息（异常堆栈等）拼接到上一条
            entries[-1]["message"] += "\n" + line
        else:
            entries.append({"time": "", "level": "", "source": "", "message": line})
    return entries


@router.get(
    "",
    response_model=LogResponse,
    summary="查看应用日志（管理员）",
)
def get_logs(
    level: Optional[str] = Query(None, description="按日志级别过滤，如 INFO/WARNING/ERROR"),
    keyword: Optional[str] = Query(None, description="按关键词过滤（匹配消息或来源）"),
    limit: int = Query(200, ge=1, le=2000, description="返回最近的条数"),
    _admin: Dict[str, Any] = Depends(get_current_admin),
) -> LogResponse:
    """读取最近的应用日志，支持按级别/关键词过滤。"""
    log_file = settings.LOG_FILE or "./logs/app.log"
    path = Path(log_file)

    if not path.exists():
        return LogResponse(total=0, items=[], log_file=str(path), exists=False)

    try:
        lines = _read_tail(path, _MAX_SCAN_LINES)
    except Exception as e:
        logger.error(f"读取日志文件失败: {e}")
        return LogResponse(total=0, items=[], log_file=str(path), exists=True)

    entries = _parse_lines(lines)

    if level:
        lv = level.upper()
        entries = [e for e in entries if e["level"].upper() == lv]
    if keyword:
        kw = keyword.lower()
        entries = [
            e for e in entries
            if kw in e["message"].lower() or kw in e["source"].lower()
        ]

    items = entries[-limit:]
    return LogResponse(
        total=len(items),
        items=[LogEntry(**e) for e in items],
        log_file=str(path),
        exists=True,
    )
