"""
配置管理模块

从环境变量或 .env 文件加载配置。
所有字段与项目实际使用的环境变量一一对应；新增配置项请同步更新 .env.example。
"""
from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # ===== Claude / Anthropic 配置 =====
    # 意图识别引擎使用的 LLM。本项目统一使用 Anthropic Claude。
    ANTHROPIC_API_KEY: str = ""          # Anthropic API Key（intent_service 必需）
    CLAUDE_MODEL: str = "claude-sonnet-4-6"  # 模型 ID，高并发可改用 claude-haiku-4-5-20251001 降本

    # ===== 数据库配置 =====
    # 默认本地 SQLite，生产环境通过环境变量覆盖为 MySQL：
    #   mysql+pymysql://user:password@host:3306/business_trip?charset=utf8mb4
    DATABASE_URL: str = "sqlite:///./business_trip.db"

    # ===== 安全 / 加密配置 =====
    # AES-256 加密密钥，用于加密存储美团 accessKey/secretKey。
    # 运行 python scripts/generate_encryption_key.py 生成。
    ENCRYPTION_KEY: str = ""
    # 管理后台 / 管理 API 的 Bearer 认证口令（core/deps.py 使用）。
    ADMIN_PASSWORD: str = "123456"

    # ===== cc2wechat 微信桥接配置 =====
    CC2WECHAT_BASE_URL: str = ""         # cc2wechat 服务地址，留空则客户端进入离线模式
    CC2WECHAT_TOKEN: str = ""            # 出站：本服务调用 cc2wechat 时携带的 Token
    # 入站：cc2wechat 转发消息到 /api/v1/wechat/incoming 时需携带的 X-CC2Wechat-Token。
    # 留空则不校验来源（开发模式），生产环境务必配置。
    WECHAT_INBOUND_TOKEN: str = ""

    # ===== 美团集成配置 =====
    # 全局美团接口凭据（所有用户默认共用这一套）。
    # 若某个用户在数据库里单独配置了自己的凭据，则该用户优先用自己的；否则回退到这里。
    MEITUAN_ENTERPRISE_ID: str = ""      # 美团企业ID
    MEITUAN_ACCESS_KEY: str = ""         # 美团 accessKey
    MEITUAN_SECRET_KEY: str = ""         # 美团 secretKey
    # dry-run 模式下不真实调用美团 saveOrder，仅返回模拟订单，便于测试。
    MEITUAN_DRY_RUN: bool = True

    # ===== 钉钉审批集成（预订后报销）=====
    # 决策 D2：预订并支付后，自动向钉钉提交报销审批。凭据未配置时进入离线模式
    # （仅在本地生成审批记录，不调用钉钉）。
    # 以下三项来自「钉钉开发者平台 → 创建应用 → 申请 OA 审批权限」：
    DINGTALK_APP_KEY: str = ""            # 应用 Client ID（老版称 AppKey）
    DINGTALK_APP_SECRET: str = ""         # 应用 Client Secret（老版称 AppSecret）
    DINGTALK_PROCESS_CODE: str = ""       # OA 审批模板 processCode
    DINGTALK_DEFAULT_APPROVER: str = ""   # 可选：默认审批人 userid
    # 预订支付成功后是否自动发起报销（本地记录始终生成；钉钉推送另需上面凭据）
    REIMBURSEMENT_ENABLED: bool = False

    # ----- 钉钉 MCP 网关（OA 审批）-----
    # 走钉钉 MCP 市场的「OA 审批」server 发起报销审批（替代上面的 OAPI 直连）。
    # 形如 https://mcp-gw.dingtalk.com/server/<server_id>?key=<key>，留空则不启用 MCP。
    DINGTALK_MCP_URL: str = ""
    # 「发起审批实例」工具名。留空时报销服务会在 MCP 工具列表中按关键词自动探测。
    DINGTALK_MCP_APPROVAL_TOOL: str = ""

    # ===== 预订前审批（审批通过后自动扣费）=====
    # 开启后，*_booking 确认下单不立即扣费，而是挂 pending_approval 并发起钉钉审批，
    # 审批通过后（查询 query_user_approve 命中）才从预存账户扣款并出票。
    PREBOOK_APPROVAL_ENABLED: bool = False
    # 差旅审批的 bizTypes 取值（query_user_approve 的过滤条件）；逗号分隔的数字，
    # 留空表示不按类型过滤。真实取值需联调确认。
    DINGTALK_APPROVAL_BIZTYPES: str = ""
    # 后台轮询待审批订单的间隔（秒）；<=0 表示不启动后台轮询（仅按需触发）。
    APPROVAL_POLL_INTERVAL: int = 0
    # 查询审批单的时间窗口（天）：从「now - N 天」到「now」。
    APPROVAL_QUERY_WINDOW_DAYS: int = 30

    # ===== 日志配置 =====
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "./logs/app.log"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"  # 忽略 .env 中的历史遗留字段，避免启动报错


# 全局配置实例
settings = Settings()
