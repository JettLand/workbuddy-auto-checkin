# -*- coding: utf-8 -*-
"""从 payload.py 拆分：配置读取 / 开关判定（调度簇见 schedule.py，令牌簇见 token.py）。"""

import json
import os

from defaults import DEFAULT_CONFIG, APP_NAME
from .logging import log
from .notify import _alert

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 配置静态种子唯一源＝defaults.DEFAULT_CONFIG（代码内）；运行时代入 runtime 覆盖层。
# config.json 已删除，RUNTIME_FILE 直接由 BASE 派生，不再依赖种子文件目录。
RUNTIME_FILE = os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
    BASE, "state", "runtime.json")

# 损坏自愈告警一次性哨兵：进程内仅告警一次，避免每轮调度刷屏。
# 必须模块 body 直接初始化——全仓 GlobalSentinelInitTests 扫描 global 声明标志。
_RUNTIME_CORRUPT_ALERTED = False


def _heal_corrupt_runtime(reason):
    """损坏自愈：原子备份现场 → 复用缺失态新建流程写空 {} → 日志 + 弹窗告警。

    仅处理"存在但不可用"（解析失败 / 结构非 dict）；文件缺失属首次运行正常态，
    由 _read_cfg 静默走静态种子兜底，不备份、不告警。
    备份用 os.replace 原子改名，原路径即刻进入缺失态，随后 _save_config({}) 复用其
    makedirs + tmp + replace 新建路径重建空配置。任一步失败均降级为内存种子兜底，
    绝不抛异常中断配置读取。告警经哨兵去重。
    """
    global _RUNTIME_CORRUPT_ALERTED
    corrupt = RUNTIME_FILE + ".corrupt"
    try:
        os.replace(RUNTIME_FILE, corrupt)
        backed = True
    except OSError:
        backed = False
    rebuilt = _save_config({}) if backed else False
    if _RUNTIME_CORRUPT_ALERTED:
        return
    _RUNTIME_CORRUPT_ALERTED = True
    msg = "runtime.json 损坏（%s）：备份%s，重建%s" % (
        reason,
        "成功→%s" % os.path.basename(corrupt) if backed else "失败",
        "成功（空配置 {}）" if rebuilt else "失败，已用内存静态种子兜底")
    log(msg, tag="config")
    _alert(APP_NAME, msg, "config")


def _read_cfg():
    """静态种子 DEFAULT_CONFIG → 运行时覆盖层（后者优先）；坏文件降级不抛异常。

    以 DEFAULT_CONFIG 起步：文件缺失静默走种子；存在但损坏则备份现场并重建空配置，
    同步日志 + 弹窗告警（一次性），随后仍以种子起步返回完整默认配置。
    """
    merged = dict(DEFAULT_CONFIG)
    try:
        with open(RUNTIME_FILE, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        pass  # 缺失＝首次运行正常态，静默种子兜底，不备份不告警
    except (OSError, ValueError) as e:
        _heal_corrupt_runtime("%s: %s" % (type(e).__name__, e))
    else:
        if isinstance(data, dict):
            merged.update(data)
        else:
            _heal_corrupt_runtime("结构非对象(%s)" % type(data).__name__)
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
