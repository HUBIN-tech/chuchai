"""
数据库初始化脚本

运行此脚本将：
1. 创建数据库（如果不存在）
2. 执行所有Alembic迁移
3. 创建初始管理员账户（可选）
"""
import sys
import os
from pathlib import Path

# 添加项目根目录到路径
project_root = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, project_root)

# 加载 .env 文件
from dotenv import load_dotenv
env_path = Path(project_root) / '.env'
load_dotenv(dotenv_path=env_path)

from sqlalchemy import create_engine, text
from database.base import Base, engine
from database.models import UserAccount, BookingRecord, ConversationHistory
from core.security import get_encryption_service
from loguru import logger


def create_database():
    """创建数据库"""
    try:
        # 从DATABASE_URL解析数据库信息
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            logger.error("DATABASE_URL not found in environment variables")
            return False

        # 判断是否为 SQLite
        if database_url.startswith("sqlite"):
            logger.info("Using SQLite database, no need to create database manually")
            return True

        # MySQL 数据库创建逻辑
        # 解析数据库名
        parts = database_url.split("/")
        db_name = parts[-1].split("?")[0]
        base_url = "/".join(parts[:-1])

        logger.info(f"Creating MySQL database: {db_name}")

        # 连接MySQL服务器（不指定数据库）
        temp_engine = create_engine(base_url)
        with temp_engine.connect() as conn:
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {db_name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
            conn.commit()

        logger.info(f"Database {db_name} created successfully")
        return True

    except Exception as e:
        logger.error(f"Failed to create database: {e}")
        return False


def create_tables():
    """创建所有表"""
    try:
        logger.info("Creating tables...")
        Base.metadata.create_all(bind=engine)
        logger.info("Tables created successfully")
        return True
    except Exception as e:
        logger.error(f"Failed to create tables: {e}")
        return False


def create_initial_accounts():
    """创建初始用户账户"""
    try:
        from database.session import SessionLocal
        from services.account_service import AccountService

        db = SessionLocal()
        service = AccountService(db)

        # 创建初始账户（美团凭据留空 → 使用 .env 全局默认凭据）
        users = [
            {
                "user_id": "zhangzhanming",
                "claude_config": {"model": "claude-3-opus-20240229"}
            },
            {
                "user_id": "zhengjinhao",
                "claude_config": {"model": "claude-3-opus-20240229"}
            }
        ]

        created_count = 0
        for user_data in users:
            try:
                # 跳过凭据验证（美团 CLI 可能未安装）
                account = service.create_account(**user_data, verify_key=False)
                logger.info(f"✓ Account created: {user_data['user_id']}")
                created_count += 1
            except Exception as e:
                logger.warning(f"✗ Failed to create {user_data['user_id']}: {e}")

        logger.info(f"\nCreated {created_count}/{len(users)} accounts")
        return created_count > 0

    except Exception as e:
        logger.error(f"Failed to create initial accounts: {e}")
        return False
    finally:
        if 'db' in locals():
            db.close()


def main():
    """主函数"""
    logger.info("=" * 70)
    logger.info("数据库初始化脚本")
    logger.info("=" * 70)

    # 检查环境变量
    if not os.getenv("DATABASE_URL"):
        logger.error("请先配置 DATABASE_URL 环境变量")
        logger.info("示例 (SQLite): export DATABASE_URL='sqlite:///./business_trip.db'")
        logger.info("示例 (MySQL): export DATABASE_URL='mysql+pymysql://root:password@localhost:3306/business_trip?charset=utf8mb4'")
        return

    if not os.getenv("ENCRYPTION_KEY"):
        logger.error("请先配置 ENCRYPTION_KEY 环境变量")
        logger.info("运行: python scripts/generate_encryption_key.py")
        return

    # 步骤1: 创建数据库
    logger.info("\n[1/3] 创建数据库...")
    if not create_database():
        logger.error("数据库创建失败，退出")
        return

    # 步骤2: 创建表
    logger.info("\n[2/3] 创建数据表...")
    if not create_tables():
        logger.error("表创建失败，退出")
        return

    # 步骤3: 创建初始用户账户
    logger.info("\n[3/3] 创建初始用户账户...")
    create_initial_accounts()

    logger.info("\n" + "=" * 70)
    logger.info("数据库初始化完成！")
    logger.info("=" * 70)
    logger.info("\n下一步：")
    logger.info("1. 运行服务: uvicorn main:app --reload")
    logger.info("2. 访问API文档: http://localhost:8000/docs")
    logger.info("3. 创建用户账户: POST /api/v1/accounts/")


if __name__ == "__main__":
    main()
