# -*- coding: utf-8 -*-
"""凭据对外 API：路由解密、令牌到期、身份读取、刷新令牌与会话写回。"""

import json
import os
import time
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import base as _state
from .base import AUTH_FILE, base64

from . import crypto, scan

def route_a():
    with open(AUTH_FILE, 'r', encoding='utf-8-sig') as f:
        obj = json.load(f)
    auth = obj.get('auth') or {}
    expires_at = auth.get('expiresAt') or 0
    if expires_at and expires_at / 1000 <= time.time():
        raise RuntimeError('主登录态已过期，拒绝发放过期令牌')
    key_id = crypto._envelope(auth['accessToken'])['keyId']
    key = scan._find_key(key_id)
    if key is None:
        raise RuntimeError('未能取得 at-rest 密钥（%s；请确认客户端进程可被发现并保持运行）' % _state._LAST_PROC_DIAG)
    token = crypto._decrypt(auth['accessToken'], key)
    uid = (obj.get('account') or {}).get('uid') or ''
    domain = auth.get('domain') or 'www.workbuddy.cn'
    return (token, uid, domain)

def token_expiry(cfg):
    """返回登录令牌到期毫秒时间戳（auth.expiresAt）；读取失败返回 0。

    只读登录态明文字段，不解密令牌、不发网络请求——供到期预警判断
    剩余天数。真正的服务端有效性由 payload 的状态查询 401/403 判定。
    """
    try:
        with open(AUTH_FILE, 'r', encoding='utf-8-sig') as f:
            obj = json.load(f)
        return (obj.get('auth') or {}).get('expiresAt') or 0
    except Exception:
        return 0

def get_identity():
    """凭证双通道：主路 DPAPI 自解；协议漂移时降级提取内存明文 JWT。

    主路：DPAPI 缓存 → 进程内存扫描取 atRestSecretKey → AES-GCM 自解。
    降级：仅当主路抛协议漂移类错误（套件/keyId 不符、信封格式变更）时，
          从客户端进程内存直接取明文 JWT——完全绕开加密信封协议，客户端
          升级加密方案不再导致签到失败。其它错误（过期/无密钥/文件读失败）
          原样抛出，不降级、不掩盖真问题。
    原 CDP 兜底（route_b）已于 v3.2.0 退役——其触发前提（客户端以
    --remote-debugging-port 启动）在正常部署中从不成立。
    """
    try:
        token, uid, domain = route_a()
        _state._LAST_IDENTITY_SOURCE = 'dpapi'
        return (token, uid, domain)
    except Exception as exc:
        if not scan._is_protocol_drift(exc):
            _state._LAST_IDENTITY_SOURCE = 'dpapi'
            raise RuntimeError('取登录态失败（%s: %s）' % (type(exc).__name__, exc)) from exc
        token = scan._extract_memory_jwt()
        if not token:
            _state._LAST_IDENTITY_SOURCE = 'dpapi'
            raise RuntimeError('取登录态失败（%s: %s）| 内存 JWT 降级亦失败（无有效未过期候选）' % (type(exc).__name__, exc)) from exc
        _state._LAST_IDENTITY_SOURCE = 'memory-jwt'
        try:
            with open(AUTH_FILE, 'r', encoding='utf-8-sig') as f:
                obj = json.load(f)
            uid = (obj.get('account') or {}).get('uid') or ''
            domain = (obj.get('auth') or {}).get('domain') or 'www.workbuddy.cn'
        except Exception:
            uid, domain = ('', 'www.workbuddy.cn')
        return (token, uid, domain)

def read_refresh_token():
    """解 auth.refreshToken 信封 → (refresh_jwt, key_id)。

    复用主路密钥链（_find_key），令牌明文仅内存返回、不落盘不写日志。
    失败原样抛异常，由 renewal.guard 捕获转 failed 状态。
    """
    with open(AUTH_FILE, 'r', encoding='utf-8-sig') as f:
        obj = json.load(f)
    field = (obj.get('auth') or {}).get('refreshToken')
    if not isinstance(field, dict):
        raise RuntimeError('无 refreshToken 信封')
    key_id = crypto._envelope(field)['keyId']
    key = scan._find_key(key_id)
    if key is None:
        raise RuntimeError('未能取得 at-rest 密钥（%s）' % _state._LAST_PROC_DIAG)
    return (crypto._decrypt(field, key), key_id)

def write_renewed_session(new_access, new_refresh, expires_at, refresh_expires_at, key_id=None, session_state=None):
    """令牌换发后原子写回状态文件：仅改两个令牌信封 + 时间戳字段。

    AAD 与客户端编解码器逐字节一致（_aad），信封结构与实测同构：
    base64(json{suite,keyId,nonce,authTag,ciphertext})、无 scheme 键、
    AES-256-GCM、nonce 12B、tag 16B。保留 account/accounts/allAccounts/
    sessionState/tokenType/domain/expiresIn/refreshExpiresIn 等其余字段。
    令牌明文不落盘（只写密文）；写后调用方须只读复核。

    参数：
      new_access/new_refresh：换发返回的明文 JWT 字符串。
      expires_at/refresh_expires_at：毫秒时间戳（由 expiresIn 秒数推算）。
      key_id：可选；缺省取现 accessToken 信封 keyId（续期不改变密钥）。
      session_state：可选；换发响应含新 sessionState 时写入，与客户端
        storeSession 全量替换会话保持一致；None 表示保留原值。
    """
    with open(AUTH_FILE, 'r', encoding='utf-8-sig') as f:
        obj = json.load(f)
    auth = obj.get('auth') or {}
    if not key_id:
        key_id = crypto._envelope(auth['accessToken'])['keyId']
    key = scan._find_key(key_id)
    if key is None:
        raise RuntimeError('未能取得 at-rest 密钥（%s）' % _state._LAST_PROC_DIAG)

    def enc(plain):
        nonce = os.urandom(12)
        aad = crypto._aad(key_id)
        sealed = AESGCM(key).encrypt(nonce, plain.encode('utf-8'), aad)
        ciphertext, tag = (sealed[:-16], sealed[-16:])
        env = {'suite': 1, 'keyId': key_id, 'nonce': base64.b64encode(nonce).decode('ascii'), 'authTag': base64.b64encode(tag).decode('ascii'), 'ciphertext': base64.b64encode(ciphertext).decode('ascii')}
        return {'$wbEncrypted': 1, 'envelope': base64.b64encode(json.dumps(env, separators=(',', ':')).encode('utf-8')).decode('ascii')}
    auth['accessToken'] = enc(new_access)
    auth['refreshToken'] = enc(new_refresh)
    auth['expiresAt'] = int(expires_at)
    auth['refreshExpiresAt'] = int(refresh_expires_at)
    auth['lastRefreshTime'] = int(time.time() * 1000)
    if session_state:
        auth['sessionState'] = session_state
    obj['auth'] = auth
    tmp = AUTH_FILE + '.wb.tmp'
    with open(tmp, 'w', encoding='utf-8-sig') as f:
        json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, AUTH_FILE)
    return True

__all__ = ['route_a', 'token_expiry', 'get_identity', 'read_refresh_token', 'write_renewed_session']
