# -*- coding: utf-8 -*-
"""从 payload.py 拆分：配置读取 / 开关判定（调度簇见 schedule.py，令牌簇见 token.py）。"""

import json
import os

from defaults import DEFAULT_CONFIG
from .logging import log

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 配置静态种子唯一源＝defaults.DEFAULT_CONFIG（代码内）；运行时代入 runtime 覆盖层。
# config.json 已删除，RUNTIME_FILE 直接由 BASE 派生，不再依赖种子文件目录。
RUNTIME_FILE = os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
    BASE, "state", "runtime.json")

def _read_cfg():
    """静态种子 DEFAULT_CONFIG → 运行时覆盖层（后者优先）；坏文件降级不抛异常。

    以 DEFAULT_CONFIG 起步，runtime.json 误删/损坏时仍返回完整静态默认配置。
    """
    merged = dict(DEFAULT_CONFIG)
    try:
        with open(RUNTIME_FILE, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        if isinstance(data, dict):
            merged.update(data)
    except (OSError, ValueError):
        pass
    # 端点覆盖逃生口：环境变量最高优先级，供青龙/容器等无持久化文件场景
    # 在服务端端点漂移时免发版切换。原样赋值，消费点各自 rstrip("/")。
    api_base = (os.environ.get("WB_CHECKIN_API_BASE") or "").strip()
    if api_base:
        merged["api_base"] = api_base
        from urllib.parse import urlparse
        log("api base -> " + (urlparse(api_base).netloc or api_base), tag="misc")
    return merged

def _save_config(updates, cfg=None):
    """原子写回运行时覆盖层 state/runtime.json 的若干键（tmp+dump+replace）。

    只写 updates 涉及的键：先读 runtime 现状（缺失/损坏→空 dict）再合并，
    代码内静态种子 DEFAULT_CONFIG 恒只读。失败记日志返回 False，不抛异常。
    cfg 形参保留兼容既有调用签名，不再作为合并基准。
    """
    try:
        try:
            with open(RUNTIME_FILE, "r", encoding="utf-8-sig") as f:
                merged = json.load(f)
            if not isinstance(merged, dict):
                merged = {}
        except (OSError, ValueError):
            merged = {}
        merged.update(updates)
        os.makedirs(os.path.dirname(RUNTIME_FILE), exist_ok=True)
        tmp = RUNTIME_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        os.replace(tmp, RUNTIME_FILE)
        return True
    except (OSError, ValueError) as e:
        log("runtime 写入失败：%s" % e, tag="misc")
        return False

def _switch_on(cfg, switch):
    """插件开关：缺省启用（True），仅显式 False 关闭。"""
    return cfg.get(switch, True) is not False

# 调度簇 / 令牌簇已迁出；此处 re-export 保持对外符号契约逐字不变。
from .schedule import SCHEDULE, _parse_hhmm, _schedule_from_cfg, next_run_at
from .token import _token_expiry_info

__all__ = ["BASE", "RUNTIME_FILE", "SCHEDULE", "_read_cfg",
           "_save_config", "_parse_hhmm", "_schedule_from_cfg", "next_run_at",
           "_token_expiry_info"]
