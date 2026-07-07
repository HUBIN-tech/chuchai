"""美团CLI封装模块

通过 subprocess 调用 meituan 命令行工具，覆盖 6 类服务（机票/酒店/火车/门票/邮轮/度假）
- 搜索：search_*
- 详情：get_*_detail / multi_cabin_details / query_train_detail
- 下单：save_*_order / book_train / create_ticket_order / create_hotel_order
- 取消：cancel_*_order

凭据模型：企业ID（enterprise_id）+ accessKey + secretKey，通过环境变量
MEITUAN_ENTERPRISE_ID / MEITUAN_ACCESS_KEY / MEITUAN_SECRET_KEY 传给 CLI。

DRY_RUN 模式：
当环境变量 MEITUAN_DRY_RUN=true 时，所有 *下单* 方法不会真实调用美团 saveOrder，
而是返回一个稳定的 mock 订单结构。这让数据流（DB 落库 + 前端展示）可以完整验证，
但不会消耗真实库存或扣费。搜索/详情等只读接口不受影响。
"""
import json
import logging
import os
import subprocess
import time
from typing import Any, Dict, List, Optional

from core.exceptions import MeituanAPIError

logger = logging.getLogger(__name__)


def _is_dry_run() -> bool:
    """是否启用 DRY_RUN 模式（默认 true，必须显式设为 false 才真实下单）"""
    return os.getenv("MEITUAN_DRY_RUN", "true").strip().lower() in ("1", "true", "yes")


