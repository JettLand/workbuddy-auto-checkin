# -*- coding: utf-8 -*-
"""能量攒满自动开盲盒：查 buddy/quota 的 affordable，攒满即开。

由 payload.runpy 加载（role=normal、默认启用）；底座符号 log/get/post/_resp_data
由 payload 注入，wbcredential 直接 import（顶层依赖，已在启动清单）。

写接口纪律：buddy/open 消耗能量，成功分支无法在能量不足时本机实测——契约取
公开实测文献（请求体 count + client_token，响应 buddy/buddies），失败不重试
（服务端可能已处理、重试会重复消耗），失败保留原文案日志。client_token 每次
新生成（u- 前缀 UUID4），不 import uuid（冻结态隐藏导入未含，用 os.urandom 造）。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="buddy_box", role="normal",
    ticks=("_buddy_box_tick",), switches=("buddy_box_enabled",),
    depends_on=(), order=40,
    provides=frozenset(), requires=frozenset({"cfg"}),
    phase="normal",
    hooks={},
    desc="能量攒满自动开盲盒：affordable>0 时 POST buddy/open，count 受 max_open_count 约束",
)
import datetime
import json
import os

import wbcredential

_TAG = "buddy"
_NOTE = {}   # (state, detail) -> 当日日期；同状态同原因当日只记一条


def _note(state, detail):
    """当日按 (state, detail) 去重，避免每轮 tick 刷屏。"""
    today = datetime.date.today().isoformat()
    key = (state, detail)
    if _NOTE.get(key) == today:
        return
    _NOTE[key] = today
    log("%s (%s)" % (state, detail), tag=_TAG)


def _new_client_token():
    """u- 前缀 UUID4：os.urandom 就地构造，格式等价 uuid.uuid4()、不依赖该模块。"""
    b = bytearray(os.urandom(16))
    b[6] = (b[6] & 0x0F) | 0x40
    b[8] = (b[8] & 0x3F) | 0x80
    h = b.hex()
    return "u-%s-%s-%s-%s-%s" % (h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])


def _buddy_box_tick(cfg):
    """能量攒满（affordable>0）时自动开盲盒；未攒满/令牌/网络异常均跳过、不重试。"""
    try:
        token, uid, domain = wbcredential.get_identity()
    except Exception as e:
        _note("identity ERROR", "%s: %s" % (type(e).__name__, e))
        return
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")

    # 只读查额度：affordable 为服务端权威「可开次数」；max_open_count 为单次上限。
    qcode, qtext = get(base + "/activity/growth/buddy/quota",
                       token, uid, domain, headers)
    if qcode == 401 or qcode == 403:
        _note("quota skipped", "令牌失效 code=%s" % qcode)
        return
    if qcode != 200:
        _note("quota skipped", "HTTP %s" % qcode)
        return
    q = _resp_data(qtext)
    affordable = q.get("affordable")
    cap = q.get("max_open_count")
    if (not isinstance(affordable, int) or isinstance(affordable, bool)
            or affordable <= 0):
        _note("not ready", "能量未攒满（affordable=%r）" % affordable)
        return
    if not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
        cap = 1   # 上限缺失时保守只开 1 次
    count = min(affordable, cap)

    # 写接口：不重试；client_token 服务端去重，防重复提交。
    body = json.dumps({
        "count": count,
        "client_token": _new_client_token(),
    }).encode("utf-8")
    rcode, rtext = post(base + "/activity/growth/buddy/open",
                        token, uid, domain, headers, body=body)
    if rcode == 200:
        try:
            d = (json.loads(rtext) or {}).get("data") or {}
        except Exception:
            d = {}
        buddies = d.get("buddies") or d.get("buddy")
        log("盲盒开启成功：count=%s buddy=%s" % (count, buddies), tag=_TAG)
    elif rcode == 400:
        _note("open skipped", "400 竞争/能量不足（count=%s）" % count)
    elif rcode == 401 or rcode == 403:
        _note("open skipped", "令牌失效 code=%s" % rcode)
    elif rcode == 0:
        _note("open skipped", "网络不可达")
    else:
        _note("open failed", "HTTP %s %s" % (rcode, rtext[:120]))
