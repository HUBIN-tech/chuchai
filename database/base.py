"""数据库基础配置"""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import os

from config import settings

# 从配置读取数据库URL（settings 已从 .env 加载，环境变量优先级更高时回退 os.getenv）
DATABASE_URL = os.getenv("DATABASE_URL") or settings.DATABASE_URL

# 根据数据库类型设置不同的引擎参数
if DATABASE_URL.startswith("sqlite"):
    # SQLite 配置
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},  # SQLite 需要此参数
        echo=False,  # 不打印SQL（生产环境）
    )
else:
    # MySQL/PostgreSQL 配置
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,  # 连接池预检查
        pool_recycle=3600,   # 连接回收时间（秒）
        echo=False,          # 不打印SQL（生产环境）
    )

# 创建会话工厂
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 创建Base类
Base = declarative_base()
