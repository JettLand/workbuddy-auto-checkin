# -*- coding: utf-8 -*-
"""插件契约（typed SPEC）与底座能力 ctx 的唯一来源。

方向三：`PluginSpec` dataclass 取代字符串 META 字典，加载期强校验——字段拼错
（如 swithes）在构造时即 fail-fast，不再静默降级为缺省。

ctx 来源单一：`make_ctx()` 构造插件底座能力对象，由 payload.main() 作为
composition root 唯一构造点，经 daemon→orchestrator→插件入口→内部 helper
逐层显式传参；插件函数体统一经参数 ctx.xxx 取能力，无模块级全局单例。
托盘三符号（notify/balloon/wake）由运行时注入，这里只接受参数、不 import
tray（避免循环依赖）。
"""
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import FrozenSet, Mapping, Optional, Tuple

from .logging import log
from .notify import _alert
from .http import get, post, post_stream, _resp_data
from .config import _save_config
from .schedule import _parse_hhmm, _schedule_from_cfg, next_run_at, SCHEDULE
from .token import _token_expiry_info
from .plugin_helpers import new_client_token, make_note

RETRY_MAX = 6

_VALID_ROLES = ("guard", "primary", "normal")
_VALID_PHASES = ("guard", "probe", "identity", "primary", "settle", "normal")


@dataclass(frozen=True)
class PluginSpec:
    """插件自声明契约。所有字段带类型，构造即校验。"""
    name: str
    role: str
    ticks: Tuple[str, ...]
    switches: Tuple[str, ...]
    depends_on: Tuple[str, ...] = ()
    provides: FrozenSet[str] = frozenset()
    requires: FrozenSet[str] = frozenset()
    phase: Optional[str] = None
    hooks: Mapping[str, str] = field(default_factory=dict)
    desc: str = ""

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("PluginSpec.name 须非空字符串")
        if self.role not in _VALID_ROLES:
            raise ValueError("PluginSpec.role 非法: %r" % (self.role,))
        if not isinstance(self.ticks, tuple) or not self.ticks:
            raise ValueError("PluginSpec.ticks 须非空 tuple")
        if not isinstance(self.switches, tuple) \
                or len(self.switches) != len(self.ticks):
            raise ValueError("PluginSpec.switches 须与 ticks 等长 tuple")
        if not isinstance(self.depends_on, tuple):
            raise ValueError("PluginSpec.depends_on 须 tuple")
        if self.phase is not None and self.phase not in _VALID_PHASES:
            raise ValueError("PluginSpec.phase 非法: %r" % (self.phase,))
        if not isinstance(self.hooks, dict) \
                or any(not isinstance(v, str) for v in self.hooks.values()):
            raise ValueError("PluginSpec.hooks 须 {结果码: 函数名字符串}")
        if not isinstance(self.provides, frozenset) \
                or not isinstance(self.requires, frozenset):
            raise ValueError("PluginSpec.provides/requires 须 frozenset")


def effective_phase(spec):
    """phase 缺省时由 role 派生；normal 默认落 normal 阶段。"""
    return spec.phase if spec.phase is not None else spec.role


def make_ctx(tray_notify=None, tray_balloon=None, cfg_wake=None):
    """构造插件底盘能力对象——插件可用能力的唯一来源。

    tray_notify/tray_balloon/cfg_wake 由运行时注入（tray_host → payload →
    daemon/plugins），这里只接受参数，不在本模块 import tray（避免循环依赖）。
    cfg_wake 是 daemon 设置页即时唤醒脉冲（threading.Event），非托盘符号，
    但同属运行时注入能力，一并收入 ctx 消除 daemon 的 globals() 读取。
    """
    return SimpleNamespace(
        log=log, _alert=_alert, get=get, post=post, post_stream=post_stream,
        _resp_data=_resp_data, _save_config=_save_config,
        _parse_hhmm=_parse_hhmm, SCHEDULE=SCHEDULE, RETRY_MAX=RETRY_MAX,
        _token_expiry_info=_token_expiry_info,
        _schedule_from_cfg=_schedule_from_cfg, next_run_at=next_run_at,
        new_client_token=new_client_token, make_note=make_note,
        _tray_notify=tray_notify, _tray_balloon=tray_balloon,
        _cfg_wake=cfg_wake,
    )


__all__ = ["PluginSpec", "effective_phase", "make_ctx", "RETRY_MAX"]
