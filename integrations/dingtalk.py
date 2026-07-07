"""钉钉审批集成（发起审批实例）

用于向钉钉发起 OA 审批实例（差旅前置审批 / 预订后报销均走这里）：
- 获取 access_token：POST https://api.dingtalk.com/v1.0/oauth2/accessToken
  （新版开发者平台，入参即应用的 Client ID / Client Secret）
- 创建审批实例：POST https://api.dingtalk.com/v1.0/workflow/processInstances

配置来源（钉钉开发者平台 → 创建应用 → 申请审批相关权限）：
- DINGTALK_APP_KEY     = 应用的 Client ID（老版称 AppKey）
- DINGTALK_APP_SECRET  = 应用的 Client Secret（老版称 AppSecret）
- DINGTALK_PROCESS_CODE= OA 审批模板 processCode

三者未配置齐全时进入离线模式：不发起网络调用，create_process_instance/
submit_reimbursement 返回 submitted=False。凭据由项目方稍后填入 .env 即可启用，
无需改代码。
"""
import logging
import time
from typing import Any, Dict, List, Optional

import httpx

from config import settings

logger = logging.getLogger(__name__)

# 新版开发者平台：用 Client ID / Client Secret 换 accessToken
_TOKEN_URL = "https://api.dingtalk.com/v1.0/oauth2/accessToken"
_CREATE_INSTANCE_URL = "https://api.dingtalk.com/v1.0/workflow/processInstances"


class DingTalkError(Exception):
    """钉钉调用异常"""
    pass


class DingTalkClient:
    """钉钉审批客户端（线程不安全，按请求创建即可）。"""

    def __init__(
        self,
        app_key: Optional[str] = None,
        app_secret: Optional[str] = None,
        process_code: Optional[str] = None,
        timeout: float = 10.0,
    ):
        # app_key = Client ID，app_secret = Client Secret（钉钉开发者平台）
        self.app_key = app_key if app_key is not None else settings.DINGTALK_APP_KEY
        self.app_secret = (
            app_secret if app_secret is not None else settings.DINGTALK_APP_SECRET
        )
        self.process_code = (
            process_code if process_code is not None else settings.DINGTALK_PROCESS_CODE
        )
        self.timeout = timeout
        self._token: Optional[str] = None
        self._token_expire_at: float = 0.0

    @property
    def enabled(self) -> bool:
        """Client ID / Client Secret / processCode 齐全才视为启用（否则离线模式）。"""
        return bool(self.app_key and self.app_secret and self.process_code)

    # ==================== 内部 ====================

    def _get_access_token(self) -> str:
        """获取并缓存 access_token（新版 oauth2/accessToken，有效期约 7200s）。"""
        now = time.time()
        if self._token and now < self._token_expire_at:
            return self._token

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                _TOKEN_URL,
                json={"appKey": self.app_key, "appSecret": self.app_secret},
            )
            resp.raise_for_status()
            data = resp.json()

        token = data.get("accessToken")
        if not token:
            raise DingTalkError(f"获取钉钉 access_token 失败: {data}")

        self._token = token
        # 提前 200s 过期，留出余量
        self._token_expire_at = now + int(data.get("expireIn", 7200)) - 200
        return self._token

    # ==================== 公共接口 ====================

    def create_process_instance(
        self,
        form_values: List[Dict[str, str]],
        originator_userid: str,
        process_code: Optional[str] = None,
        approvers: Optional[List[str]] = None,
        dept_id: int = -1,
    ) -> Dict[str, Any]:
        """创建一条钉钉审批实例（通用）。

        报销、差旅前置审批等都走这里，仅表单字段与 processCode 不同。

        Args:
            form_values: 审批表单字段，[{"name": "金额", "value": "580.00"}, ...]
            originator_userid: 发起人钉钉 userid
            process_code: 审批模板 processCode，缺省用配置的 DINGTALK_PROCESS_CODE
            approvers: 审批人 userid 列表（可选，缺省走模板默认审批人）
            dept_id: 发起人部门 id，-1 表示主部门

        Returns:
            {"submitted": bool, "instance_id": Optional[str], "reason": Optional[str]}
            离线模式（凭据不全）或失败时 submitted=False。
        """
        code = process_code if process_code is not None else self.process_code
        if not (self.app_key and self.app_secret and code):
            logger.info("钉钉未配置凭据/模板，跳过发起审批（离线模式）")
            return {"submitted": False, "instance_id": None, "reason": "not_configured"}

        try:
            token = self._get_access_token()
            body: Dict[str, Any] = {
                "processCode": code,
                "originatorUserId": originator_userid,
                "deptId": dept_id,
                "formComponentValues": form_values,
            }
            if approvers:
                body["approvers"] = [{"actionType": "AND", "userIds": approvers}]

            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    _CREATE_INSTANCE_URL,
                    headers={"x-acs-dingtalk-access-token": token},
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json()

            instance_id = data.get("instanceId") or data.get("processInstanceId")
            if not instance_id:
                raise DingTalkError(f"钉钉未返回 instanceId: {data}")

            logger.info(f"钉钉审批实例已创建: instance_id={instance_id}")
            return {"submitted": True, "instance_id": instance_id, "reason": None}

        except httpx.HTTPError as e:
            logger.error(f"钉钉审批实例创建失败(网络): {e}")
            return {"submitted": False, "instance_id": None, "reason": f"http_error: {e}"}
        except DingTalkError as e:
            logger.error(f"钉钉审批实例创建失败: {e}")
            return {"submitted": False, "instance_id": None, "reason": str(e)}
        except Exception as e:  # noqa: BLE001 - 兜底，绝不让审批发起影响主流程
            logger.exception(f"钉钉审批实例创建异常: {e}")
            return {"submitted": False, "instance_id": None, "reason": f"error: {e}"}

    def submit_reimbursement(
        self,
        originator_userid: str,
        form_values: List[Dict[str, str]],
        approvers: Optional[List[str]] = None,
        dept_id: int = -1,
    ) -> Dict[str, Any]:
        """提交一笔报销审批（预订后报销，决策 D2）。

        薄封装，复用 create_process_instance；保持既有调用方兼容。
        """
        if not self.enabled:
            logger.info("钉钉未配置凭据，跳过报销推送（离线模式）")
            return {"submitted": False, "instance_id": None, "reason": "not_configured"}
        return self.create_process_instance(
            form_values=form_values,
            originator_userid=originator_userid,
            process_code=self.process_code,
            approvers=approvers,
            dept_id=dept_id,
        )
