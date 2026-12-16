# -*- coding: utf-8 -*-
"""从 core/config.py 拆分：签到调度时点（HH:MM 解析 / 时点派生 / 下次运行）。"""
import datetime

from defaults import DEFAULT_CONFIG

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


# 默认值唯一真源＝defaults.DEFAULT_CONFIG['checkin_time']，不保留独立字面量。
SCHEDULE = [_parse_hhmm(DEFAULT_CONFIG["checkin_time"])]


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


__all__ = ["SCHEDULE", "_parse_hhmm", "_schedule_from_cfg", "next_run_at"]
