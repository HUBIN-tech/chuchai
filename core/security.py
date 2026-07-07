"""
AES-256加密服务模块

用于加密存储敏感信息（如美团 accessKey/secretKey）
"""
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import padding
import base64
import os


class EncryptionService:
    """AES-256加密服务"""

    def __init__(self, key: str = None):
        """
        初始化加密服务

        Args:
            key: 32字节密钥（256位），从环境变量获取
        """
        if key is None:
            key = os.getenv("ENCRYPTION_KEY")
            if not key:
                raise ValueError("ENCRYPTION_KEY not found in environment variables")

        # 确保key是32字节
        self.key = key.encode('utf-8')[:32].ljust(32, b'0')

    def encrypt(self, plain_text: str) -> str:
        """
        加密文本

        Args:
            plain_text: 明文字符串

        Returns:
            Base64编码的密文
        """
        # 生成随机IV（16字节）
        iv = os.urandom(16)

        # 创建加密器
        cipher = Cipher(
            algorithms.AES(self.key),
            modes.CBC(iv),
            backend=default_backend()
        )
        encryptor = cipher.encryptor()

        # PKCS7填充
        padder = padding.PKCS7(128).padder()
        padded_data = padder.update(plain_text.encode('utf-8')) + padder.finalize()

        # 加密
        cipher_text = encryptor.update(padded_data) + encryptor.finalize()

        # 将IV和密文组合后Base64编码
        result = base64.b64encode(iv + cipher_text).decode('utf-8')
        return result

    def decrypt(self, encrypted_text: str) -> str:
        """
        解密文本

        Args:
            encrypted_text: Base64编码的密文

        Returns:
            明文字符串
        """
        # Base64解码
        encrypted_data = base64.b64decode(encrypted_text.encode('utf-8'))

        # 分离IV和密文
        iv = encrypted_data[:16]
        cipher_text = encrypted_data[16:]

        # 创建解密器
        cipher = Cipher(
            algorithms.AES(self.key),
            modes.CBC(iv),
            backend=default_backend()
        )
        decryptor = cipher.decryptor()

        # 解密
        padded_plain_text = decryptor.update(cipher_text) + decryptor.finalize()

        # 去除PKCS7填充
        unpadder = padding.PKCS7(128).unpadder()
        plain_text = unpadder.update(padded_plain_text) + unpadder.finalize()

        return plain_text.decode('utf-8')


# 全局加密服务实例（延迟初始化）
_encryption_service = None


def get_encryption_service() -> EncryptionService:
    """获取全局加密服务实例"""
    global _encryption_service
    if _encryption_service is None:
        _encryption_service = EncryptionService()
    return _encryption_service
