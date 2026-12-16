# -*- coding: utf-8 -*-
"""临时诊断插件：把存疑字段的接口回参采样到独立日志 field_probe.log。

由 payload._load_plugins() 自动发现（role=normal，默认启用、同日间隔≥6 小时、跨日立即采样）。
底座符号 get/post 由 payload 注入；logutil/wbcredential 直接 import。
不含写接口：连登兑换到账四键由 growth 的 RAW 日志记录，本插件不触发兑换。

定案完成后删除本文件即完全移除，不残留钩子。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="field_probe", role="normal",
    ticks=("_field_probe_tick",), switches=("field_probe_enabled",),
    depends_on=(), order=900,
    provides=frozenset(), requires=frozenset({"cfg"}),
    phase="normal",
    hooks={},
    desc="临时：存疑字段白名单采样到独立日志（同日≥6 小时，跨日立即）",
)
import datetime
import json

import logutil
import wbcredential

_LOG = "field_probe"
_SAMPLE_MIN_SECONDS = 6 * 3600    # 同一自然日内两次采样最小间隔（跨日不受此限，立即采）
_REDACT_KEYS = ("token", "refresh", "secret", "password", "uin", "phone", "email")
_KNOWN_KEYS = {}                  # name -> set(叶子键路径)；首采建基线，后续只报新增
_BASELINES_LOADED = False         # 进程内只从日志恢复一次基线，之后用内存态

# 白名单：只采存疑字段 + 判读所需的最小交叉锚点；路径按点号展开为扁平键。
_FIELDS = {
    "streak": (
        "streak.days", "streak.month_total_days", "streak.month_consumed_days",
        "streak.next_tier", "streak.next_tier_remaining",
        "redemption_status.tier_7d_status", "redemption_status.tier_14d_status",
        "redemption_status.tier_28d_status", "redemption_status.remaining_days",
    ),
    "heatmap": ("today.date", "today.score", "today.is_active"),
}
_STATUS_FIELDS = (
    "today_checked_in", "today_credit", "streak_days", "total_credits",
    "is_streak_day", "next_streak_day", "streak_bonus_days", "streak_bonus_credit",
    "week_checkin_days", "week_progress", "checkin_dates",
)


def _safe(obj):
    """脱敏：key 命中敏感词的叶子替换为 ***（令牌类不落盘）。"""
    if isinstance(obj, dict):
        return {k: ("***" if any(w in str(k).lower() for w in _REDACT_KEYS)
                    else _safe(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_safe(v) for v in obj]
    return obj


def _dig(obj, path):
    """按点号路径取值，任一层缺失返回 None。"""
    cur = obj
    for seg in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(seg)
    return cur


def _leaf_paths(obj, prefix=""):
    """收集叶子键路径（点号）；数组取首元素代表，避免逐元素膨胀。"""
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = (prefix + "." + k) if prefix else k
            if isinstance(v, dict) and v:
                out |= _leaf_paths(v, p)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                out |= _leaf_paths(v[0], p + "[]")
            else:
                out.add(p)
    return out


def _load_baselines():
    """从 field_probe.log 恢复各接口基线（取每条 BASELINE 行的最后一条）。

    日志不存在/损坏/键路径非法均静默跳过——等价首采，不阻断采样。
    BASELINE 行格式：`<stamp> <name> BASELINE: ["k1","k2",...]`
    """
    try:
        path = logutil.log_path(_LOG)
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                # 行格式：`YYYY-MM-DD HH:MM:SS <name> BASELINE: <json>`
                # stamp 自身含一个空格，故 split(" ", 3) 得 [日期, 时间, name, "BASELINE: <json>"]
                parts = line.rstrip("\n").split(" ", 3)
                if len(parts) != 4 or not parts[3].startswith("BASELINE:"):
                    continue
                try:
                    keys = json.loads(parts[3][len("BASELINE:"):].strip())
                except (ValueError, TypeError):
                    continue
                if isinstance(keys, list) and all(isinstance(k, str) for k in keys):
                    _KNOWN_KEYS[parts[2]] = set(keys)
    except (OSError, ValueError):
        pass


def _snap(name, code, text):
    """单接口回参快照：只写白名单字段，全文数组与 UI 素材不落盘。"""
    global _BASELINES_LOADED
    if code != 200:
        logutil.append(_LOG, "%s -> HTTP %s %s" % (name, code, text[:120]))
        return
    try:
        data = (json.loads(text) or {}).get("data") or {}
    except Exception as e:
        logutil.append(_LOG, "%s -> parse ERROR %s" % (name, type(e).__name__))
        return
    if name in _FIELDS:
        picked = {p: _dig(data, p) for p in _FIELDS[name]}
        if name == "heatmap":
            cells = data.get("cells")
            picked["score_gt0_days"] = sum(
                1 for c in cells if isinstance(c, dict) and (c.get("score") or 0) > 0
            ) if isinstance(cells, list) else None
            picked["recent3"] = [
                {k: c.get(k) for k in ("date", "score")} for c in cells[-3:]
            ] if isinstance(cells, list) else None
    elif name.endswith("checkin-activity-status"):
        picked = {p: _dig(data, p) for p in _STATUS_FIELDS}
    elif name.endswith("checkin-status"):
        picked = {"all_zero": all(
            v in (None, 0, False, "") for v in
            (_dig(data, p) for p in ("today_checked_in", "today_credit",
                                     "streak_days", "total_credits"))
        )}
    else:
        picked = {"unhandled": True}
    # 新键名告警：进程内首次采样从日志恢复基线（重启不丢），首采无基线则建基线静默。
    # 基线变化时落盘一行（取最后一条恢复），只在增删键时写，不制造每采噪音。
    if not _BASELINES_LOADED:
        _load_baselines()
        _BASELINES_LOADED = True
    paths = _leaf_paths(data)
    known = _KNOWN_KEYS.get(name)
    if known is None:
        _KNOWN_KEYS[name] = paths
        logutil.append(_LOG, "%s BASELINE: %s" % (name, json.dumps(sorted(paths))))
    else:
        added = sorted(paths - known)
        if added:
            logutil.append(_LOG, "%s NEW KEYS: %s" % (name, ",".join(added)))
        if paths != known:
            _KNOWN_KEYS[name] = paths
            logutil.append(_LOG, "%s BASELINE: %s" % (name, json.dumps(sorted(paths))))
    logutil.append(_LOG, "%s %s" % (name, json.dumps(_safe(picked), ensure_ascii=False)))


def _read_last_sample():
    """从 field_probe.log 最后一条 sample begin 行取上次采样时间（跨进程）。

    sample begin 行自带 ISO 时间戳，即采样时刻的唯一记录，无需另设状态文件。
    日志缺失/损坏/无该行 → 返回 None 等价首采，不阻断（同 _load_baselines 风格）。
    """
    try:
        last = None
        with open(logutil.log_path(_LOG), "r", encoding="utf-8") as f:
            for line in f:
                if "=== sample begin " not in line:
                    continue
                # 行格式：`YYYY-MM-DD HH:MM:SS === sample begin <ISO> ===`
                iso = line.split("=== sample begin ", 1)[1].split(" ===", 1)[0]
                last = datetime.datetime.fromisoformat(iso.strip())
        return last
    except (OSError, ValueError):
        return None


def _field_probe_tick(cfg):
    """同日间隔≥6 小时、跨日立即采样（跨进程）：只读采 streak / heatmap / 两个签到状态端点。"""
    now = datetime.datetime.now()
    last = _read_last_sample()
    # 跨日（含跨进程重启后的旧日志）无视 6h 限制立即采；仅同一自然日内守 ≥6h。
    if (last is not None and last.date() == now.date()
            and (now - last).total_seconds() < _SAMPLE_MIN_SECONDS):
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        logutil.append(_LOG, "identity ERROR %s: %s" % (type(e).__name__, e))
        return
    token, uid, domain = identity
    base = cfg["api_base"].rstrip("/")
    headers = cfg.get("auth_headers")
    # sample begin 行自带 ISO 时间戳，既是日志也是上次采样时间的唯一记录
    logutil.append(_LOG, "=== sample begin %s ===" % now.isoformat(timespec="seconds"))
    code, text = get(base + "/activity/growth/streak", token, uid, domain, headers)
    _snap("streak", code, text)
    code, text = get(base + "/activity/growth/heatmap", token, uid, domain, headers)
    _snap("heatmap", code, text)
    for path in cfg.get("checkin_status_paths", []):
        code, text = post(base + path, token, uid, domain, headers)
        _snap(path, code, text)
    logutil.append(_LOG, "=== sample end ===")
