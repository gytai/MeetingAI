"""企业微信回调加解密（SHA1 签名 + AES-256-CBC）。

严格遵循企微回调协议：
- AESKey = Base64Decode(EncodingAESKey + '=')（32 字节）
- IV = AESKey[:16]
- CBC 模式 + PKCS7（block_size=32）填充
- 明文 = 16 字节随机串 + 4 字节大端网络序消息长度 + msg + receiveid(corp_id)
- 签名 = SHA1(sort(token, timestamp, nonce, msg_encrypt) 拼接)

仅依赖已安装的 cryptography，不新增第三方依赖。
"""

from __future__ import annotations

import base64
import hashlib
import os
import struct
import xml.etree.ElementTree as ET
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class WeComCryptoError(ValueError):
    """企微回调加解密异常。"""


def _sha1(*parts: str) -> str:
    joined = ''.join(sorted(parts))
    return hashlib.sha1(joined.encode('utf-8')).hexdigest()


def verify_signature(token: str, timestamp: str, nonce: str, msg_encrypt: str, signature: str) -> bool:
    """校验企微回调 URL 签名（SHA1）。"""
    if not token or not signature:
        return False
    expected = _sha1(token, str(timestamp), str(nonce), str(msg_encrypt))
    return expected == str(signature).strip()


def _derive_aes_key(encoding_aes_key: str) -> bytes:
    import binascii

    try:
        key = base64.b64decode((encoding_aes_key or '').strip() + '=')
    except (binascii.Error, ValueError) as exc:
        raise WeComCryptoError(f'EncodingAESKey 非法：base64 解码失败（{exc}）') from exc
    if len(key) != 32:
        raise WeComCryptoError('EncodingAESKey 非法：解码后必须为 32 字节')
    return key


def _pkcs7_pad(data: bytes) -> bytes:
    padder = padding.PKCS7(32 * 8).padder()
    return padder.update(data) + padder.finalize()


def _pkcs7_unpad(data: bytes) -> bytes:
    unpadder = padding.PKCS7(32 * 8).unpadder()
    return unpadder.update(data) + unpadder.finalize()


def encrypt(encoding_aes_key: str, receive_id: str, plaintext: str) -> str:
    """加密明文消息为企微回调 msg_encrypt（base64 字符串）。"""
    aes_key = _derive_aes_key(encoding_aes_key)
    iv = aes_key[:16]
    msg = plaintext.encode('utf-8')
    random_prefix = os.urandom(16)
    raw = random_prefix + struct.pack('>I', len(msg)) + msg + receive_id.encode('utf-8')
    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(_pkcs7_pad(raw)) + encryptor.finalize()
    return base64.b64encode(encrypted).decode('utf-8')


def decrypt(encoding_aes_key: str, msg_encrypt: str) -> tuple[str, str]:
    """解密企微回调 msg_encrypt，返回 (明文消息, receive_id/corp_id)。"""
    aes_key = _derive_aes_key(encoding_aes_key)
    iv = aes_key[:16]
    try:
        cipher_text = base64.b64decode(msg_encrypt)
        cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
        decryptor = cipher.decryptor()
        raw = _pkcs7_unpad(decryptor.update(cipher_text) + decryptor.finalize())
    except Exception as exc:  # noqa: BLE001
        raise WeComCryptoError(f'企微回调解密失败：{exc}') from exc
    if len(raw) < 20:
        raise WeComCryptoError('企微回调密文长度非法')
    msg_len = struct.unpack('>I', raw[16:20])[0]
    msg = raw[20 : 20 + msg_len].decode('utf-8', errors='replace')
    receive_id = raw[20 + msg_len :].decode('utf-8', errors='replace')
    return msg, receive_id


def verify_url(token: str, encoding_aes_key: str, timestamp: str, nonce: str, echostr: str, signature: str) -> str:
    """企微回调 URL 验证：验签通过后解密 echostr 返回明文（纯文本）。"""
    if not verify_signature(token, timestamp, nonce, echostr, signature):
        raise WeComCryptoError('回调签名校验失败')
    plaintext, _receive_id = decrypt(encoding_aes_key, echostr)
    return plaintext


def parse_callback_message(xml_or_json: str) -> dict[str, Any]:
    """把解密后的回调明文（XML 或 JSON）解析为字典。"""
    text = (xml_or_json or '').strip()
    if not text:
        return {}
    if text.startswith('{'):
        import json

        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else {}
        except (ValueError, TypeError):
            return {}
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return {}
    result: dict[str, Any] = {}
    for child in root:
        value = (child.text or '').strip()
        if child.tag in result:
            existing = result[child.tag]
            result[child.tag] = existing + [value] if isinstance(existing, list) else [existing, value]
        else:
            result[child.tag] = value
    return result
