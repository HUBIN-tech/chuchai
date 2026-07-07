"""自定义异常类"""


class BusinessTripException(Exception):
    """业务异常基类"""
    pass


class AccountNotFoundError(BusinessTripException):
    """账户不存在异常"""
    pass


class DuplicateAccountError(BusinessTripException):
    """账户已存在异常"""
    pass


class AccountDisabledError(BusinessTripException):
    """账户已禁用异常"""
    pass


class MeituanAPIError(BusinessTripException):
    """美团API调用异常"""
    pass


class EncryptionError(BusinessTripException):
    """加密/解密异常"""
    pass


class InvalidCredentialError(BusinessTripException):
    """无效的美团凭据异常（企业ID/accessKey/secretKey）"""
    pass
