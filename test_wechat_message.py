"""
测试微信消息处理
"""
import sys
import os
from pathlib import Path

# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent))

# 设置 UTF-8 输出编码（Windows 环境）
if os.name == 'nt':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

# 加载环境变量
from dotenv import load_dotenv
load_dotenv()

import requests
import json

# 测试用户ID（需要先在管理后台创建账户）
TEST_USER_ID = "test_user_wechat_001"

def test_message(message: str):
    """测试发送微信消息"""
    url = "http://localhost:8000/api/v1/wechat/message"

    payload = {
        "user_id": TEST_USER_ID,
        "content": message,
        "session_id": "test_session_001"
    }

    print(f"\n{'='*60}")
    print(f"发送消息: {message}")
    print(f"{'='*60}")

    try:
        response = requests.post(url, json=payload, timeout=30)

        if response.status_code == 200:
            result = response.json()
            print(f"\n✅ 响应成功:")
            print(f"   意图: {result.get('intent', 'unknown')}")
            print(f"   回复: {result.get('reply', '')}")
            print(f"   状态: {'成功' if result.get('success') else '失败'}")
        else:
            print(f"\n❌ 请求失败: {response.status_code}")
            print(f"   错误: {response.text}")

    except requests.exceptions.ConnectionError:
        print("\n❌ 连接失败: 后端服务未启动")
        print("   请先运行: python main.py")
    except Exception as e:
        print(f"\n❌ 错误: {str(e)}")


if __name__ == "__main__":
    # 测试各种消息
    test_message("你好")
    test_message("查询余额")
    test_message("帮我查 6 月 25 日深圳到北京的机票")
