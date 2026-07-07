"""
实体提取与归一化

对 Claude 返回的实体做后置标准化：
- 相对日期 -> 绝对日期 (YYYY-MM-DD)
- 城市名别名 -> 标准名
- 人数/星级/舱位归一化
"""
import re
import logging
from datetime import datetime, date, timedelta
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# 城市别名映射（别名 -> 标准名）
_CITY_ALIASES: Dict[str, str] = {
    # 直辖市
    "北京": "北京", "帝都": "北京", "京": "北京",
    "上海": "上海", "沪": "上海", "魔都": "上海",
    "天津": "天津", "津": "天津",
    "重庆": "重庆", "渝": "重庆",
    # 广东
    "广州": "广州", "穗": "广州",
    "深圳": "深圳",
    "东莞": "东莞",
    "佛山": "佛山",
    "珠海": "珠海",
    # 华东
    "南京": "南京", "金陵": "南京",
    "杭州": "杭州",
    "苏州": "苏州",
    "宁波": "宁波",
    "合肥": "合肥",
    "无锡": "无锡",
    "南通": "南通",
    "厦门": "厦门",
    "福州": "福州",
    # 华中
    "武汉": "武汉", "江城": "武汉",
    "长沙": "长沙",
    "郑州": "郑州",
    "南昌": "南昌",
    # 西部
    "成都": "成都", "蓉城": "成都",
    "西安": "西安", "长安": "西安",
    "昆明": "昆明",
    "贵阳": "贵阳",
    "兰州": "兰州",
    "西宁": "西宁",
    "乌鲁木齐": "乌鲁木齐", "乌市": "乌鲁木齐",
    "拉萨": "拉萨",
    "呼和浩特": "呼和浩特", "呼市": "呼和浩特",
    # 东北
    "沈阳": "沈阳",
    "大连": "大连",
    "哈尔滨": "哈尔滨", "哈市": "哈尔滨",
    "长春": "长春",
    # 华北
    "太原": "太原",
    "石家庄": "石家庄",
    "济南": "济南",
    "青岛": "青岛",
    "烟台": "烟台",
    # 华南
    "南宁": "南宁",
    "海口": "海口",
    "三亚": "三亚",
    # 特别行政区
    "香港": "香港", "港": "香港", "HK": "香港",
    "澳门": "澳门", "澳": "澳门",
}

# 星期中文映射
_WEEKDAY_ZH: Dict[str, int] = {
    "周一": 0, "星期一": 0, "礼拜一": 0,
    "周二": 1, "星期二": 1, "礼拜二": 1,
    "周三": 2, "星期三": 2, "礼拜三": 2,
    "周四": 3, "星期四": 3, "礼拜四": 3,
    "周五": 4, "星期五": 4, "礼拜五": 4,
    "周六": 5, "星期六": 5, "礼拜六": 5,
    "周日": 6, "星期日": 6, "周天": 6, "礼拜天": 6, "礼拜日": 6,
}

# 舱位别名
_SEAT_ALIASES: Dict[str, str] = {
    "经济舱": "economy", "经济": "economy", "普通舱": "economy",
    "商务舱": "business", "商务": "business",
    "头等舱": "first", "头等": "first",
    "一等座": "first_class", "一等": "first_class",
    "二等座": "second_class", "二等": "second_class",
    "高铁": "second_class",
}