class MeituanCLI:
    """美团 CLI 封装类"""

    def __init__(self, enterprise_id: str, access_key: str, secret_key: str):
        self.enterprise_id = enterprise_id
        self.access_key = access_key
        self.secret_key = secret_key
        self.cli_path = "meituan"

    # ==================== 内部工具 ====================

    def _execute_command(
        self,
        service: str,
        method: str,
        args: Dict[str, Any],
        timeout: int = 30,
    ) -> Dict[str, Any]:
        """执行美团 CLI 命令"""
        try:
            cmd = [
                self.cli_path,
                "call",
                service,
                method,
                "-a", json.dumps(args, ensure_ascii=False),
                "-o", "json",
            ]
            logger.info(f"执行美团CLI命令: {service}.{method}")
            logger.debug(f"参数: {args}")

            env = {
                "MEITUAN_ENTERPRISE_ID": self.enterprise_id,
                "MEITUAN_ACCESS_KEY": self.access_key,
                "MEITUAN_SECRET_KEY": self.secret_key,
            }
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env={**os.environ.copy(), **env},
            )

            if result.returncode != 0:
                error_msg = result.stderr or result.stdout
                logger.error(f"美团CLI执行失败: {error_msg}")
                raise MeituanAPIError(f"美团CLI调用失败: {error_msg}")

            try:
                response = json.loads(result.stdout)
                logger.debug(f"美团API响应: {response}")
                return response
            except json.JSONDecodeError as e:
                logger.error(f"JSON解析失败: {result.stdout}")
                raise MeituanAPIError(f"响应解析失败: {str(e)}")

        except subprocess.TimeoutExpired:
            logger.error(f"美团CLI超时: {service}.{method}")
            raise MeituanAPIError(f"API调用超时({timeout}秒)")
        except MeituanAPIError:
            raise
        except Exception as e:
            logger.error(f"美团CLI异常: {str(e)}")
            raise MeituanAPIError(f"API调用异常: {str(e)}")

    @staticmethod
    def _mock_order_response(booking_type: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """生成与真实下单一致结构的 mock 响应（DRY_RUN 用）"""
        order_id = f"DRY{booking_type[:2].upper()}{int(time.time() * 1000)}"
        result = {
            "orderId": order_id,
            "orderDetailUrl": f"https://pay.meituan.com/dryrun/{order_id}",
            "status": "DRY_RUN",
        }
        if extra:
            result.update(extra)
        return {
            "success": True,
            "result": result,
            "metadata": {"dry_run": True, "booking_type": booking_type},
        }

    def verify_credentials(self) -> bool:
        """通过查询接口验证美团凭据有效性"""
        try:
            self.search_flight(
                departure_city="深圳",
                arrival_city="北京",
                departure_date="2026-12-31",
            )
            return True
        except MeituanAPIError:
            return False

    # ==================== 机票 flight ====================

    def search_flight(
        self,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
        return_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """搜索航班（低价）"""
        args = {
            "departureCityName": departure_city,
            "arrivalCityName": arrival_city,
            "departureDate": departure_date,
        }
        if return_date:
            args["returnDate"] = return_date
        return self._execute_command("flight", "searchLowestPriceFlight", args)

    def multi_cabin_details(
        self,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
        flight_no: str,
    ) -> Dict[str, Any]:
        """查询舱位详情（拿 cabinPriceId）"""
        args = {
            "departureCityName": departure_city,
            "arrivalCityName": arrival_city,
            "departureDate": departure_date,
            "flightNo": flight_no,
        }
        return self._execute_command("flight", "multiCabinDetails", args)

    def save_flight_order(
        self,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
        flight_no: str,
        cabin_price_id: str,
        tourists: List[Dict[str, Any]],
        contact_tourist: Dict[str, Any],
    ) -> Dict[str, Any]:
        """创建机票订单（DRY_RUN 时返回 mock）"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实机票下单")
            return self._mock_order_response("flight", {
                "flightNo": flight_no,
                "departureCityName": departure_city,
                "arrivalCityName": arrival_city,
                "departureDate": departure_date,
            })

        args = {
            "departureCityName": departure_city,
            "arrivalCityName": arrival_city,
            "departureDate": departure_date,
            "flightNo": flight_no,
            "cabinPriceId": cabin_price_id,
            "tourists": tourists,
            "contactTourist": contact_tourist,
        }
        return self._execute_command("flight", "saveOrder", args, timeout=60)

    def cancel_flight_order(self, order_id: str) -> Dict[str, Any]:
        """取消机票订单"""
        if _is_dry_run():
            return {"success": True, "result": {"orderId": order_id, "status": "DRY_RUN_CANCELLED"}}
        return self._execute_command("flight", "cancelOrder", {"orderId": order_id})

    # ==================== 酒店 hotel ====================

    def search_hotel(
        self,
        city: str,
        check_in_date: str,
        check_out_date: str,
        keyword: Optional[str] = None,
        star_level: Optional[str] = None,
    ) -> Dict[str, Any]:
        """搜索酒店"""
        args = {
            "cityName": city,
            "checkIn": check_in_date,
            "checkOut": check_out_date,
        }
        if keyword:
            args["keyword"] = keyword
        if star_level:
            args["starLevel"] = star_level
        return self._execute_command("hotel", "meituan_hotel_search", args)

    def get_hotel_detail(
        self,
        hotel_id: Optional[str] = None,
        hotel_name: Optional[str] = None,
        check_in: Optional[str] = None,
        check_out: Optional[str] = None,
    ) -> Dict[str, Any]:
        """查询酒店详情（拿 preBookParam）"""
        if not hotel_id and not hotel_name:
            raise MeituanAPIError("hotel_id 或 hotel_name 必须二选一")
        args: Dict[str, Any] = {}
        if hotel_id:
            args["hotelId"] = hotel_id
        if hotel_name:
            args["hotelName"] = hotel_name
        if check_in:
            args["checkIn"] = check_in
        if check_out:
            args["checkOut"] = check_out
        return self._execute_command("hotel", "meituan_hotel_detail", args)

    def create_hotel_order(
        self,
        hotel_id: str,
        room_id: str,
        pre_book_param: str,
        check_in_date: str,
        check_out_date: str,
        room_count: int,
        room_guests: List[Dict[str, Any]],
        contact_name: str,
        contact_phone: str,
    ) -> Dict[str, Any]:
        """创建酒店订单"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实酒店下单")
            return self._mock_order_response("hotel", {
                "hotelId": hotel_id,
                "roomId": room_id,
                "checkInDate": check_in_date,
                "checkOutDate": check_out_date,
                "roomCount": room_count,
            })

        args = {
            "hotelId": hotel_id,
            "roomId": room_id,
            "preBookParam": pre_book_param,
            "checkInDate": check_in_date,
            "checkOutDate": check_out_date,
            "roomCount": room_count,
            "roomGuests": room_guests,
            "contactName": contact_name,
            "contactPhone": contact_phone,
        }
        return self._execute_command("hotel", "meituan_hotel_create_order", args, timeout=60)

    # ==================== 火车票 train ====================

    def search_train(
        self,
        departure_city: str,
        arrival_city: str,
        departure_date: str,
    ) -> Dict[str, Any]:
        """搜索火车票"""
        args = {
            "departureCityName": departure_city,
            "arrivalCityName": arrival_city,
            "departureDate": departure_date,
        }
        return self._execute_command("train", "searchLowestPriceTrain", args)

    def query_train_detail(
        self,
        departure_station: str,
        arrival_station: str,
        departure_date: str,
        train_num: str,
    ) -> Dict[str, Any]:
        """查询车次详情（拿 resId/price/departsDate）"""
        args = {
            "departureStationName": departure_station,
            "arrivalStationName": arrival_station,
            "departureDate": departure_date,
            "trainNum": train_num,
        }
        return self._execute_command("train", "queryTrainDetail", args)

    def book_train(
        self,
        resources: List[Dict[str, Any]],
        adult_tourists: List[Dict[str, Any]],
        contact: Dict[str, Any],
        accept_standing_ticket: bool = False,
    ) -> Dict[str, Any]:
        """火车票下单"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实火车票下单")
            return self._mock_order_response("train", {
                "resources": resources,
                "passengerCount": len(adult_tourists),
            })

        args = {
            "acceptStandingTicket": accept_standing_ticket,
            "adultTourists": adult_tourists,
            "contact": contact,
            "resources": resources,
        }
        return self._execute_command("train", "bookTrain", args, timeout=60)

    def cancel_train_order(self, order_id: str) -> Dict[str, Any]:
        """取消火车票订单"""
        if _is_dry_run():
            return {"success": True, "result": {"orderId": order_id, "status": "DRY_RUN_CANCELLED"}}
        return self._execute_command("train", "cancelOrder", {"orderId": order_id})

    # ==================== 门票 ticket ====================

    def search_ticket(
        self,
        city: Optional[str] = None,
        keyword: Optional[str] = None,
        category: Optional[str] = None,
        scenic_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """查询门票（兼容关键词与景点名）"""
        # 美团 ticket 服务的下单链路统一走 query_cheapest_tickets，scenic_name 优先
        args: Dict[str, Any] = {}
        if scenic_name:
            args["scenic_name"] = scenic_name
        elif keyword:
            args["scenic_name"] = keyword
        elif city:
            args["scenic_name"] = city
        else:
            raise MeituanAPIError("门票搜索需要提供 scenic_name / keyword / city 中至少一个")
        if category:
            args["category"] = category
        return self._execute_command("ticket", "query_cheapest_tickets", args)

    def create_ticket_order(
        self,
        product_id: int,
        resource_id: str,
        depart_date: str,
        adult_num: int,
        contact_name: str,
        contact_mobile: str,
        tourists: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """创建门票订单（tourists 列表至少含 1 人）"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实门票下单")
            return self._mock_order_response("ticket", {
                "productId": product_id,
                "resourceId": resource_id,
                "departDate": depart_date,
            })

        if not tourists:
            raise MeituanAPIError("门票下单至少需要 1 名乘客")

        args: Dict[str, Any] = {
            "product_id": product_id,
            "resource_id": resource_id,
            "depart_date": depart_date,
            "adult_num": adult_num,
            "contact_name": contact_name,
            "contact_mobile": contact_mobile,
        }
        # 美团 ticket 接口要求按 tourist_<n>_xxx 平铺
        for idx, t in enumerate(tourists, 1):
            args[f"tourist_{idx}_name"] = t.get("name")
            args[f"tourist_{idx}_mobile"] = t.get("mobile")
            args[f"tourist_{idx}_cert_type"] = t.get("cert_type", "身份证")
            args[f"tourist_{idx}_cert_no"] = t.get("cert_no")

        return self._execute_command("ticket", "create_ticket_order", args, timeout=60)

    # ==================== 邮轮 cruise ====================

    def search_cruise(
        self,
        departure_city: Optional[str] = None,
        departure_date_start: Optional[str] = None,
        departure_date_end: Optional[str] = None,
    ) -> Dict[str, Any]:
        """搜索邮轮"""
        args: Dict[str, Any] = {}
        if departure_city:
            args["departureCityName"] = departure_city
        if departure_date_start:
            args["departsDateBegin"] = departure_date_start
        if departure_date_end:
            args["departsDateEnd"] = departure_date_end
        return self._execute_command("cruise", "searchCruiseList", args)

    def save_cruise_order(
        self,
        product_id: str,
        departure_date: str,
        departure_city_name: str,
        duration: int,
        night: int,
        vendor_id: int,
        select_res: List[Dict[str, Any]],
        tourists: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """创建邮轮订单"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实邮轮下单")
            return self._mock_order_response("cruise", {
                "productId": product_id,
                "departureDate": departure_date,
            })

        args = {
            "productId": product_id,
            "departureDate": departure_date,
            "departureCityName": departure_city_name,
            "duration": duration,
            "night": night,
            "vendorId": vendor_id,
            "selectRes": select_res,
            "tourists": tourists,
        }
        return self._execute_command("cruise", "saveCruiseOrder", args, timeout=60)

    # ==================== 度假 holiday ====================

    def search_holiday(
        self,
        destination: Optional[str] = None,
        departure_city: Optional[str] = None,
        product_type: Optional[str] = None,
        keyword: Optional[str] = None,
        departs_date_begin: Optional[str] = None,
        departs_date_end: Optional[str] = None,
    ) -> Dict[str, Any]:
        """搜索度假产品"""
        args: Dict[str, Any] = {}
        if keyword:
            args["keyWord"] = keyword
        elif destination:
            args["keyWord"] = destination
        if departure_city:
            args["departCityName"] = departure_city
        if product_type:
            args["queryTypeName"] = product_type
        if departs_date_begin and departs_date_end:
            args["departsDateBegin"] = departs_date_begin
            args["departsDateEnd"] = departs_date_end
        return self._execute_command("holiday", "searchHolidayList", args)

    def save_holiday_order(
        self,
        product_id: str,
        depart_date: str,
        depart_city_name: str,
        duration: int,
        tourists: List[Dict[str, Any]],
        night: Optional[int] = None,
        trace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """创建度假订单"""
        if _is_dry_run():
            logger.warning("[DRY_RUN] 跳过真实度假下单")
            return self._mock_order_response("holiday", {
                "productId": product_id,
                "departDate": depart_date,
            })

        args: Dict[str, Any] = {
            "productId": product_id,
            "departDate": depart_date,
            "departCityName": depart_city_name,
            "duration": duration,
            "tourists": tourists,
        }
        if night is not None:
            args["night"] = night
        if trace_id:
            args["traceId"] = trace_id
        return self._execute_command("holiday", "saveHolidayOrder", args, timeout=60)
