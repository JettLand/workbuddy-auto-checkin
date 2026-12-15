# -*- coding: utf-8 -*-
"""从 payload.py 拆分：插件目录发现/META 校验/偏序拓扑。"""

import os
import runpy
import sys

from .logging import log, _alert
from .plugin_spec import (PluginSpec, effective_phase, make_ctx,
                          RETRY_MAX)

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VERIFY_FN = None
_RETRY_FN = None
PLUGIN_GRAPH = []   # 有序执行图（node 含 spec/ticks/phase），状态机唯一消费源
PLUGINS = []        # 由 PLUGIN_GRAPH 摊平的兼容视图（B5 清零）

def _plugin_injected():
    """插件底座符号：唯一来源 make_ctx()，解包出符号名注入 runpy。

    符号名与改前逐项相等（插件函数体零改动）；ctx 是这些能力的单一真源，
    符号名只是 ctx 的视图，不构成第二来源（D5 修正）。
    """
    ctx = make_ctx(
        tray_notify=globals().get("_tray_notify"),
        tray_balloon=globals().get("_tray_balloon"),
    )
    return vars(ctx).copy()

def _discover_plugins(plugins_dir, injected):
    """扫 plugins/*.py → runpy 读 SPEC（typed）→ 校验；返回有序节点列表。

    契约非法 / 导入失败 → 记 error 跳过该节点（防自锁）；重名 → ValueError(fail-fast)。
    节点结构：{"name","role","phase","spec","ticks":[(fn,sw)...],"module","order","depends_on"}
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
        spec = ns.get("SPEC")
        if not isinstance(spec, PluginSpec):
            log("plugin spec invalid: %s: 缺少 SPEC(PluginSpec)" % fn)
            continue
        if any(not callable(ns.get(t)) for t in spec.ticks):
            log("plugin spec invalid: %s: tick 不可调用" % fn)
            continue
        if spec.name in seen:
            raise ValueError("plugin config: 节点重名 %s" % spec.name)
        seen.add(spec.name)
        pairs = [(ns[t], spec.switches[i]) for i, t in enumerate(spec.ticks)]
        # 钩子目标（verify_checkin/_retry_network）由 SPEC.hooks 声明并随 ns 解析；
        # B2 过渡：仍导出到 globals 供旧编排器消费（B4 状态机改读 PLUGIN_GRAPH）。
        for hook_name in set(spec.hooks.values()):
            if hook_name.startswith("__"):
                continue  # 编排层内置动作，非插件 callable
            target = ns.get(hook_name)
            if callable(target):
                if hook_name == "verify_checkin":
                    globals()["_VERIFY_FN"] = target
                elif hook_name == "_retry_network":
                    globals()["_RETRY_FN"] = target
        nodes.append({
            "name": spec.name, "role": spec.role,
            "phase": effective_phase(spec), "spec": spec,
            "ticks": pairs, "module": fn, "order": spec.order,
            "depends_on": list(spec.depends_on),
        })
    return nodes

BUILTIN_CAPABILITIES = frozenset({"cfg", "identity", "ctx"})


def _topo_order(nodes):
    """depends_on 偏序拓扑 + 能力可满足校验；环/自依赖/未知依赖/能力缺失 fail-fast。

    按拓扑序累积已产出能力：每个节点的 requires 须 ⊆ 已产出 ∪ 内置能力，
    否则加载期即报"能力无人产出"，不等运行到 401 才炸（G9）。
    """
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
    out, available = [], set(BUILTIN_CAPABILITIES)
    while ready:
        ready.sort(key=lambda n: (n["order"], n["name"]))
        cur = ready.pop(0)
        req = cur["spec"].requires
        missing = req - available
        if missing:
            raise ValueError("plugin config: %s 需要的能力无人产出: %s"
                             % (cur["name"], sorted(missing)))
        out.append(cur)
        available |= set(cur["spec"].provides)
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
    """目录发现 + SPEC 自声明 + 偏序拓扑 + 能力校验 → 产出 PLUGIN_GRAPH。

    保留 runpy 两坑纪律：①插件改状态须 fn.__globals__（本加载器只读函数引用，
    状态留在各自插件模块 globals）；②plugins/ 入 sys.path（冻结态须显式）。
    """
    plugins_dir = os.path.join(_BASE, "plugins")
    if not os.path.isdir(plugins_dir):
        log("plugins dir missing: %s" % plugins_dir)
        return [], []
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    try:
        nodes = _discover_plugins(plugins_dir, _plugin_injected())
        ordered = _topo_order(nodes)
    except ValueError as e:
        _plugin_config_alert(e)
        return [], []
    flat = []
    for node in ordered:
        for fn, sw in node["ticks"]:
            flat.append((fn, sw, node["role"], node["module"]))
    return ordered, flat

__all__ = ["PLUGIN_GRAPH", "PLUGINS", "_VERIFY_FN", "_RETRY_FN",
           "_plugin_injected", "_discover_plugins", "_topo_order",
           "_load_plugins", "BUILTIN_CAPABILITIES"]

def _init():
    global PLUGINS, PLUGIN_GRAPH
    PLUGIN_GRAPH, PLUGINS = _load_plugins()
    return PLUGINS
