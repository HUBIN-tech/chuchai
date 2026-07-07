# cc2wechat 微信桥接：部署与鉴权文档

> 决策 D4（2026-06-30）：微信侧**沿用 cc2wechat** 作为中间桥接层，不切换企业微信官方 API。
> 本文档补全其部署方式、双向鉴权方案与排查指引。应用凭据由项目方稍后提供。

## 1. 架构与消息流向

```
微信用户 ⇄ cc2wechat（中间桥接层） ⇄ 出差助理后端（本项目）
```

- **入站**（用户 → 本服务）：cc2wechat 收到微信消息后，POST 到本服务
  `POST /api/v1/wechat/incoming`，本服务识别意图并处理。
- **出站**（本服务 → 用户）：本服务通过 `CC2WechatClient.send_text/send_markdown`
  调用 cc2wechat 的 `POST /api/messages/send`，由 cc2wechat 下发到微信。

## 2. 双向鉴权

两个方向使用**各自独立**的令牌，互不复用：

| 方向 | 令牌 | 配置项 | 校验位置 |
|------|------|--------|----------|
| 入站（cc2wechat → 本服务）| `X-CC2Wechat-Token` 请求头 | `WECHAT_INBOUND_TOKEN` | `api/v1/wechat.py: verify_wechat_source` |
| 出站（本服务 → cc2wechat）| `Authorization: Bearer <token>` | `CC2WECHAT_TOKEN` | cc2wechat 侧校验 |

### 入站鉴权行为
- `WECHAT_INBOUND_TOKEN` 未配置 → **开发模式**：放行并打印一次告警（仅限本地调试）。
- 已配置 → 请求头 `X-CC2Wechat-Token` 缺失或不匹配返回 `401`。
- **生产环境务必配置**一个高强度随机串，并在 cc2wechat 转发配置里带上同样的头。

### 出站鉴权行为
- `CC2WECHAT_TOKEN` 配置后，客户端自动在请求头加 `Authorization: Bearer <token>`。
- `CC2WECHAT_BASE_URL` 留空时客户端进入**离线模式**：仅落库不真正发送（便于本地开发）。

## 3. 环境变量

```bash
# 出站：cc2wechat 服务地址（留空=离线模式，仅落库不发送）
CC2WECHAT_BASE_URL=http://cc2wechat:9000
# 出站：调用 cc2wechat 时携带的 Bearer Token
CC2WECHAT_TOKEN=<出站令牌>
# 入站：cc2wechat 转发到 /api/v1/wechat/incoming 时需在 X-CC2Wechat-Token 头携带
WECHAT_INBOUND_TOKEN=<入站令牌，生产必填>
```

> 生成强随机令牌示例：`python -c "import secrets; print(secrets.token_urlsafe(32))"`

## 4. 部署要点

- cc2wechat 为独立服务，需与本服务网络互通（同一 docker network 或内网可达）。
- docker-compose 部署时，把 cc2wechat 作为独立 service，本服务通过 service 名访问
  （如 `http://cc2wechat:9000`）。
- cc2wechat 转发配置中需设置：
  - 回调地址：`http://<本服务>:8000/api/v1/wechat/incoming`
  - 转发请求头：`X-CC2Wechat-Token: <与 WECHAT_INBOUND_TOKEN 相同>`
- 健康检查：本服务 `GET /api/v1/wechat/health` 会探测 cc2wechat 的 `/health`。

## 5. 联调与排查

| 现象 | 可能原因 | 排查 |
|------|----------|------|
| 入站 401 | `X-CC2Wechat-Token` 与 `WECHAT_INBOUND_TOKEN` 不一致 | 核对两侧令牌；查看本服务日志「来源令牌校验失败」|
| 出站不发送 | `CC2WECHAT_BASE_URL` 未配置（离线模式）| 查看启动告警「cc2wechat 地址未配置」|
| 出站 HTTP 4xx/5xx | cc2wechat 侧鉴权/路由问题 | 日志「cc2wechat HTTP …」；核对 `CC2WECHAT_TOKEN` |
| 健康检查 false | 网络不通或 cc2wechat 未起 | `GET /api/v1/wechat/health`；确认服务可达 |

- 可用 `! curl` 自测入站鉴权（在会话中输入以下命令前缀 `!` 直接执行）：
  ```bash
  curl -X POST http://localhost:8000/api/v1/wechat/incoming \
    -H "Content-Type: application/json" \
    -H "X-CC2Wechat-Token: <WECHAT_INBOUND_TOKEN>" \
    -d '{"user_id":"u1","message_type":"text","content":"帮助"}'
  ```

## 6. 待项目方提供

- cc2wechat 服务的部署地址与出站 Token（`CC2WECHAT_BASE_URL` / `CC2WECHAT_TOKEN`）
- 约定入站 Token（`WECHAT_INBOUND_TOKEN`）并在 cc2wechat 转发头中同步配置
