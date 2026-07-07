"""美团业务服务层

封装基于用户身份的查询/预订业务逻辑：
- 自动获取用户的美团 CLI 客户端
- 真实下单链路（详情查询 → saveOrder → 落库 BookingRecord）
- DRY_RUN 模式下仍走完整链路，但不真实扣库存
- 同步预订记录到数据库
"""
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from core.exceptions import (
    AccountDisabledError,
    AccountNotFoundError,
    BusinessTripException,
    MeituanAPIError,
)
from database.models.booking_record import BookingRecord
from integrations.meituan_cli import MeituanCLI
from services.account_service import AccountService

logger = logging.getLogger(__name__)

SUPPORTED_BOOKING_TYPES = {"flight", "hotel", "train", "ticket", "cruise", "holiday"}


class MeituanService:
    """美团业务服务"""

    def __init__(self, db: Session, wallet_service=None):
        self.db = db
        self.account_service = AccountService(db)
        if wallet_service:
            self.wallet_service = wallet_service
        else:
            from services.wallet_service import WalletService
            self.wallet_service = WalletService(db)

    def _get_client(self, user_id: str) -> MeituanCLI:
        return self.account_service.get_meituan_client(user_id)

    # ==================== 查询接口 ====================

    def search_flight(
        self,
        user_id: str,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
        return_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(
            f"用户 {user_id} 搜索航班: {departure_city}->{arrival_city} {departure_date}"
        )
        result = self._get_client(user_id).search_flight(
            departure_city=departure_city,
            arrival_city=arrival_city,
            departure_date=departure_date,
            return_date=return_date,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search_hotel(
        self,
        user_id: str,
        city: str,
        check_in_date: str,
        check_out_date: str,
        keyword: Optional[str] = None,
        star_level: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(f"用户 {user_id} 搜索酒店: {city} {check_in_date}~{check_out_date}")
        result = self._get_client(user_id).search_hotel(
            city=city,
            check_in_date=check_in_date,
            check_out_date=check_out_date,
            keyword=keyword,
            star_level=star_level,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search_train(
        self,
        user_id: str,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
    ) -> Dict[str, Any]:
        logger.info(
            f"用户 {user_id} 搜索火车票: {departure_city}->{arrival_city} {departure_date}"
        )
        result = self._get_client(user_id).search_train(
            departure_city=departure_city,
            arrival_city=arrival_city,
            departure_date=departure_date,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search_ticket(
        self,
        user_id: str,
        city: Optional[str] = None,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        scenic_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(f"用户 {user_id} 搜索门票: city={city} keyword={keyword} scenic={scenic_name}")
        result = self._get_client(user_id).search_ticket(
            city=city, keyword=keyword, category=category, scenic_name=scenic_name,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search_cruise(
        self,
        user_id: str,
        departure_city: Optional[str] = None,
        departure_date_start: Optional[str] = None,
        departure_date_end: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(f"用户 {user_id} 搜索邮轮")
        result = self._get_client(user_id).search_cruise(
            departure_city=departure_city,
            departure_date_start=departure_date_start,
            departure_date_end=departure_date_end,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search_holiday(
        self,
        user_id: str,
        destination: Optional[str] = None,
        departure_city: Optional[str] = None,
        product_type: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(f"用户 {user_id} 搜索度假产品: {destination or keyword}")
        result = self._get_client(user_id).search_holiday(
            destination=destination,
            departure_city=departure_city,
            product_type=product_type,
            keyword=keyword,
        )
        self.account_service.update_last_active(user_id)
        return result

    def search(
        self,
        user_id: str,
        service_type: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """统一搜索分发器（按 service_type 路由）"""
        if service_type == "flight":
            return self.search_flight(
                user_id=user_id,
                departure_city=params.get("departure_city"),
                arrival_city=params.get("arrival_city"),
                departure_date=params.get("departure_date"),
                return_date=params.get("return_date"),
            )
        if service_type == "hotel":
            return self.search_hotel(
                user_id=user_id,
                city=params.get("arrival_city") or params.get("city"),
                check_in_date=params.get("checkin_date") or params.get("check_in_date"),
                check_out_date=params.get("checkout_date") or params.get("check_out_date"),
                keyword=params.get("keyword"),
                star_level=str(params.get("hotel_star")) if params.get("hotel_star") else None,
            )
        if service_type == "train":
            return self.search_train(
                user_id=user_id,
                departure_city=params.get("departure_city"),
                arrival_city=params.get("arrival_city"),
                departure_date=params.get("departure_date"),
            )
        if service_type == "ticket":
            return self.search_ticket(
                user_id=user_id,
                city=params.get("arrival_city") or params.get("city"),
                keyword=params.get("keyword"),
                scenic_name=params.get("scenic_name"),
            )
        if service_type == "cruise":
            return self.search_cruise(
                user_id=user_id,
                departure_city=params.get("departure_city"),
                departure_date_start=params.get("departure_date_start") or params.get("departure_date"),
                departure_date_end=params.get("departure_date_end") or params.get("return_date"),
            )
        if service_type == "holiday":
            return self.search_holiday(
                user_id=user_id,
                destination=params.get("arrival_city") or params.get("destination"),
                departure_city=params.get("departure_city"),
                product_type=params.get("product_type"),
                keyword=params.get("keyword"),
            )
        raise BusinessTripException(f"不支持的搜索类型: {service_type}")

    # ==================== 真实下单编排 ====================

    @staticmethod
    def _items_of(result: Dict[str, Any]) -> List[Dict[str, Any]]:
        """从美团响应里抽出条目列表（兼容多种字段名）"""
        if not result:
            return []
        data = result.get("result") or result.get("data") or {}
        for key in ("items", "rows", "list", "flightList", "trainList", "hotelList", "tickets"):
            v = data.get(key) if isinstance(data, dict) else None
            if isinstance(v, list):
                return v
        return []

    @staticmethod
    def _to_int_price(value: Any) -> Optional[int]:
        """把 ¥/字符串/浮点价格统一成 *分*，None 时返回 None"""
        if value is None:
            return None
        if isinstance(value, int):
            return value if value > 1000 else value * 100  # 启发式：>1000 视为已经是分
        if isinstance(value, float):
            return int(round(value * 100))
        try:
            s = str(value).replace("¥", "").replace(",", "").strip()
            if not s:
                return None
            return int(round(float(s) * 100))
        except (TypeError, ValueError):
            return None

    def book(
        self,
        user_id: str,
        booking_type: str,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        """统一下单入口：完成 详情查询 → saveOrder → 落库 全链路

        Args:
            user_id: 微信用户标识
            booking_type: flight/hotel/train/ticket/cruise/holiday
            params: 业务参数（出发地/目的地/日期等）
            tourists: 乘客列表，每人含 name / mobile / cert_type / cert_no
            contact: 联系人 {name, mobile}

        Returns:
            落库后的 BookingRecord
        """
        if booking_type not in SUPPORTED_BOOKING_TYPES:
            raise BusinessTripException(f"不支持的预订类型: {booking_type}")
        if not tourists:
            raise BusinessTripException("缺少乘客信息，请先在账户上配置 traveler_profile")
        if not contact or not contact.get("mobile"):
            raise BusinessTripException("缺少联系人手机号")

        client = self._get_client(user_id)

        if booking_type == "flight":
            return self._book_flight(user_id, client, params, tourists, contact)
        if booking_type == "hotel":
            return self._book_hotel(user_id, client, params, tourists, contact)
        if booking_type == "train":
            return self._book_train(user_id, client, params, tourists, contact)
        if booking_type == "ticket":
            return self._book_ticket(user_id, client, params, tourists, contact)
        if booking_type == "cruise":
            return self._book_cruise(user_id, client, params, tourists, contact)
        if booking_type == "holiday":
            return self._book_holiday(user_id, client, params, tourists, contact)
        raise BusinessTripException(f"不支持的预订类型: {booking_type}")

    # ---------- 各类型私有编排 ----------

    def _book_flight(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        dep = params.get("departure_city")
        arr = params.get("arrival_city")
        date = params.get("departure_date")
        if not (dep and arr and date):
            raise BusinessTripException("机票预订缺少 departure_city/arrival_city/departure_date")

        # 1. 搜索 → 拿 flight_no
        flight_no = params.get("flight_no")
        cabin_price_id = params.get("cabin_price_id")
        flight_price = None

        if not flight_no:
            search_resp = client.search_flight(dep, arr, date)
            items = self._items_of(search_resp)
            if not items:
                raise BusinessTripException("未找到符合条件的航班")
            chosen = items[0]  # 默认取最低价
            flight_no = chosen.get("flightNo") or chosen.get("flight_no")
            flight_price = self._to_int_price(chosen.get("price"))
            if not flight_no:
                raise BusinessTripException("美团返回的航班数据缺少 flightNo")

        # 2. 详情 → 拿 cabinPriceId
        if not cabin_price_id:
            detail_resp = client.multi_cabin_details(dep, arr, date, flight_no)
            cabins = self._items_of(detail_resp)
            if cabins:
                cabin_price_id = cabins[0].get("cabinPriceId") or cabins[0].get("cabin_price_id")
                flight_price = flight_price or self._to_int_price(cabins[0].get("price"))
            if not cabin_price_id:
                # DRY_RUN 时 stub
                cabin_price_id = f"DRY_CABIN_{int(datetime.now().timestamp())}"

        # 3. 下单
        order_resp = client.save_flight_order(
            departure_city=dep,
            arrival_city=arr,
            departure_date=date,
            flight_no=flight_no,
            cabin_price_id=cabin_price_id,
            tourists=tourists,
            contact_tourist=contact,
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="flight",
            params={**params, "flight_no": flight_no, "cabin_price_id": cabin_price_id},
            order_resp=order_resp,
            fallback_price=flight_price,
        )

    def _book_hotel(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        city = params.get("arrival_city") or params.get("city")
        check_in = params.get("checkin_date") or params.get("check_in_date")
        check_out = params.get("checkout_date") or params.get("check_out_date")
        if not (city and check_in and check_out):
            raise BusinessTripException("酒店预订缺少 city/checkin_date/checkout_date")

        hotel_id = params.get("hotel_id")
        room_id = params.get("room_id")
        pre_book_param = params.get("pre_book_param")
        room_count = int(params.get("room_count", 1))
        hotel_price = None

        if not hotel_id:
            search_resp = client.search_hotel(city, check_in, check_out)
            items = self._items_of(search_resp)
            if not items:
                raise BusinessTripException("未找到符合条件的酒店")
            chosen = items[0]
            hotel_id = chosen.get("hotelId") or chosen.get("hotel_id") or chosen.get("id")
            hotel_price = self._to_int_price(chosen.get("price"))

        if not pre_book_param:
            detail_resp = client.get_hotel_detail(
                hotel_id=hotel_id, check_in=check_in, check_out=check_out,
            )
            data = detail_resp.get("result") or detail_resp.get("data") or {}
            rooms = data.get("rooms") or data.get("roomList") or []
            if rooms:
                room0 = rooms[0]
                room_id = room_id or room0.get("roomId") or room0.get("id")
                pre_book_param = pre_book_param or room0.get("preBookParam")
                hotel_price = hotel_price or self._to_int_price(room0.get("price"))
            if not pre_book_param:
                pre_book_param = f"DRY_PREBOOK_{int(datetime.now().timestamp())}"
                room_id = room_id or "DRY_ROOM"

        room_guests = [
            {"guests": [{"firstName": t.get("name", "")[1:], "lastName": t.get("name", "")[:1]}]}
            for t in tourists[:room_count]
        ]

        order_resp = client.create_hotel_order(
            hotel_id=hotel_id,
            room_id=room_id,
            pre_book_param=pre_book_param,
            check_in_date=check_in,
            check_out_date=check_out,
            room_count=room_count,
            room_guests=room_guests,
            contact_name=contact.get("name", ""),
            contact_phone=contact.get("mobile", ""),
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="hotel",
            params={**params, "hotel_id": hotel_id, "room_id": room_id},
            order_resp=order_resp,
            fallback_price=hotel_price,
        )

    def _book_train(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        dep = params.get("departure_city")
        arr = params.get("arrival_city")
        date = params.get("departure_date")
        if not (dep and arr and date):
            raise BusinessTripException("火车票预订缺少 departure_city/arrival_city/departure_date")

        train_num = params.get("train_num")
        resources = params.get("resources")
        train_price = None

        if not resources:
            if not train_num:
                search_resp = client.search_train(dep, arr, date)
                items = self._items_of(search_resp)
                if not items:
                    raise BusinessTripException("未找到符合条件的火车票")
                chosen = items[0]
                train_num = chosen.get("trainNum") or chosen.get("train_no")

            detail_resp = client.query_train_detail(
                departure_station=params.get("departure_station") or dep,
                arrival_station=params.get("arrival_station") or arr,
                departure_date=date,
                train_num=train_num,
            )
            data = detail_resp.get("result") or detail_resp.get("data") or {}
            res_list = data.get("resources") or data.get("seatList") or []
            if res_list:
                r0 = res_list[0]
                resources = [{
                    "resourceId": r0.get("resId") or r0.get("resourceId"),
                    "adultPrice": float(r0.get("price", 0)),
                    "departsDate": r0.get("departsDate") or date,
                }]
                train_price = self._to_int_price(r0.get("price"))
            else:
                resources = [{
                    "resourceId": f"DRY_RES_{int(datetime.now().timestamp())}",
                    "adultPrice": 150.0,
                    "departsDate": date,
                }]

        adult_tourists = [
            {
                "name": t.get("name"),
                "psptId": t.get("cert_no"),
                "psptType": 1,
                "isStuDisabledArmyPolice": 0,
                "tel": t.get("mobile"),
            }
            for t in tourists
        ]

        order_resp = client.book_train(
            resources=resources,
            adult_tourists=adult_tourists,
            contact={"tel": contact.get("mobile")},
            accept_standing_ticket=False,
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="train",
            params={**params, "train_num": train_num, "resources": resources},
            order_resp=order_resp,
            fallback_price=train_price,
        )

    def _book_ticket(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        scenic = params.get("scenic_name") or params.get("keyword") or params.get("arrival_city")
        depart_date = params.get("departure_date") or params.get("depart_date")
        if not (scenic and depart_date):
            raise BusinessTripException("门票预订缺少 scenic_name/departure_date")

        product_id = params.get("product_id")
        resource_id = params.get("resource_id")
        ticket_price = None

        if not (product_id and resource_id):
            search_resp = client.search_ticket(scenic_name=scenic)
            items = self._items_of(search_resp)
            if not items:
                raise BusinessTripException("未找到符合条件的门票")
            chosen = items[0]
            product_id = product_id or chosen.get("productId") or chosen.get("product_id")
            resource_id = resource_id or chosen.get("resId") or chosen.get("resource_id")
            ticket_price = self._to_int_price(chosen.get("price"))

        order_resp = client.create_ticket_order(
            product_id=int(product_id) if product_id else 0,
            resource_id=str(resource_id or ""),
            depart_date=depart_date,
            adult_num=len(tourists),
            contact_name=contact.get("name", ""),
            contact_mobile=contact.get("mobile", ""),
            tourists=tourists,
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="ticket",
            params={**params, "product_id": product_id, "resource_id": resource_id},
            order_resp=order_resp,
            fallback_price=ticket_price,
        )

    def _book_cruise(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        product_id = params.get("product_id")
        depart_date = params.get("departure_date") or params.get("depart_date")
        depart_city = params.get("departure_city")
        if not (product_id and depart_date and depart_city):
            raise BusinessTripException("邮轮预订缺少 product_id/departure_date/departure_city")

        order_resp = client.save_cruise_order(
            product_id=str(product_id),
            departure_date=depart_date,
            departure_city_name=depart_city,
            duration=int(params.get("duration", 5)),
            night=int(params.get("night", 4)),
            vendor_id=int(params.get("vendor_id", 0)),
            select_res=params.get("select_res") or [],
            tourists=[
                {
                    "name": t.get("name"),
                    "idType": t.get("cert_type", "身份证"),
                    "idNumber": t.get("cert_no"),
                    "mobile": t.get("mobile"),
                }
                for t in tourists
            ],
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="cruise",
            params=params,
            order_resp=order_resp,
            fallback_price=self._to_int_price(params.get("price")),
        )

    def _book_holiday(
        self,
        user_id: str,
        client: MeituanCLI,
        params: Dict[str, Any],
        tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
    ) -> BookingRecord:
        product_id = params.get("product_id")
        depart_date = params.get("departure_date") or params.get("depart_date")
        depart_city = params.get("departure_city")
        if not (product_id and depart_date and depart_city):
            raise BusinessTripException("度假预订缺少 product_id/departure_date/departure_city")

        order_resp = client.save_holiday_order(
            product_id=str(product_id),
            depart_date=depart_date,
            depart_city_name=depart_city,
            duration=int(params.get("duration", 3)),
            night=params.get("night"),
            trace_id=params.get("trace_id"),
            tourists=[
                {
                    "name": t.get("name"),
                    "idType": t.get("cert_type", "身份证"),
                    "idNumber": t.get("cert_no"),
                    "mobile": t.get("mobile"),
                }
                for t in tourists
            ],
        )

        return self._persist_booking(
            user_id=user_id,
            booking_type="holiday",
            params=params,
            order_resp=order_resp,
            fallback_price=self._to_int_price(params.get("price")),
        )

    # ---------- 通用落库 ----------

    def _persist_booking(
        self,
        user_id: str,
        booking_type: str,
        params: Dict[str, Any],
        order_resp: Dict[str, Any],
        fallback_price: Optional[int] = None,
    ) -> BookingRecord:
        """把美团 saveOrder 的响应落库为 BookingRecord"""
        result = order_resp.get("result") or order_resp.get("data") or {}
        order_id = result.get("orderId") or result.get("order_id")
        payment_url = result.get("orderDetailUrl") or result.get("paymentUrl") or result.get("payUrl")
        price = self._to_int_price(result.get("totalPrice")) or fallback_price

        is_dry_run = (order_resp.get("metadata") or {}).get("dry_run", False)

        booking_detail = {
            "params": params,
            "meituan_response": result,
            "dry_run": is_dry_run,
        }

        return self.record_booking(
            user_id=user_id,
            booking_type=booking_type,
            booking_detail=booking_detail,
            order_id=order_id,
            total_price=price,
            payment_url=payment_url,
        )

    # ==================== 预订记录管理 ====================

    def record_booking(
        self,
        user_id: str,
        booking_type: str,
        booking_detail: Dict[str, Any],
        order_id: Optional[str] = None,
        total_price: Optional[int] = None,
        payment_url: Optional[str] = None,
    ) -> BookingRecord:
        """直接落一条预订记录（也可被外部 mock/手工调用）"""
        if booking_type not in SUPPORTED_BOOKING_TYPES:
            raise ValueError(f"不支持的预订类型: {booking_type}")

        self.account_service.get_account(user_id, check_status=True)

        record = BookingRecord(
            user_id=user_id,
            booking_type=booking_type,
            order_id=order_id,
            order_status="pending",
            booking_detail=json.dumps(booking_detail, ensure_ascii=False),
            total_price=total_price,
            payment_url=payment_url,
            payment_status="unpaid",
        )

        try:
            self.db.add(record)
            self.db.commit()
            self.db.refresh(record)
            logger.info(
                f"预订记录已保存: user={user_id} type={booking_type} id={record.id} order_id={order_id}"
            )
            return record
        except Exception as e:
            self.db.rollback()
            logger.error(f"保存预订记录失败: {str(e)}")
            raise

    def update_booking_status(
        self,
        record_id: int,
        order_status: Optional[str] = None,
        payment_status: Optional[str] = None,
        order_id: Optional[str] = None,
    ) -> BookingRecord:
        record = self.db.query(BookingRecord).filter_by(id=record_id).first()
        if not record:
            raise ValueError(f"预订记录不存在: id={record_id}")

        if order_status is not None:
            record.order_status = order_status
        if payment_status is not None:
            record.payment_status = payment_status
        if order_id is not None:
            record.order_id = order_id
        record.updated_at = datetime.now()

        try:
            self.db.commit()
            self.db.refresh(record)
            return record
        except Exception as e:
            self.db.rollback()
            logger.error(f"更新预订记录失败: {str(e)}")
            raise

    def list_user_bookings(
        self,
        user_id: str,
        booking_type: Optional[str] = None,
        limit: int = 20,
    ) -> List[BookingRecord]:
        query = self.db.query(BookingRecord).filter_by(user_id=user_id)
        if booking_type:
            query = query.filter_by(booking_type=booking_type)
        return query.order_by(BookingRecord.created_at.desc()).limit(limit).all()

    # 兼容老调用名，避免上层 AttributeError
    get_user_bookings = list_user_bookings

    def get_booking(self, record_id: int, user_id: str) -> BookingRecord:
        record = (
            self.db.query(BookingRecord)
            .filter_by(id=record_id, user_id=user_id)
            .first()
        )
        if not record:
            raise ValueError(f"预订记录不存在或无权访问: id={record_id}")
        return record
