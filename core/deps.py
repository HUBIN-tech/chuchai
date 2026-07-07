"""FastAPI依赖注入"""
from typing import Generator
from fastapi import Header, HTTPException, status
from sqlalchemy.orm import Session
import os

from config import settings


def get_db() -> Generator:
    """
    数据库会话依赖注入

    Yields:
        Session: 数据库会话
    """
    from database.session import SessionLocal

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_admin(authorization: str = Header(None)) -> dict:
    """
    管理员身份验证依赖注入（密码验证）

    Args:
        authorization: Authorization header (格式: Bearer <password>)

    Returns:
        dict: 管理员信息

    Raises:
        HTTPException: 认证失败
    """
    admin_password = settings.ADMIN_PASSWORD or os.getenv("ADMIN_PASSWORD", "123456")

    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少认证信息"
        )

    # 解析 Bearer password
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="认证格式错误"
        )

    password = parts[1]

    if password != admin_password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="管理员密码错误"
        )

    return {"role": "admin", "password": password}
