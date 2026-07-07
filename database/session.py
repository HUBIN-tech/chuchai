"""数据库会话管理"""
from database.base import SessionLocal


def get_db():
    """
    获取数据库会话

    Yields:
        Session: 数据库会话对象
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
