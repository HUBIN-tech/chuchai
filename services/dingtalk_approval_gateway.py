"""钉钉审批查询网关

封装 MCP 工具 `query_user_approve`（接口 4240，钉钉考勤 MCP）的调用与结果判定。

职责边界：
- 只负责「查询某用户的审批单 + 判断通过/驳回/待批」；不负责发起审批、不碰数据库。
- 该网关**只能查不能发起**，发起审批由 PrebookApprovalService 的 ApprovalInitiator 负责。

⚠️ 真实成功响应的 result 结构（列表所在键、状态字段名、实例号字段名、bizType 取值）
尚未联调确认。故本模块把「怎么从响应里找记录、怎么把状态归一化」做成可调的常量，
联调拿到真实样例后只改这里即可。当前实现尽量对多种常见字段名做兼容。
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from config import settings
from integrations.dingtalk_mcp import DingTalkMCPClient, DingTalkMCPError

logger = logging.getLogger(__name__)

# 审批状态归一化结果
APPROVED = "approved"
REJECTED = "rejected"
PENDING = "pending"

# 响应里「记录列表」可能出现的键（result 为 dict 时按序尝试；result 为 list 时直接用）
_LIST_KEYS = ("list", "items", "records", "approveList", "processList", "result", "data", "rows")
# 单条记录里「状态」可能的字段名
_STATUS_KEYS = ("status", "result", "approveResult", "approveStatus", "state", "bizAction", "taskStatus")
# 单条记录里「实例号」可能的字段名
_INSTANCE_KEYS = ("processInstanceId", "instanceId", "procInstId", "bizId", "id")

# 状态取值（大小写不敏感、子串匹配）
_APPROVED_TOKENS = ("complete", "completed", "agree", "approved", "approve", "pass", "同意", "通过", "已完成", "审批通过")
_REJECTED_TOKENS = ("refuse", "reject", "rejected", "deny", "denied", "驳回", "拒绝", "不同意", "撤销", "terminate")
# 其余（running / new / pending / 审批中 …）一律按 PENDING 处理


class DingTalkApprovalGateway:
    """查询钉钉审批单并判定状态。"""

    def __init__(self, mcp_client: Optional[DingTalkMCPClient] = None):
        self._external = mcp_client is not None
        self.client = mcp_client or DingTalkMCPClient()

    @property
    def enabled(self) -> bool:
        """配置了 MCP 网关才可用。"""
        return self.client.enabled

    # ==================== 查询 ====================

    def query_user_approvals(
        self,
        dingtalk_user_id: str,
        biz_types: Optional[List[int]] = None,
        window_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        """查询单个用户在时间窗口内的审批单，返回工具的 structured 结果。

        Raises:
            DingTalkMCPError: 网关未配置或调用失败。
        """
        if not self.enabled:
            raise DingTalkMCPError("未配置钉钉 MCP 网关（DINGTALK_MCP_URL）")

        days = window_days if window_days is not None else settings.APPROVAL_QUERY_WINDOW_DAYS
        now = datetime.now()
        req: Dict[str, Any] = {
            "userIds": [dingtalk_user_id],
            "fromDate": (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"),
            "toDate": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        if biz_types:
            req["bizTypes"] = biz_types

        result = self.client.call_tool("query_user_approve", {"QueryUserApproveRequest": req})
        if result.get("is_error"):
            raise DingTalkMCPError(f"query_user_approve 返回错误: {result.get('text')}")
        return result.get("structured") or {}

    # ==================== 判定 ====================

    def evaluate(
        self,
        structured: Dict[str, Any],
        instance_id: Optional[str] = None,
    ) -> str:
        """从查询响应判定审批状态，返回 APPROVED / REJECTED / PENDING。

        - 指定 instance_id：仅看该实例对应记录的状态；找不到则 PENDING。
        - 未指定：聚合所有记录，任一通过→APPROVED，否则任一驳回→REJECTED，否则 PENDING。
        """
        if not isinstance(structured, dict):
            return PENDING
        # 成功标志：success 明确为 False 时无有效数据
        if structured.get("success") is False:
            logger.debug(f"审批查询未成功: code={structured.get('code')} msg={structured.get('message')}")
            return PENDING

        records = self._extract_records(structured)
        if not records:
            return PENDING

        statuses = []
        for rec in records:
            if instance_id is not None and self._record_instance(rec) != str(instance_id):
                continue
            statuses.append(self._normalize_status(rec))

        if instance_id is not None and not statuses:
            return PENDING
        if APPROVED in statuses:
            return APPROVED
        if REJECTED in statuses:
            return REJECTED
        return PENDING

    # ==================== 内部：结构解析 ====================

    @classmethod
    def _extract_records(cls, structured: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从响应里找出审批记录列表，兼容多种嵌套结构。"""
        result = structured.get("result", structured)
        # result 直接是列表
        if isinstance(result, list):
            return [r for r in result if isinstance(r, dict)]
        if not isinstance(result, dict):
            return []
        # result 是 dict：按候选键找列表
        for key in _LIST_KEYS:
            v = result.get(key)
            if isinstance(v, list):
                return [r for r in v if isinstance(r, dict)]
        # result 本身就是一条记录
        if any(k in result for k in _STATUS_KEYS):
            return [result]
        return []

    @staticmethod
    def _record_instance(rec: Dict[str, Any]) -> Optional[str]:
        for k in _INSTANCE_KEYS:
            v = rec.get(k)
            if v not in (None, ""):
                return str(v)
        return None

    @staticmethod
    def _normalize_status(rec: Dict[str, Any]) -> str:
        raw = ""
        for k in _STATUS_KEYS:
            v = rec.get(k)
            if v not in (None, ""):
                raw = str(v).lower()
                break
        if any(tok in raw for tok in _APPROVED_TOKENS):
            return APPROVED
        if any(tok in raw for tok in _REJECTED_TOKENS):
            return REJECTED
        return PENDING
