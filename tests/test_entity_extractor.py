"""
EntityExtractor 单元测试
"""
import pytest
from datetime import date
from services.entity_extractor import EntityExtractor


@pytest.fixture
def extractor():
    return EntityExtractor()


# 固定参考日期（2026-06-29 周一）
REF = date(2026, 6, 29)


class TestExtractDate:

    def test_absolute_dash(self, extractor):
        assert extractor.extract_date("2026-07-01", REF) == "2026-07-01"

    def test_absolute_slash(self, extractor):
        assert extractor.extract_date("2026/07/01", REF) == "2026-07-01"

    def test_today(self, extractor):
        assert extractor.extract_date("今天", REF) == "2026-06-29"

    def test_tomorrow(self, extractor):
        assert extractor.extract_date("明天", REF) == "2026-06-30"

    def test_day_after_tomorrow(self, extractor):
        assert extractor.extract_date("后天", REF) == "2026-07-01"

    def test_three_days_later(self, extractor):
        assert extractor.extract_date("大后天", REF) == "2026-07-02"

    def test_next_monday(self, extractor):
        # REF 是周一，下周一应 +7
        assert extractor.extract_date("下周一", REF) == "2026-07-06"

    def test_this_friday(self, extractor):
        # 本周五：REF 周一(0)，周五(4) → +4
        assert extractor.extract_date("周五", REF) == "2026-07-03"

    def test_month_day(self, extractor):
        assert extractor.extract_date("7月1日", REF) == "2026-07-01"

    def test_month_day_no_suffix(self, extractor):
        assert extractor.extract_date("7月1号", REF) == "2026-07-01"

    def test_slash_month_day(self, extractor):
        assert extractor.extract_date("7/15", REF) == "2026-07-15"

    def test_day_only(self, extractor):
        assert extractor.extract_date("30号", REF) == "2026-06-30"

    def test_invalid_returns_none(self, extractor):
        assert extractor.extract_date("不是日期", REF) is None

    def test_empty_returns_none(self, extractor):
        assert extractor.extract_date("", REF) is None


class TestNormalizeCity:

    def test_alias_didu(self, extractor):
        assert extractor.normalize_city("帝都") == "北京"

    def test_alias_jiangcheng(self, extractor):
        assert extractor.normalize_city("江城") == "武汉"

    def test_standard_name_unchanged(self, extractor):
        assert extractor.normalize_city("深圳") == "深圳"

    def test_unknown_city_returned_as_is(self, extractor):
        assert extractor.normalize_city("新星城") == "新星城"

    def test_strips_whitespace(self, extractor):
        assert extractor.normalize_city("  上海  ") == "上海"


class TestExtractCount:

    def test_integer(self, extractor):
        assert extractor.extract_count(2) == 2

    def test_string_digit(self, extractor):
        assert extractor.extract_count("3人") == 3

    def test_chinese_two(self, extractor):
        assert extractor.extract_count("两人") == 2

    def test_chinese_three(self, extractor):
        assert extractor.extract_count("三名乘客") == 3

    def test_zero_returns_none(self, extractor):
        assert extractor.extract_count(0) is None

    def test_invalid_returns_none(self, extractor):
        assert extractor.extract_count("未知") is None


class TestNormalizeSeat:

    def test_economy_chinese(self, extractor):
        assert extractor.normalize_seat("经济舱") == "economy"

    def test_business_chinese(self, extractor):
        assert extractor.normalize_seat("商务舱") == "business"

    def test_first_class_train(self, extractor):
        assert extractor.normalize_seat("一等座") == "first_class"

    def test_unknown_returns_as_is(self, extractor):
        assert extractor.normalize_seat("特等座") == "特等座"


class TestNormalize:

    def test_full_normalize(self, extractor):
        entities = {
            "departure_city": "帝都",
            "arrival_city": "魔都",
            "departure_date": "明天",
            "passenger_count": "两人",
            "seat_type": "经济舱",
        }
        result = extractor.normalize(entities, reference_date=REF)
        assert result["departure_city"] == "北京"
        assert result["arrival_city"] == "上海"
        assert result["departure_date"] == "2026-06-30"
        assert result["passenger_count"] == 2
        assert result["seat_type"] == "economy"

    def test_unrecognized_date_preserved(self, extractor):
        entities = {"departure_date": "三天后"}
        result = extractor.normalize(entities, reference_date=REF)
        # 无法解析，保留原值
        assert result["departure_date"] == "三天后"

    def test_hotel_star_normalization(self, extractor):
        entities = {"hotel_star": "4星"}
        result = extractor.normalize(entities, reference_date=REF)
        assert result["hotel_star"] == 4
