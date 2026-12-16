# -*- coding: utf-8 -*-
"""凭据对外薄入口：re-export 分层包 API，可变全局用 PEP 562 动态代理。

真源位于 credential/ 分层包；本文件仅保对外符号契约（4 函数 + 2 全局），
切包后调用方 import 路径不变。可变全局 _LAST_IDENTITY_SOURCE 必须动态读，
避免静态 from-import 造成 import 时刻快照。
"""
from credential.store import (
    token_expiry, get_identity, read_refresh_token, write_renewed_session,
)
from credential.base import AUTH_FILE

__all__ = ["token_expiry", "get_identity", "read_refresh_token",
           "write_renewed_session", "AUTH_FILE", "_LAST_IDENTITY_SOURCE"]


def __getattr__(name):
    """PEP 562：可变全局动态转发到真源，读取时取最新值。"""
    if name == "_LAST_IDENTITY_SOURCE":
        from credential import base
        return base._LAST_IDENTITY_SOURCE
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
