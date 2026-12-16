# -*- coding: utf-8 -*-
"""从 core/config.py 拆分：登录令牌有效期查询（委托凭据底层）。"""
import datetime
import time

import credential_store


def _token_expiry_info(cfg):
    """读取登录令牌到期信息，返回 (到期时刻文本, 剩余天数)；无有效期返回 (None, None)。

    有效期取自登录态明文 expiresAt（毫秒时间戳），非服务端检测——服务端
    实际是否认可另由 checkin-activity-status 的 401/403 判定。
    """
    exp = credential_store.token_expiry(cfg)
    if not exp:
        return None, None
    remain = (exp / 1000 - time.time()) / 86400
    deadline = datetime.datetime.fromtimestamp(
        exp / 1000).strftime("%Y-%m-%d %H:%M:%S")
    return deadline, remain


__all__ = ["_token_expiry_info"]
