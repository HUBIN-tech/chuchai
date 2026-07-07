"""
生成AES-256加密密钥

仅在系统初始化时运行一次
"""
import secrets


def generate_encryption_key():
    """生成256位（32字节）随机密钥"""
    key = secrets.token_hex(32)  # 生成64个十六进制字符（32字节）
    return key


if __name__ == "__main__":
    key = generate_encryption_key()
    print("=" * 70)
    print("生成的加密密钥（请保存到.env文件）：")
    print("=" * 70)
    print(f"\nENCRYPTION_KEY={key}\n")
    print("=" * 70)
    print("警告：此密钥非常重要，丢失后无法解密已有数据！")
    print("请妥善保管，不要提交到代码仓库！")
    print("=" * 70)
