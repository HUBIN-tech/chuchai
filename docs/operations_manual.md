# 微信出差智能体 v1.1 运维手册

## 目录

1. [环境要求](#1-环境要求)
2. [首次部署（裸机）](#2-首次部署裸机)
3. [Docker 部署（推荐）](#3-docker-部署推荐)
4. [日常操作](#4-日常操作)
5. [日志查看](#5-日志查看)
6. [数据库维护](#6-数据库维护)
7. [常见问题排查](#7-常见问题排查)
8. [监控与告警](#8-监控与告警)

---

## 1. 环境要求

| 组件 | 版本 | 说明 |
|------|------|------|
| Python | 3.11+ | 运行时 |
| MySQL | 8.0+ | 主数据库 |
| cc2wechat | 最新版 | 微信消息桥接服务 |
| 美团 CLI | v1.0.6+ | 差旅查询 CLI |
| Docker | 24+ | 容器部署（可选） |
| Docker Compose | 2.x+ | 服务编排（可选） |

**外部依赖**：
- Anthropic API Key（Claude 意图识别）
- 美团账号 + API Key

---

## 2. 首次部署（裸机）

### 2.1 克隆代码

```bash
git clone <repo_url> business_trip_assistant
cd business_trip_assistant
```

### 2.2 创建虚拟环境

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows
.venv\Scripts\activate
```

### 2.3 安装依赖

```bash
pip install -r requirements.txt
```

### 2.4 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入以下必填项：

```ini
# 数据库（确保 MySQL 已启动，数据库 business_trip 已建好）
DATABASE_URL=mysql+pymysql://trip_user:trip_password@localhost:3306/business_trip?charset=utf8mb4

# 加密密钥（运行下方命令生成，生成后不可更改）
ENCRYPTION_KEY=<见下方步骤>

# 管理员密码（自定义，用于 Web 管理后台登录）
ADMIN_PASSWORD=change_me_in_production

# Claude API
ANTHROPIC_API_KEY=sk-ant-...

# cc2wechat（微信桥接服务地址）
CC2WECHAT_BASE_URL=http://localhost:9000
CC2WECHAT_API_TOKEN=<cc2wechat 配置的 token>
```

### 2.5 生成加密密钥

```bash
python scripts/generate_encryption_key.py
```

将输出的 `ENCRYPTION_KEY=...` 写入 `.env`。

> **重要**：加密密钥一旦生成写入数据库就不可更换，丢失后数据库中所有 API Key 和乘客信息均无法解密。请备份 `.env` 文件到安全位置。

### 2.6 初始化数据库

```bash
# 先手动建库（或由 DBA 提前建好）
mysql -u root -p -e "
  CREATE DATABASE IF NOT EXISTS business_trip DEFAULT CHARSET utf8mb4;
  CREATE USER IF NOT EXISTS 'trip_user'@'%' IDENTIFIED BY 'trip_password';
  GRANT ALL PRIVILEGES ON business_trip.* TO 'trip_user'@'%';
  FLUSH PRIVILEGES;
"

# 执行 Alembic 迁移（建表）
alembic upgrade head
```

### 2.7 启动应用

```bash
# 开发模式（热重载）
uvicorn main:app --reload --host 0.0.0.0 --port 8000

# 生产模式（多 worker）
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 2
```

验证启动成功���

```bash
curl http://localhost:8000/health
# 预期：{"status":"ok","version":"1.1.0"}
```

---

## 3. Docker 部署（推荐）

### 3.1 配置环境变量文件

```bash
cp .env.example .env
# 编辑 .env，填入必填项（同上 2.4）
```

`.env` 中至少需要：

```ini
ENCRYPTION_KEY=...
ADMIN_PASSWORD=...
ANTHROPIC_API_KEY=sk-ant-...
CC2WECHAT_BASE_URL=http://cc2wechat:9000
CC2WECHAT_API_TOKEN=...
MYSQL_ROOT_PASSWORD=root_secret
MYSQL_USER=trip_user
MYSQL_PASSWORD=trip_password
```

### 3.2 首次启动（含数据库迁移）

```bash
# 1. 构建镜像
docker compose build

# 2. 启动数据库，等待健康检查通过
docker compose up -d db

# 3. 执行数据库迁移（migrate 容器运行完后自动退出）
docker compose run --rm migrate

# 4. 启动主应用
docker compose up -d app
```

也可以一次性启动（migrate 会在 db 健康后自动执行）：

```bash
docker compose up -d
```

### 3.3 验证部署

```bash
# 检查容器状态
docker compose ps

# 检查应用健康
curl http://localhost:8000/health

# 检查日志（最近 50 行）
docker compose logs --tail=50 app
```

### 3.4 停止服务

```bash
# 停止但保留容器和数据卷
docker compose stop

# 停止并删除容器（保留数据卷）
docker compose down

# 停止并删除容器 + 数据卷（危险：会清空数据库）
docker compose down -v
```

### 3.5 更新部署

```bash
git pull
docker compose build
docker compose run --rm migrate          # 执行新增迁移（如有）
docker compose up -d --force-recreate app
```

---

## 4. 日常操作

### 4.1 启动 / 停止 / 重启

**裸机**

```bash
# 启动（后台）
nohup uvicorn main:app --host 0.0.0.0 --port 8000 --workers 2 > logs/uvicorn.log 2>&1 &

# 查询 PID
pgrep -f "uvicorn main:app"

# 停止
pkill -f "uvicorn main:app"
```

**Docker**

```bash
docker compose start app          # 启动
docker compose stop app           # 停止
docker compose restart app        # 重启
```

### 4.2 管理员 API 认证

所有 `/api/v1/accounts`、`/api/v1/bookings` 等管理端点需要 Bearer Token：

```bash
# 示例：列出账户
curl -H "Authorization: Bearer <ADMIN_PASSWORD>" \
     http://localhost:8000/api/v1/accounts
```

### 4.3 注册微信用户

```bash
curl -X POST http://localhost:8000/api/v1/accounts \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <ADMIN_PASSWORD>" \
  -d '{
    "user_id": "wechat_openid_xxx",
    "enterprise_id": "mt-ent-xxx",
    "access_key": "mt-access-key-xxx",
    "secret_key": "mt-secret-key-xxx",
    "verify_key": true
  }'
```

### 4.4 禁用 / 启用账户

```bash
curl -X POST http://localhost:8000/api/v1/accounts/{user_id}/disable \
  -H "Authorization: Bearer <ADMIN_PASSWORD>"

curl -X POST http://localhost:8000/api/v1/accounts/{user_id}/enable \
  -H "Authorization: Bearer <ADMIN_PASSWORD>"
```

### 4.5 Web 管理后台

访问 `http://localhost:8000/` 打开可视化管理界面。使用 `.env` 中的 `ADMIN_PASSWORD` 登录。

---

## 5. 日志查看

### 5.1 应用日志（裸机）

```bash
# 实时跟踪
tail -f logs/app.log

# 查看错误
grep -i "error\|exception\|traceback" logs/app.log | tail -50

# 查看指定用户的消息处理记录
grep "user=wechat_openid_xxx" logs/app.log | tail -20

# 按时间段过滤（示例：今天 10:00-11:00）
awk '/2026-06-29 10:00/,/2026-06-29 11:00/' logs/app.log
```

### 5.2 应用日志（Docker）

```bash
# 实时跟踪
docker compose logs -f app

# 最近 100 行
docker compose logs --tail=100 app

# 查看错误
docker compose logs app | grep -i "error\|exception"

# 查看 MySQL 日志
docker compose logs db
```

### 5.3 日志文件位置

| 环境 | 路径 |
|------|------|
| 裸机 | `./logs/app.log`（由 `LOG_FILE` 控制） |
| Docker | 容器内 `/app/logs/app.log`，挂载到 `app_logs` volume |
| Docker（卷路径） | `docker volume inspect business_trip_assistant_app_logs` |

### 5.4 调整日志级别

在 `.env` 中修改：

```ini
LOG_LEVEL=DEBUG    # 详细调试
LOG_LEVEL=INFO     # 默认
LOG_LEVEL=WARNING  # 仅告警
```

修改后重启应用生效。

---

## 6. 数据库维护

### 6.1 执行新迁移

```bash
# 裸机
alembic upgrade head

# Docker（一次性容器）
docker compose run --rm migrate
```

### 6.2 回滚迁移

```bash
# 回滚一步
alembic downgrade -1

# 回滚到指定版本
alembic downgrade <revision_id>
```

### 6.3 查看迁移状态

```bash
alembic current
alembic history --verbose
```

### 6.4 数据库备份

```bash
# 裸机备份
mysqldump -u trip_user -p business_trip > backup_$(date +%Y%m%d_%H%M%S).sql

# Docker 备份
docker compose exec db mysqldump -u trip_user -ptrip_password business_trip \
  > backup_$(date +%Y%m%d_%H%M%S).sql
```

### 6.5 数据库恢复

```bash
# 裸机
mysql -u trip_user -p business_trip < backup_YYYYMMDD_HHMMSS.sql

# Docker
docker compose exec -T db mysql -u trip_user -ptrip_password business_trip \
  < backup_YYYYMMDD_HHMMSS.sql
```

---

## 7. 常见问题排查

### 7.1 启动失败：`ModuleNotFoundError`

```
ModuleNotFoundError: No module named 'xxx'
```

**原因**：依赖未安装或虚拟环境未激活。

```bash
source .venv/bin/activate
pip install -r requirements.txt
```

---

### 7.2 启动失败：`ENCRYPTION_KEY` 相关错误

```
ValueError: ENCRYPTION_KEY 环境变量未设置
```

**原因**：`.env` 文件未加载或 `ENCRYPTION_KEY` 为空。

```bash
# 检查 .env 是否存在
ls -la .env

# 确认密钥已写入
grep ENCRYPTION_KEY .env
```

---

### 7.3 数据库连接失败

```
sqlalchemy.exc.OperationalError: Can't connect to MySQL server
```

**排查步骤**：

```bash
# 检查 MySQL 是否运行
mysqladmin ping -h localhost -u trip_user -p

# 检查 DATABASE_URL 格式
echo $DATABASE_URL
# 正确格式：mysql+pymysql://user:pass@host:3306/dbname?charset=utf8mb4

# Docker 环境：等待 db 健康检查通过
docker compose ps db
```

---

### 7.4 微信消息无响应

**排查顺序**：

1. 检查 cc2wechat 是否可达：

```bash
curl http://localhost:9000/health
# 或
curl http://localhost:8000/api/v1/wechat/health
```

2. 检查用户账户是否已注册且状态=1：

```bash
curl -H "Authorization: Bearer <ADMIN_PASSWORD>" \
     http://localhost:8000/api/v1/accounts/<user_id>
```

3. 查看日志中该用户的处理记录：

```bash
grep "user=<user_id>" logs/app.log | tail -20
```

---

### 7.5 Claude 意图识别失败（降级模式）

日志出现以下内容时表示 Claude API 调用失败，系统自动降级到关键词匹配：

```
WARNING  services.wechat_service: Claude 意图识别服务初始化失败，将使用降级模式
```

**排查步骤**：

```bash
# 检查 API Key
echo $ANTHROPIC_API_KEY

# 测试 Claude API 连通性（裸机，需安装 anthropic）
python -c "
from anthropic import Anthropic
client = Anthropic()
resp = client.messages.create(model='claude-3-5-sonnet-20241022',
    max_tokens=10, messages=[{'role':'user','content':'hi'}])
print(resp.content)
"
```

---

### 7.6 美团查询超时或无结果

日志中出现 `MeituanAPIError` 或 `timeout`：

```bash
# 检查美团 CLI 是否安装
meituan --version

# 手动测试美团查询
meituan search flight --from 深圳 --to 北京 --date 2026-07-01
```

---

### 7.7 Docker 容器反复重启

```bash
# 查看容器退出原因
docker compose logs app | tail -30

# 检查健康检查状态
docker inspect business_trip_app | grep -A 10 '"Health"'
```

常见原因：
- `ENCRYPTION_KEY` 未在 `.env` 中设置（`app` 容器启动时报错退出）
- 数据库迁移尚未完成但 `app` 已启动（等待 `migrate` 容器先完成）
- 端口 8000 被占用

---

### 7.8 加密密钥更换（紧急情况）

> **警告**：更换密钥将导致数据库中所有已加密的 API Key 和乘客信息无法解密。
> 仅在密钥泄露等紧急情况下执行此操作。

执行步骤：
1. 停止应用
2. 备份数据库
3. 重新生成密钥：`python scripts/generate_encryption_key.py`
4. 更新 `.env` 中的 `ENCRYPTION_KEY`
5. 重建所有账户（重新录入美团 API Key 和乘客信息）
6. 重启应用

---

## 8. 监控与告警

### 8.1 健康检查端点

| 端点 | 说明 |
|------|------|
| `GET /health` | 应用存活检查 |
| `GET /api/v1/wechat/health` | cc2wechat 连通性检查 |

```bash
# 简单监控脚本（每分钟检查，失败时发告警）
while true; do
  if ! curl -sf http://localhost:8000/health > /dev/null; then
    echo "$(date): 应用不可达！" | mail -s "出差助理告警" ops@company.com
  fi
  sleep 60
done
```

### 8.2 日志监控关键词

定期扫描以下关键词来发现问题：

| 关键词 | 说明 |
|--------|------|
| `MeituanAPIError` | 美团 API 调用失败 |
| `EncryptionError` | 加密/解密失败（可能密钥问题） |
| `account_not_found` | 账户未注册（可能是新用户） |
| `insufficient_balance` | 钱包余额不足 |
| `Claude 意图识别服务初始化失败` | Claude API 不可用，进入降级模式 |
| `CRITICAL` | 严重错误，需立即处理 |

### 8.3 日志轮转

应用使用 Loguru 自动轮转，默认配置：
- 每个文件最大 10 MB
- 保留最近 7 天

如需调整，修改 `main.py` 中的 `logger.add()` 参数：

```python
logger.add(
    log_file,
    level=log_level,
    rotation="50 MB",    # 改大
    retention="30 days", # 改长
    ...
)
```

---

*文档版本：v1.1 | 更新日期：2026-06-29*
