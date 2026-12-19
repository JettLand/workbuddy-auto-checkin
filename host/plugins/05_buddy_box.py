# -*- coding: utf-8 -*-
"""能量攒满自动开盲盒：查 buddy/quota 的 affordable，攒满即开。

由 core.plugins 按路径 import 加载（role=normal、默认启用）；底座能力经
参数 ctx 取得（C2），credential_store 直接 import（顶层依赖，已在启动清单）。

写接口纪律：buddy/open 消耗能量，成功分支无法在能量不足时本机实测——契约取
公开实测文献（请求体 count + client_token，响应 buddy/buddies），失败不重试
（服务端可能已处理、重试会重复消耗），失败保留原文案日志。client_token 每次
新生成（u- 前缀 UUID4），不 import uuid（冻结态隐藏导入未含，用 os.urandom 造）。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="buddy_box", role="normal",
    ticks=("_buddy_box_tick",), switches=("buddy_box_enabled",),
    depends_on=(),
    provides=frozenset(), requires=frozenset({"cfg"}),
    phase="normal",
    hooks={},
    desc="能量攒满自动开盲盒：affordable>0 时 POST buddy/open，count 受 max_open_count 约束",
)
import json

import credential_store

_TAG = "buddy"
note = None  # 插件私有去重实例（惰性：首次使用时由参数 ctx.make_note() 构造）


def _get_note(ctx):
    """惰性取私有 note 实例；工厂来自参数 ctx，模块级缓存（业务状态非底座能力）。"""
    global note
    if note is None:
        note = ctx.make_note()
    return note

def _buddy_box_tick(ctx, cfg):
    """能量攒满（affordable>0）时自动开盲盒；未攒满/令牌/网络异常均跳过、不重试。"""
    try:
        token, uid, domain = credential_store.get_identity()
    except Exception as e:
        _get_note(ctx)(_TAG, "identity ERROR", "%s: %s" % (type(e).__name__, e), by_detail=True)
        return
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")

    # 只读查额度：affordable 为服务端权威「可开次数」；max_open_count 为单次上限。
    qcode, qtext = ctx.get(base + "/activity/growth/buddy/quota",
                       token, uid, domain, headers)
    if qcode == 401 or qcode == 403:
        _get_note(ctx)(_TAG, "quota skipped", "令牌失效 code=%s" % qcode, by_detail=True)
        return
    if qcode != 200:
        _get_note(ctx)(_TAG, "quota skipped", "HTTP %s" % qcode, by_detail=True)
        return
    q = ctx._resp_data(qtext)
    affordable = q.get("affordable")
    cap = q.get("max_open_count")
    if (not isinstance(affordable, int) or isinstance(affordable, bool)
            or affordable <= 0):
        _get_note(ctx)(_TAG, "not ready", "能量未攒满（affordable=%r）" % affordable, by_detail=True)
        return
    if not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
        cap = 1   # 上限缺失时保守只开 1 次
    count = min(affordable, cap)

    # 写接口：不重试；client_token 服务端去重，防重复提交。
    body = json.dumps({
        "count": count,
        "client_token": "u-" + ctx.new_client_token(),
    }).encode("utf-8")
    rcode, rtext = ctx.post(base + "/activity/growth/buddy/open",
                        token, uid, domain, headers, body=body)
    if rcode == 200:
        try:
            d = (json.loads(rtext) or {}).get("data") or {}
        except Exception:
            d = {}
        buddies = d.get("buddies") or d.get("buddy")
        ctx.log("盲盒开启成功：count=%s buddy=%s" % (count, buddies), tag=_TAG)
    elif rcode == 400:
        _get_note(ctx)(_TAG, "open skipped", "400 竞争/能量不足（count=%s）" % count, by_detail=True)
    elif rcode == 401 or rcode == 403:
        _get_note(ctx)(_TAG, "open skipped", "令牌失效 code=%s" % rcode, by_detail=True)
    elif rcode == 0:
        _get_note(ctx)(_TAG, "open skipped", "网络不可达", by_detail=True)
    else:
        _get_note(ctx)(_TAG, "open failed", "HTTP %s %s" % (rcode, rtext[:120]), by_detail=True)
