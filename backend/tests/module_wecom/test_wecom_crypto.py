"""企微回调签名校验与 AES-256-CBC 加解密测试。"""

import base64

import pytest

from module_wecom.crypto import (
    WeComCryptoError,
    decrypt,
    encrypt,
    parse_callback_message,
    verify_signature,
    verify_url,
)

# 43 位 EncodingAESKey（base64 后正好 32 字节）
AES_KEY = 'abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG'
TOKEN = 'test_token'
CORP_ID = 'ww_test_corp'


def _signature(token: str, ts: str, nonce: str, encrypt: str) -> str:
    import hashlib

    return hashlib.sha1(''.join(sorted([token, ts, nonce, encrypt])).encode()).hexdigest()


def test_aes_key_length():
    assert len(base64.b64decode(AES_KEY + '=')) == 32


def test_encrypt_decrypt_roundtrip():
    plaintext = '<xml><Event>template_card_event</Event></xml>'
    encrypted = encrypt(AES_KEY, CORP_ID, plaintext)
    decrypted, receive_id = decrypt(AES_KEY, encrypted)
    assert decrypted == plaintext
    assert receive_id == CORP_ID


def test_signature_verify():
    ts, nonce, msg = '123456', 'nonce123', 'encrypted_msg'
    sig = _signature(TOKEN, ts, nonce, msg)
    assert verify_signature(TOKEN, ts, nonce, msg, sig) is True
    assert verify_signature(TOKEN, ts, nonce, msg, 'bad') is False
    assert verify_signature('', ts, nonce, msg, sig) is False


def test_verify_url():
    echostr = encrypt(AES_KEY, CORP_ID, 'hello_echostr')
    ts, nonce = '1700000000', 'abc'
    sig = _signature(TOKEN, ts, nonce, echostr)
    assert verify_url(TOKEN, AES_KEY, ts, nonce, echostr, sig) == 'hello_echostr'
    with pytest.raises(WeComCryptoError):
        verify_url(TOKEN, AES_KEY, ts, nonce, echostr, 'wrong_signature')


def test_decrypt_bad_key():
    with pytest.raises(WeComCryptoError):
        decrypt('badkey', 'AAAA')


def test_parse_callback_message_xml_and_json():
    xml = '<xml><Event>template_card_event</Event><TaskId>action_1</TaskId></xml>'
    parsed = parse_callback_message(xml)
    assert parsed['Event'] == 'template_card_event'
    assert parsed['TaskId'] == 'action_1'
    json_msg = '{"event": "template_card_event", "task_id": "action_2"}'
    assert parse_callback_message(json_msg)['task_id'] == 'action_2'
    assert parse_callback_message('') == {}
