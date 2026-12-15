# -*- coding: utf-8 -*-
"""从 payload.py 拆分：配置读取/调度时点/令牌有效期。"""

import datetime
import json
import os
import time

import wbcredential
from defaults import DEFAULT_CONFIG
from .logging import log

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.environ.get("WB_CHECKIN_CONFIG") or os.path.join(
    BASE, "config.json")
RUNTIME_FILE = os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
    os.path.dirname(CONFIG_FILE), "state", "runtime.json")
SCHEDULE = [(0, 5)]

def _read_cfg():
    """默认源 → 静态种子 → 运行时覆盖层（后者优先）；坏文件降级不抛异常。

    以 DEFAULT_CONFIG 起步，config.json 误删/损坏时仍返回完整默认配置。
    """
    merged = dict(DEFAULT_CONFIG)
    for path in (CONFIG_FILE, RUNTIME_FILE):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged.update(data)
        except (OSError, ValueError):
            continue
    return merged

def _save_config(updates, cfg=None):
    """原子写回运行时覆盖层 state/runtime.json 的若干键（tmp+dump+replace）。

    只写 updates 涉及的键：先读 runtime 现状（缺失/损坏→空 dict）再合并，
    绝不触碰静态种子 config.json。失败记日志返回 False，不抛异常。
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
        log("runtime 写入失败：%s" % e)
        return False

def _token_expiry_info(cfg):
    """读取登录令牌到期信息，返回 (到期时刻文本, 剩余天数)；无有效期返回 (None, None)。

    有效期取自登录态明文 expiresAt（毫秒时间戳），非服务端检测——服务端
    实际是否认可另由 checkin-activity-status 的 401/403 判定。
    """
    exp = wbcredential.token_expiry(cfg)
    if not exp:
        return None, None
    remain = (exp / 1000 - time.time()) / 86400
    deadline = datetime.datetime.fromtimestamp(
        exp / 1000).strftime("%Y-%m-%d %H:%M:%S")
    return deadline, remain

def _parse_hhmm(value):
    """解析 HH:MM（00:00–23:59）；非法返回 None。"""
    if not isinstance(value, str):
        return None
    try:
        hh, mm = value.split(":")
        h, m = int(hh), int(mm)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return (h, m)
    except (ValueError, TypeError):
        pass
    return None

def _schedule_from_cfg(cfg):
    """签到时点列表：优先 cfg.checkin_time，非法回落到 SCHEDULE。"""
    if cfg:
        parsed = _parse_hhmm(cfg.get("checkin_time"))
        if parsed:
            return [parsed]
    return SCHEDULE

def next_run_at(cfg=None):
    """返回下一个签到时点的绝对时刻；避免秒数往返换算造成的 1 秒漂移。

    cfg 传入时读 checkin_time（可配置），否则用 SCHEDULE 默认值。
    """
    now = datetime.datetime.now()
    schedule = _schedule_from_cfg(cfg)
    for hour, minute in schedule:
        target = now.replace(hour=hour, minute=minute,
                             second=0, microsecond=0)
        if target > now:
            return target
    hour, minute = schedule[0]
    return (now + datetime.timedelta(days=1)).replace(
        hour=hour, minute=minute, second=0, microsecond=0)

__all__ = ["BASE", "CONFIG_FILE", "RUNTIME_FILE", "SCHEDULE", "_read_cfg",
           "_save_config", "_parse_hhmm", "_schedule_from_cfg", "next_run_at",
           "_token_expiry_info"]
