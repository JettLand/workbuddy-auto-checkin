# -*- coding: utf-8 -*-
"""引导入口：转发 GUI 注入符号到 core 模块，委托 core.daemon.main()。
原 payload.py 的函数实现已拆入 core/ 包；本文件只保留可解析的 re-export。"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from core import logging as _logging
from core import notify as _notify
from core import plugins as _plugins
from core import daemon as _daemon
from core.logging import (log, _infer_tag)
from core.notify import _alert
from core.http import post, get, post_stream, _resp_data
from core.config import (BASE, RUNTIME_FILE, SCHEDULE, _read_cfg,
                         _save_config, _parse_hhmm, _schedule_from_cfg,
                         next_run_at, _token_expiry_info, _switch_on)
from core.plugins import (PLUGIN_GRAPH, _plugin_injected,
                          _discover_plugins, _topo_order, _load_plugins)
from core.orchestrator import _run, _renew_failed_alert
from core.daemon import main

# tray_host 经 runpy init_globals 注入的三符号，原样转发到消费模块；
# 注入契约（符号名/方向）保持不变，消费模块 globals 内可用。
for _mod in (_logging, _notify, _plugins, _daemon):
    if "_tray_notify" in globals():
        setattr(_mod, "_tray_notify", globals()["_tray_notify"])
    if "_tray_balloon" in globals():
        setattr(_mod, "_tray_balloon", globals()["_tray_balloon"])
    if "_cfg_wake" in globals():
        setattr(_mod, "_cfg_wake", globals()["_cfg_wake"])

_plugins._init()  # 显式加载插件（此时注入符号已就位）

if __name__ == "__main__":
    main()
