# -*- coding: utf-8 -*-
"""插件契约（typed SPEC）与底座能力 ctx 的唯一来源。

方向三：`PluginSpec` dataclass 取代字符串 META 字典，加载期强校验——字段拼错
（如 swithes）在构造时即 fail-fast，不再静默降级为缺省。

ctx 来源单一：`make_ctx()` 构造插件底座能力对象；`plugins._plugin_injected`
从 ctx 解包出符号名注入 runpy（符号名是 ctx 的视图，非第二来源）。插件函数体
逐字保留，继续用注入的符号名，不改为 ctx.xxx（守红线 3：190+ 处调用零改动）。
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


def make_ctx(tray_notify=None, tray_balloon=None):
    """构造插件底座能力对象——插件可用能力的唯一来源。

    tray_notify/tray_balloon 由运行时注入（tray_host → payload → plugins），
    这里只接受参数，不在本模块 import tray（避免循环依赖）。
    """
    return SimpleNamespace(
        log=log, _alert=_alert, get=get, post=post, post_stream=post_stream,
        _resp_data=_resp_data, _save_config=_save_config,
        _parse_hhmm=_parse_hhmm, SCHEDULE=SCHEDULE, RETRY_MAX=RETRY_MAX,
        _token_expiry_info=_token_expiry_info,
        _schedule_from_cfg=_schedule_from_cfg, next_run_at=next_run_at,
        new_client_token=new_client_token, make_note=make_note,
        _tray_notify=tray_notify, _tray_balloon=tray_balloon,
    )


__all__ = ["PluginSpec", "effective_phase", "make_ctx", "RETRY_MAX"]
