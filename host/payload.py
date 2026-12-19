# -*- coding: utf-8 -*-
"""引导入口：composition root —— 构造 ctx，委托 core.daemon.main(ctx)。
实现已拆入 core/ 包；本文件只保留 re-export 与唯一的 ctx 构造点（main 内，
保证静态版托盘符号就位后再读）。"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from core import logging as _logging
from core import notify as _notify
from core import plugins as _plugins
from core import daemon as _daemon
from core.logging import log
from core.notify import _alert
from core.http import post, get, post_stream, _resp_data
from core.config import (BASE, RUNTIME_FILE, SCHEDULE, _read_cfg,
                         _save_config, _parse_hhmm, _schedule_from_cfg,
                         next_run_at, _token_expiry_info, _switch_on)
from core.plugins import (PLUGIN_GRAPH, _discover_plugins, _topo_order,
                          _load_plugins)
from core.orchestrator import _run, _renew_failed_alert
from core.daemon import main
from core.plugin_spec import make_ctx


def _make_runtime_ctx():
    """从宿主注入的 globals 构造唯一 ctx（托盘 + 唤醒脉冲）。"""
    return make_ctx(
        tray_notify=globals().get("_tray_notify"),
        tray_balloon=globals().get("_tray_balloon"),
        cfg_wake=globals().get("_cfg_wake"),
    )


if __name__ == "__main__":
    _plugins._init()  # 加载插件（ctx 经调用参数下传，加载期无需）
    main(_make_runtime_ctx())