class EntityExtractor:
    """实体提取与归一化"""

    def normalize(self, entities: Dict[str, Any], reference_date: Optional[date] = None) -> Dict[str, Any]:
        """
        对意图识别返回的实体字典做全量归一化。

        Args:
            entities: Claude 返回的原始实体字典
            reference_date: 相对日期的参考基准，默认今天

        Returns:
            归一化后的实体字典（原地修改副本）
        """
        ref = reference_date or date.today()
        result = dict(entities)

        # 日期字段归一化
        date_fields = [
            "departure_date", "return_date", "checkin_date", "checkout_date"
        ]
        for field in date_fields:
            if result.get(field):
                normalized = self.extract_date(str(result[field]), ref)
                if normalized:
                    result[field] = normalized
                else:
                    logger.warning(f"日期解析失败，保留原值: {field}={result[field]}")

        # 城市归一化
        for field in ("departure_city", "arrival_city"):
            if result.get(field):
                result[field] = self.normalize_city(str(result[field]))

        # 人数归一化
        for field in ("passenger_count", "room_count"):
            if result.get(field) is not None:
                count = self.extract_count(result[field])
                if count is not None:
                    result[field] = count

        # 舱位归一化
        if result.get("seat_type"):
            result["seat_type"] = self.normalize_seat(str(result["seat_type"]))

        # 酒店星级归一化（确保是整数 3/4/5）
        if result.get("hotel_star") is not None:
            star = self._parse_star(result["hotel_star"])
            if star:
                result["hotel_star"] = star

        return result

    def extract_date(self, text: str, reference_date: Optional[date] = None) -> Optional[str]:
        """
        解析日期文本并返回 YYYY-MM-DD 格式。

        支持：
        - "2026-06-25"、"2026/06/25"（已是绝对日期，直接返回）
        - "明天"、"后天"、"大后天"
        - "下周一" ~ "下周日"
        - "这周一" ~ "这周日"
        - "6月25日"、"6月25号"、"6/25"
        - "25日"、"25号"（当月）
        """
        if not text:
            return None
        text = text.strip()
        ref = reference_date or date.today()

        # 已是 YYYY-MM-DD 格式
        m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", text)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
            except ValueError:
                pass

        # 相对日期（大后天必须排在后天之前，防止子串误匹配）
        relative_map = {
            "今天": 0, "今日": 0,
            "明天": 1, "明日": 1,
            "大后天": 3,
            "后天": 2, "后日": 2,
        }
        for kw, delta in relative_map.items():
            if kw in text:
                return (ref + timedelta(days=delta)).strftime("%Y-%m-%d")

        # 下周/下个周（先检测，防止"下周一"被后面的"周一"分支误命中）
        for kw, weekday in _WEEKDAY_ZH.items():
            if f"下{kw}" in text or f"下个{kw}" in text:
                days_ahead = weekday - ref.weekday() + 7
                if days_ahead <= 0:
                    days_ahead += 7
                return (ref + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

        # 这周/周X（不带"下"前缀）
        for kw, weekday in _WEEKDAY_ZH.items():
            if kw in text:
                days_ahead = weekday - ref.weekday()
                if days_ahead < 0:
                    days_ahead += 7
                return (ref + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

        # X月Y日/号
        m = re.search(r"(\d{1,2})月(\d{1,2})[日号]?", text)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            year = ref.year
            try:
                d = date(year, month, day)
                if d < ref:
                    d = date(year + 1, month, day)
                return d.strftime("%Y-%m-%d")
            except ValueError:
                pass

        # X/Y（月/日）
        m = re.match(r"^(\d{1,2})/(\d{1,2})$", text)
        if m:
            month, day = int(m.group(1)), int(m.group(2))
            year = ref.year
            try:
                d = date(year, month, day)
                if d < ref:
                    d = date(year + 1, month, day)
                return d.strftime("%Y-%m-%d")
            except ValueError:
                pass

        # 仅日期号（如"25号"）
        m = re.match(r"^(\d{1,2})[日号]?$", text)
        if m:
            day = int(m.group(1))
            try:
                d = date(ref.year, ref.month, day)
                if d < ref:
                    # 跨月
                    if ref.month == 12:
                        d = date(ref.year + 1, 1, day)
                    else:
                        d = date(ref.year, ref.month + 1, day)
                return d.strftime("%Y-%m-%d")
            except ValueError:
                pass

        logger.debug(f"日期无法解析: {text!r}")
        return None

    def extract_city(self, text: str) -> Tuple[Optional[str], Optional[str]]:
        """
        从文本提取出发城市和目的地城市对。

        Returns:
            (departure_city, arrival_city)，任一可为 None
        """
        # "从A到B" / "A到B" / "A飞B" / "A-B"
        patterns = [
            r"从(.{2,5})[到飞去前往]\s*(.{2,5})",
            r"(.{2,5})\s*[→\-—]\s*(.{2,5})",
            r"(.{2,5})\s*到\s*(.{2,5})",
        ]
        for pat in patterns:
            m = re.search(pat, text)
            if m:
                dep = self.normalize_city(m.group(1).strip("的 "))
                arr = self.normalize_city(m.group(2).strip("的 "))
                return dep, arr

        # 仅目的地（"去北京"、"北京"）
        m = re.search(r"去\s*(.{2,5})", text)
        if m:
            return None, self.normalize_city(m.group(1).strip())

        return None, None

    def normalize_city(self, text: str) -> str:
        """城市名标准化：查别名表，无命中则返回原值去除空格。"""
        text = text.strip()
        return _CITY_ALIASES.get(text, text)

    def extract_count(self, value: Any) -> Optional[int]:
        """提取人数/数量，支持整数、字符串数字、中文数字。"""
        if isinstance(value, int):
            return value if value > 0 else None
        text = str(value).strip()
        # 阿拉伯数字
        m = re.search(r"\d+", text)
        if m:
            n = int(m.group())
            return n if n > 0 else None
        # 中文数字（1-9）
        zh_map = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4,
                  "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
        for k, v in zh_map.items():
            if k in text:
                return v
        return None

    def normalize_seat(self, text: str) -> str:
        """舱位类型标准化，无命中返回原值。"""
        text = text.strip()
        return _SEAT_ALIASES.get(text, text)

    def _parse_star(self, value: Any) -> Optional[int]:
        """酒店星级：返回 3/4/5，其他值返回 None。"""
        try:
            star = int(str(value).replace("星", "").strip())
            if star in (3, 4, 5):
                return star
        except (ValueError, TypeError):
            pass
        return None
