"""
测试 Claude 意图识别服务
"""
import os
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv
load_dotenv()

from services.intent_service import IntentService


def test_flight_search():
    """测试机票查询意图识别"""
    print("\n=== 测试：机票查询 ===")

    service = IntentService()

    # 测试用例1: 完整信息
    result = service.parse_intent("帮我查明天从深圳到北京的机票")
    print(f"输入: 帮我查明天从深圳到北京的机票")
    print(f"意图: {result.intent}")
    print(f"实体: {result.entities}")
    print(f"置信度: {result.confidence}")
    print(f"需要澄清: {result.clarification_needed}")

    # 测试用例2: 信息不完整
    result = service.parse_intent("我想订机票")
    print(f"\n输入: 我想订机票")
    print(f"意图: {result.intent}")
    print(f"实体: {result.entities}")
    print(f"需要澄清: {result.clarification_needed}")
    print(f"澄清问题: {result.clarification_question}")


def test_hotel_search():
    """测试酒店查询意图识别"""
    print("\n=== 测试：酒店查询 ===")

    service = IntentService()

    result = service.parse_intent("北京6月25日到27日的四星酒店")
    print(f"输入: 北京6月25日到27日的四星酒店")
    print(f"意图: {result.intent}")
    print(f"实体: {result.entities}")
    print(f"置信度: {result.confidence}")


def test_multi_turn():
    """测试多轮对话上下文"""
    print("\n=== 测试：多轮对话 ===")

    service = IntentService()

    # 第一轮
    result1 = service.parse_intent("我要查机票")
    print(f"第1轮 - 输入: 我要查机票")
    print(f"意图: {result1.intent}, 需要澄清: {result1.clarification_needed}")

    # 第二轮：提供上下文
    context = {
        "entities": {"intent": "flight_search"},
        "history": [
            {"role": "user", "content": "我要查机票"},
            {"role": "assistant", "content": "请问出发城市和目的地是？"}
        ]
    }
    result2 = service.parse_intent("深圳到北京", context)
    print(f"\n第2轮 - 输入: 深圳到北京")
    print(f"实体: {result2.entities}")

    # 第三轮
    context["entities"].update(result2.entities)
    context["history"].extend([
        {"role": "user", "content": "深圳到北京"},
        {"role": "assistant", "content": "请问出发日期？"}
    ])
    result3 = service.parse_intent("明天", context)
    print(f"\n第3轮 - 输入: 明天")
    print(f"实体: {result3.entities}")


def test_fallback():
    """测试降级模式"""
    print("\n=== 测试：降级模式 ===")

    # 模拟 API 失败
    service = IntentService()
    service.client = None  # 强制触发降级

    result = service.parse_intent("查机票")
    print(f"输入: 查机票")
    print(f"意图: {result.intent} (降级识别)")
    print(f"置信度: {result.confidence}")


if __name__ == "__main__":
    try:
        # 检查环境变量
        if not os.getenv("ANTHROPIC_API_KEY"):
            print("❌ 错误: 未配置 ANTHROPIC_API_KEY")
            print("请在 .env 文件中添加: ANTHROPIC_API_KEY=your_key")
            sys.exit(1)

        print("🚀 开始测试 Claude 意图识别服务\n")

        test_flight_search()
        test_hotel_search()
        test_multi_turn()
        test_fallback()

        print("\n✅ 所有测试完成")

    except Exception as e:
        print(f"\n❌ 测试失败: {str(e)}")
        import traceback
        traceback.print_exc()
