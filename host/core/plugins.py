# -*- coding: utf-8 -*-
"""从 payload.py 拆分：插件目录发现/META 校验/偏序拓扑。"""

import os
import runpy
import sys

from .logging import log, _alert
from .http import get, post, post_stream, _resp_data
from .config import _save_config, _parse_hhmm, _token_expiry_info, SCHEDULE

RETRY_MAX = 6
_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VERIFY_FN = None
_RETRY_FN = None
PLUGINS = []

def _plugin_injected():
    """插件底座符号（注入集 13：11 现行 + RETRY_MAX + _token_expiry_info）。"""
    return {
        "log": log, "_alert": _alert, "get": get, "post": post,
        "post_stream": post_stream,
        "_resp_data": _resp_data, "_save_config": _save_config,
        "_parse_hhmm": _parse_hhmm, "SCHEDULE": SCHEDULE,
        "RETRY_MAX": RETRY_MAX,
        "_token_expiry_info": _token_expiry_info,  # renewal 用；runpy 多模块独立加载须各自注入
        "_tray_notify": globals().get("_tray_notify"),
        "_tray_balloon": globals().get("_tray_balloon"),
    }

def _discover_plugins(plugins_dir, injected):
    """扫 plugins/*.py → runpy 读 META → 校验契约；返回有序节点列表。

    契约非法 / 导入失败 → 记 error 跳过该节点（防自锁）；重名 → ValueError(fail-fast)。
    节点结构：{"name","role","ticks":[(fn,sw)...],"module","order","depends_on"}
    """
    nodes, seen = [], set()
    for fn in sorted(os.listdir(plugins_dir)):
        if not fn.endswith(".py"):
            continue
        path = os.path.join(plugins_dir, fn)
        try:
            ns = runpy.run_path(path, init_globals=dict(injected))
        except Exception as e:
            log("plugin load ERROR %s: %s: %s" % (fn, type(e).__name__, e))
            continue
        meta = ns.get("META")
        if not isinstance(meta, dict):
            log("plugin meta invalid: %s: 缺少 META(dict)" % fn)
            continue
        name = meta.get("name")
        role = meta.get("role")
        ticks, switches = meta.get("ticks"), meta.get("switches", [])
        if not name or role not in ("guard", "primary", "normal") \
                or not isinstance(ticks, list) or not ticks \
                or not isinstance(switches, list) or len(switches) != len(ticks) \
                or any(not callable(ns.get(t)) for t in ticks):
            log("plugin meta invalid: %s: 契约不合规" % fn)
            continue
        if name in seen:
            raise ValueError("plugin config: 节点重名 %s" % name)
        seen.add(name)
        pairs = [(ns[t], switches[i]) for i, t in enumerate(ticks)]
        # verify_checkin / _retry_network 随插件导出，编排层消费（非 tick、不入 PLUGINS）
        if callable(ns.get("verify_checkin")):
            globals()["_VERIFY_FN"] = ns["verify_checkin"]
        if callable(ns.get("_retry_network")):
            globals()["_RETRY_FN"] = ns["_retry_network"]
        nodes.append({
            "name": name, "role": role, "ticks": pairs, "module": fn,
            "order": meta.get("order", 999),
            "depends_on": meta.get("depends_on") or [],
        })
    return nodes

def _topo_order(nodes):
    """depends_on 偏序拓扑（跨 role 边照常连）；order 同层 tie-breaker；环/自依赖/未知依赖 fail-fast。"""
    by_name = {n["name"]: n for n in nodes}
    indeg = {n["name"]: 0 for n in nodes}
    succ = {n["name"]: [] for n in nodes}
    for n in nodes:
        nm = n["name"]
        for dep in n["depends_on"]:
            if dep == nm:
                raise ValueError("plugin config: 自依赖 %s -> %s" % (nm, dep))
            if dep not in by_name:
                raise ValueError("plugin config: 未知依赖 %s -> %s" % (nm, dep))
            indeg[nm] += 1
            succ[dep].append(nm)
    ready = [n for n in nodes if indeg[n["name"]] == 0]
    out = []
    while ready:
        ready.sort(key=lambda n: (n["order"], n["name"]))
        cur = ready.pop(0)
        out.append(cur)
        for nxt in succ[cur["name"]]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(by_name[nxt])
    if len(out) != len(nodes):
        raise ValueError("plugin config: 依赖环检测失败")
    return out

def _plugin_config_alert(err):
    """插件配置异常一次性弹窗（独立于续签失败态）。"""
    global _PLUGIN_CONFIG_ALERTED
    log("plugin config ERROR: %s" % err)
    if not _PLUGIN_CONFIG_ALERTED:
        _PLUGIN_CONFIG_ALERTED = True
        _alert("WorkBuddy 自动签到", "插件配置异常，需人工介入。", "plugin config")

def _load_plugins():
    """目录自动发现 + META 自声明 + 偏序拓扑 → 产出 PLUGINS。

    保留 runpy 两坑纪律：①插件改状态须 fn.__globals__（本加载器只读函数引用，
    状态留在各自插件模块 globals）；②plugins/ 入 sys.path（冻结态须显式）。
    """
    plugins_dir = os.path.join(_BASE, "plugins")
    if not os.path.isdir(plugins_dir):
        log("plugins dir missing: %s" % plugins_dir)
        return []
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    try:
        nodes = _discover_plugins(plugins_dir, _plugin_injected())
        ordered = _topo_order(nodes)
    except ValueError as e:
        _plugin_config_alert(e)
        return []
    out = []
    for node in ordered:
        for fn, sw in node["ticks"]:
            out.append((fn, sw, node["role"], node["module"]))
    return out

__all__ = ["PLUGINS", "_VERIFY_FN", "_RETRY_FN", "_plugin_injected",
           "_discover_plugins", "_topo_order", "_load_plugins"]

def _init():
    global PLUGINS
    PLUGINS = _load_plugins()
    return PLUGINS
