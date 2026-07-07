"""API v1 路由集合"""
from fastapi import APIRouter

from api.v1 import accounts, wechat, bookings, approvals, wallet, orders, logs

api_router = APIRouter()
api_router.include_router(accounts.router)
api_router.include_router(wechat.router)
api_router.include_router(bookings.router)
api_router.include_router(approvals.router)
api_router.include_router(wallet.router)
api_router.include_router(orders.router)
api_router.include_router(logs.router)
