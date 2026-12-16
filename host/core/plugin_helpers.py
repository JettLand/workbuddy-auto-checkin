# -*- coding: utf-8 -*-
"""插件公共 helper：无前缀幂等 token + 按天去重日志（make_note 工厂）。

两插件各经 make_ctx() 注入本模块符号；顶层各自 note = make_note() 生成独立
私有去重表，禁止共享同一实例（跨插件 tag 空间隔离）。
"""
import datetime
import os

from .logging import log


def new_client_token():
    """生成标准 UUID4 字符串（无前缀）作兑换幂等 token，不依赖 uuid 模块。

    冻结 exe（引导器模式仅冻结 boot.py）的 hidden-import 集合未含 uuid，
    import uuid 会令 payload 线程启动即崩（no-console 静默吞异常，表现为
    当前信息页恒空）。用 os.urandom 就地构造等价 UUID4：version=4、
    variant=10xx，格式与 uuid.uuid4() 完全一致，服务端幂等语义不变。
    需要 u-/cmb- 前缀的调用点自行拼接。
    """
    b = bytearray(os.urandom(16))
    b[6] = (b[6] & 0x0F) | 0x40  # version 4
    b[8] = (b[8] & 0x3F) | 0x80  # RFC 4122 variant (10xxxxxx)
    h = b.hex()
    return "%s-%s-%s-%s-%s" % (h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])


def make_note():
    """构造插件私有的按天去重 note 闭包（每次调用返回独立去重表）。

    by_detail=True 时去重键纳入 detail，使同一 (tag,state) 下不同原因各记
    一条；日志 tag 由调用点显式给出，跨插件不共享表。
    """
    seen = {}

    def note(tag, state, detail, by_detail=False):
        today = datetime.date.today().isoformat()
        key = (tag, state, detail) if by_detail else (tag, state)
        if seen.get(key) == today:
            return
        seen[key] = today
        log("%s (%s)" % (state, detail), tag=tag)

    return note


__all__ = ["new_client_token", "make_note"]
