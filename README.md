# 微信出差智能体 v1.1

多账户管理的智能出差助手系统，基于Claude Code和美团API。

## 功能特性

- ✅ **多账户管理**：支持多用户独立账户，完全数据隔离
- ✅ **安全加密**：美团API Key采用AES-256加密存储
- ✅ **智能解析**：通过Claude Code解析出差需求
- ✅ **美团集成**：支持机票、酒店、火车票、门票等查询和预订
- ✅ **微信接入**：通过cc2wechat接入微信消息

## 技术栈

- **后端框架**：FastAPI + Python 3.10+
- **数据库**：MySQL 8.0 + SQLAlchemy
- **加密**：cryptography (AES-256-CBC)
- **API集成**：美团CLI v1.0.6
- **AI能力**：Claude Code

## 快速开始

### 1. 环境准备

```bash
# 克隆项目
cd business_trip_assistant

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
```

### 2. 生成加密密钥

```bash
python scripts/generate_encryption_key.py
```

将生成的密钥复制到 `.env` 文件的 `ENCRYPTION_KEY` 字段。

### 3. 配置数据库

编辑 `.env` 文件：

```env
DATABASE_URL=mysql+pymysql://root:password@localhost:3306/business_trip?charset=utf8mb4
ENCRYPTION_KEY=your_generated_key_here
ADMIN_TOKEN=your_admin_token_here
```

### 4. 初始化数据库

```bash
python scripts/init_database.py
```

### 5. 启动服务

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

访问 API 文档：http://localhost:8000/docs

## 项目结构

```
business_trip_assistant/
├── core/                   # 核心模块
│   ├── security.py        # AES-256加密服务
│   ├── deps.py            # 依赖注入
│   └── exceptions.py      # 自定义异常
├── database/              # 数据库模块
│   ├── base.py           # 数据库基础配置
│   ├── session.py        # 会话管理
│   └── models/           # 数据模型
│       ├── user_account.py
│       ├── booking_record.py
│       └── conversation.py
├── schemas/               # Pydantic Schema
├── api/                   # API路由
│   └── v1/
│       ├── accounts.py   # 账户管理
│       └── wechat.py     # 微信回调
├── services/              # 业务服务层
│   ├── account_service.py
│   ├── meituan_service.py
│   └── wechat_service.py
├── integrations/          # 外部集成
│   ├── meituan_cli.py      # 美团CLI封装
│   └── cc2wechat.py      # 微信消息桥接
├── alembic/               # 数据库迁移
└── scripts/               # 工具脚本
    ├── generate_encryption_key.py
    └── init_database.py
```

## API 使用

### 创建用户账户

```bash
curl -X POST "http://localhost:8000/api/v1/accounts/" \
  -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "wechat_user_123",
    "enterprise_id": "your_meituan_enterprise_id",
    "access_key": "your_meituan_access_key",
    "secret_key": "your_meituan_secret_key",
    "claude_config": {"model": "claude-3-opus"}
  }'
```

### 查询账户信息

```bash
curl -X GET "http://localhost:8000/api/v1/accounts/wechat_user_123" \
  -H "Authorization: Bearer YOUR_ADMIN_TOKEN"
```

### 微信消息回调

```bash
curl -X POST "http://localhost:8000/api/v1/wechat/callback" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "wechat_user_123",
    "message": "明天从深圳到北京的机票",
    "timestamp": "2026-06-19T10:30:00"
  }'
```

## 数据库表结构

### user_accounts（用户账户表）

| 字段 | 类型 | 说明 |
|------|------|------|
| user_id | VARCHAR(50) | 主键，微信用户ID |
| meituan_enterprise_id | VARCHAR(64) | 美团企业ID（明文） |
| meituan_access_key_encrypted | VARCHAR(200) | 加密的美团accessKey |
| meituan_secret_key_encrypted | VARCHAR(200) | 加密的美团secretKey |
| claude_config | TEXT | Claude配置JSON |
| status | INT | 账户状态：1-启用，0-禁用 |
| created_at | TIMESTAMP | 创建时间 |

### booking_records（预订记录表）

| 字段 | 类型 | 说明 |
|------|------|------|
| id | INT | 主键 |
| user_id | VARCHAR(50) | 用户ID |
| booking_type | VARCHAR(20) | 类型：flight/hotel/train |
| order_id | VARCHAR(100) | 美团订单号 |
| booking_detail | TEXT | 预订详情JSON |
| total_price | INT | 总价（分） |
| payment_url | VARCHAR(500) | 支付链接 |

## 安全说明

### 加密密钥管理

- 加密密钥存储在环境变量，不提交到代码仓库
- 使用AES-256-CBC加密算法
- 每次加密生成随机IV
- 密钥丢失后无法解密已有数据，请妥善保管

### API Key安全

- 美团API Key在数据库中加密存储
- 仅在调用美团API时解密
- 管理员API需要Token认证

## 开发指南

### 添加新的API接口

1. 在 `api/v1/` 下创建路由文件
2. 在 `services/` 下实现业务逻辑
3. 在 `schemas/` 下定义请求/响应模型
4. 在 `main.py` 中注册路由

### 数据库迁移

```bash
# 创建新迁移
alembic revision --autogenerate -m "描述"

# 执行迁移
alembic upgrade head

# 回滚迁移
alembic downgrade -1
```

## 测试

```bash
# 运行测试
pytest tests/

# 测试覆盖率
pytest --cov=. tests/
```

## 部署

### Docker部署

```bash
docker build -t business-trip-assistant .
docker run -p 8000:8000 --env-file .env business-trip-assistant
```

### 生产环境配置

1. 使用强密码配置数据库
2. 更换ADMIN_TOKEN为随机字符串
3. 配置HTTPS证书
4. 启用日志轮转
5. 配置数据库备份

## 故障排查

### 数据库连接失败

检查：
- DATABASE_URL配置是否正确
- MySQL服务是否运行
- 数据库是否已创建
- 用户权限是否足够

### 加密/解密失败

检查：
- ENCRYPTION_KEY是否已配置
- 密钥长度是否正确（32字节）
- 是否使用了正确的密钥

### 美团API调用失败

检查：
- meituan CLI是否已安装
- API Key是否有效
- 网络连接是否正常

## 许可证

MIT License

## 联系方式

- 项目地址：内部项目
- 技术支持：深圳电智技术团队
