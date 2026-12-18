# -*- coding: utf-8 -*-
"""凭据加解密：DPAPI 保护/解保护、AES-GCM 信封、密钥派生与缓存读写。"""

import base64
import ctypes
import hashlib
import json
import os
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import base as _state
from .base import CACHE_FILE, _DRIFT_MARKERS, _BLOB, _c, _k

def _key_from_payload(payload):
    try:
        if len(base64.b64decode(payload, validate=True)) != 32:
            return None
    except Exception:
        return None
    return hashlib.sha256(payload).digest()

def _key_id(key):
    return hashlib.sha256(key).hexdigest()[:16]

def _protect(raw):
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    src = _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = _BLOB()
    if not _c.CryptProtectData(ctypes.byref(src), u'WBCheckinKey', None, None, None, 0, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return bytes(bytearray(out.pbData[:out.cbData]))
    finally:
        _k.LocalFree(out.pbData)

def _unprotect(raw):
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    src = _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = _BLOB()
    if not _c.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return bytes(bytearray(out.pbData[:out.cbData]))
    finally:
        _k.LocalFree(out.pbData)

def _load_key(key_id):
    try:
        with open(CACHE_FILE, 'r', encoding='utf-8') as f:
            obj = json.load(f)
        if obj.get('keyId') != key_id:
            return None
        key = _unprotect(base64.b64decode(obj['protected']))
        if len(key) != 32 or _key_id(key) != key_id:
            return None
        return key
    except Exception:
        return None

def _save_key(key_id, key):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        blob = base64.b64encode(_protect(key)).decode('ascii')
        tmp = CACHE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'keyId': key_id, 'protected': blob}, f)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass

def _aad(key_id):

    def lp(value):
        raw = value.encode() if isinstance(value, str) else value
        return len(raw).to_bytes(4, 'big') + raw
    return b'WB-AAD\x00' + b'\x01' + lp('WBEV1') + lp('sym-v1') + 1 .to_bytes(4, 'big') + lp(key_id) + b'\x02\x00\x00'

def _envelope(field):
    if not isinstance(field, dict) or field.get('$wbEncrypted') != 1:
        raise RuntimeError('登录态字段不是 $wbEncrypted 加密信封')
    raw = field['envelope']
    try:
        return json.loads(raw)
    except Exception:
        return json.loads(base64.b64decode(raw).decode('utf-8'))

def _decrypt(field, key):
    env = _envelope(field)
    if env.get('suite') != 1 or env.get('keyId') != _key_id(key):
        raise RuntimeError('加密套件或密钥标识不匹配')
    body = base64.b64decode(env['ciphertext']) + base64.b64decode(env['authTag'])
    try:
        plain = AESGCM(key).decrypt(base64.b64decode(env['nonce']), body, _aad(env['keyId']))
    except InvalidTag as exc:
        # AEAD 认证失败＝密钥/信封协议漂移的具体形态：包装成既有 drift 文案，
        # 使 get_identity 的 _is_protocol_drift 判据命中并触发内存 JWT 降级。
        raise RuntimeError(_DRIFT_MARKERS[0]) from exc
    return plain.decode('utf-8')

__all__ = ['_key_from_payload', '_key_id', '_protect', '_unprotect', '_load_key', '_save_key', '_aad', '_envelope', '_decrypt']
