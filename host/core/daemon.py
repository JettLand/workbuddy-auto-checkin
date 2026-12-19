# -*- coding: utf-8 -*-
"""从 payload.py 拆分：主调度循环。"""

import datetime
import time

from .logging import log
from .config import _read_cfg, _schedule_from_cfg, next_run_at
from .orchestrator import _run
from . import selftest

SLEEP_SLICE_S = 60

def main():
    log("daemon started", tag="sched")
    selftest.run_once()
    _run("startup")
    while True:
        cfg = _read_cfg()
        target = next_run_at(cfg)
        log("next run at " + target.strftime("%Y-%m-%d %H:%M:%S"), tag="sched")
        while True:
            remaining = (target - datetime.datetime.now()).total_seconds()
            if remaining <= 0:
                break
            # 设置页保存后 GUI 置 cfg_wake 脉冲：立即重读配置重排时点；
            # 无注入（单独跑 payload.py）时退回定时 sleep。wait 返回后清脉冲，
            # 避免下一次 wait 立即返回造成忙循环。
            wake = globals().get("_cfg_wake")
            timeout = min(remaining, SLEEP_SLICE_S)
            if wake is None:
                time.sleep(timeout)
            elif wake.wait(timeout):
                wake.clear()
            # 每次唤醒重读 config：签到时间变更只重排 target，不触发签到
            new_cfg = _read_cfg()
            old_sched = _schedule_from_cfg(cfg)
            new_sched = _schedule_from_cfg(new_cfg)
            if new_sched != old_sched:
                fmt = "%02d:%02d"
                log("签到时间已修改：%s -> %s，重排下次运行"
                    % ("/".join(fmt % t for t in old_sched),
                       "/".join(fmt % t for t in new_sched)), tag="misc")
                cfg = new_cfg
                target = next_run_at(cfg)
                log("next run at " + target.strftime("%Y-%m-%d %H:%M:%S"), tag="sched")
                continue
            cfg = new_cfg
        _run("schedule")

__all__ = ["main"]
