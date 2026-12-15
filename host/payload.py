import datetime
import json
import os
import runpy
import sys
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import wbcredential
import logutil
from defaults import DEFAULT_CONFIG

CONFIG_FILE = os.environ.get("WB_CHECKIN_CONFIG") or os.path.join(
    BASE, "config.json")
RUNTIME_FILE = os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
    os.path.dirname(CONFIG_FILE), "state", "runtime.json")
SCHEDULE = [(0, 5)]  # checkin_time 解析失败时的兜底默认签到时点
RETRY_MAX = 6  # 网络类失败当日重试上限；间隔 10min*次数（累计约 3.5h）
SLEEP_SLICE_S = 60  # 主循环分段唤醒周期：时间配置改动 ≤60s 生效
_RENEW_FAILED_ALERTED = False  # 续签失败弹窗的进程内去重标记（B2，同轮只弹一条）
_PLUGIN_CONFIG_ALERTED = False  # 插件配置异常弹窗的进程内去重标记（独立于续签失败态）
PLUGINS = []  # [(fn, switch, role, module)]，_load_plugins 产出；编排 C″ 消费


# 日志来源前缀（有序，正文前缀匹配）：集中维护，调用点零改动。
# 用前缀而非子串：alert 正文含 "(activity zero)" 也不误归 activity。
_TAG_RULES = (
    ("checkin", "checkin"), ("verify", "checkin"),
    ("redeem", "redeem"), ("makeup", "makeup"),
    ("activation", "activation"), ("activity", "activity"),
    ("settle", "settle"),
    ("turing", "cred"), ("device token", "cred"), ("identity", "cred"),
    ("renew", "renew"), ("login token", "cred"), ("token", "cred"),
    ("daemon started", "sched"),
    ("next run", "sched"),
)
# 调度动态前缀（startup/schedule/probe-xxx trigger）不在行首，用子串兜底。
# 仅这三个词，不含 activity 等业务词，故 alert(含activity) 仍稳定归 sched。
_TAG_CONTAINS = (
    (" trigger ", "sched"), ("retry ", "sched"), ("alert ", "sched"),
)


def _infer_tag(msg):
    """按日志正文起始关键词推断来源标签；调度动态前缀用子串兜底；无命中 misc。"""
    low = msg.lower()
    for needle, tag in _TAG_RULES:
        if low.startswith(needle):
            return tag
    for needle, tag in _TAG_CONTAINS:
        if needle in low:
            return tag
    return "misc"


def log(msg, tag=None):
    """daemon 日志：时间戳之后加 [tag] 来源前缀（不换行首，兼容裁剪与 marker）。"""
    logutil.append("daemon", "[%s] %s" % (tag or _infer_tag(msg), msg))


def _alert(title, msg, tag):
    """统一告警通道：托盘气泡 + 置顶模态窗（通道由 tray_host 注入）。

    所有告警共用此入口，避免各处重复 globals().get / try-except 样板；
    通道缺失或异常一律降级为日志，绝不中断签到流程。tag 仅用于日志归类。
    """
    notify = globals().get("_tray_notify")
    if not notify:
        return
    try:
        notify(title, msg)
        log("alert -> 托盘气泡已发（%s）" % tag)
    except Exception as e:
        log("alert ERROR %s: %s" % (type(e).__name__, e))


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


def post(url, token, uid, domain, headers, body=None):
    """body 缺省 b"{}"（签到调用语义不变），兑换传 JSON 字节。"""
    req = urllib.request.Request(url,
                                 data=body if body is not None else b"{}",
                                 method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.getcode(), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, "ERR:" + str(e)


def post_stream(url, token, uid, domain, headers, body, on_line):
    """流式 POST：逐行回调 on_line(line)，用于 SSE 读到 [DONE] 收尾。

    仅 chat/completions 激活链路使用；复用已冻结的 urllib，零新增 import。
    on_line 返回 True 表示提前停止（如读到 [DONE]）。返回 HTTP 码。
    """
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            code = r.getcode()
            for raw in r:
                if on_line(raw.decode("utf-8", "replace").rstrip("\r\n")):
                    break
            return code
    except urllib.error.HTTPError as e:
        e.read()
        return e.code
    except Exception:
        return 0


def _resp_data(text):
    """从响应体取 data 对象；解析失败或缺失一律视为空对象（收敛预检/复核两处）。"""
    try:
        return (json.loads(text) or {}).get("data") or {}
    except Exception:
        return {}


def get(url, token, uid, domain, headers, timeout=15):
    """GET 变体（活跃度取数）：与 post() 同鉴权头，无 body。

    code 语义与 post() 一致——200 正常、HTTP 错码原样、网络错 0。
    """
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, "ERR:" + str(e)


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


def _renew_failed_alert():
    """续签失败即弹窗（B2）：不看天数，进程内按失败态去重一次。"""
    global _RENEW_FAILED_ALERTED
    if _RENEW_FAILED_ALERTED:
        return
    _RENEW_FAILED_ALERTED = True
    _alert("WorkBuddy 自动签到",
           "登录令牌自动续签失败，需人工介入：请启动并登录一次 "
           "WorkBuddy 客户端刷新登录态后重启本程序。", "renew failed")


def _switch_on(cfg, switch):
    """插件开关：缺省启用（True），仅显式 False 关闭。"""
    return cfg.get(switch, True) is not False


def _run(trigger):
    """C″ 编排（v3.23.0）：guard 前置换发 → primary 签到 → 401 force 重跑 → 普通 tick。"""
    global _RENEW_FAILED_ALERTED
    try:
        cfg = _read_cfg()
        _RENEW_FAILED_ALERTED = False  # 每轮重置去重，允许跨轮/跨天再次提醒

        # 按 role 取插件函数（META 自声明 + 目录发现 + 偏序拓扑，PLUGINS 已按序产出）
        guard_fns = [fn for fn, sw, role, mod in PLUGINS if role == "guard"]
        primary_fns = [fn for fn, sw, role, mod in PLUGINS if role == "primary"]
        normal_ticks = [(fn, sw) for fn, sw, role, mod in PLUGINS
                        if role not in ("guard", "primary")]

        # 1) 前置守卫：续签（剩余 <27 天且开关开）
        guard_ok = False
        for gfn in guard_fns:
            if not _switch_on(cfg, _GUARD_SWITCH):
                continue
            st = gfn(cfg)
            log("%s trigger guard -> %s" % (trigger, st))
            if st == "success":
                guard_ok = True
            elif st == "failed":
                _renew_failed_alert()

        # 2) 取身份（换发后重取即拿新 token）
        identity = wbcredential.get_identity()

        # 3) primary 签到：消费 result（run_once 函数体零改动，语义原样上抛）
        result = None
        pfn = primary_fns[0] if primary_fns else None
        if pfn and _switch_on(cfg, _PRIMARY_SWITCH):
            result = pfn(cfg, identity)
        log("%s trigger -> %s" % (trigger, result))

        # 4) 401 触发重跑：token_invalid 且前置未成功换发 → force 一次
        if result == "token_invalid" and not guard_ok:
            forced = False
            for gfn in guard_fns:
                if not _switch_on(cfg, _GUARD_SWITCH):
                    continue
                st = gfn(cfg, force=True)
                log("%s trigger guard(force) -> %s" % (trigger, st))
                if st == "success":
                    forced = True
                elif st == "failed":
                    _renew_failed_alert()
            if forced:
                identity = wbcredential.get_identity()  # 重取新 token
                if pfn and _switch_on(cfg, _PRIMARY_SWITCH):
                    result = pfn(cfg, identity)  # 重跑签到一次
                    log("%s trigger rerun -> %s" % (trigger, result))

        # 5) 结果分派：失败即弹合并去重；error 走网络重试；成功走复核
        if result == "token_invalid":
            # force 已失败则只弹续签失败条（B2 合并去重）；否则弹旧文案
            if not _RENEW_FAILED_ALERTED:
                _alert("WorkBuddy 自动签到",
                       "登录令牌在服务端已失效，今日签到未发出。"
                       "请人工介入刷新登录态后重启本程序。", "token invalid")
            return
        if result == "error":
            # _retry_network 随 checkin 插件导出，编排层消费（当日有限重试）
            retry_fn = globals().get("_RETRY_FN")
            if retry_fn:
                result = retry_fn(cfg)
        elif result in ("ok", "already (server confirmed)"):
            verify_fn = globals().get("_VERIFY_FN")
            if verify_fn and verify_fn(cfg, identity):
                log("verify -> ok (in activity calendar)")
            else:
                log("verify -> MISSING from activity calendar")
                _alert("WorkBuddy 自动签到",
                       "今日签到可能未生效（活动日历缺卡），"
                       "请打开客户端确认或使用补签卡。", "verify missing")

        # 6) 普通 tick（growth）按开关跑
        for fn, sw in normal_ticks:
            if _switch_on(cfg, sw):
                fn(cfg)
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e))


def _plugin_injected():
    """插件底座符号（注入集 13：11 现行 + RETRY_MAX + _token_expiry_info）。"""
    return {
        "log": log, "_alert": _alert, "get": get, "post": post,
        "post_stream": post_stream,
        "_resp_data": _resp_data, "_save_config": _save_config,
        "_parse_hhmm": _parse_hhmm, "SCHEDULE": SCHEDULE,
        "RETRY_MAX": RETRY_MAX,
        "_token_expiry_info": _token_expiry_info,  # renewal 用；runpy 多模块独立加载须各自注入
        "_tray_notify": globals().get("_tray_notify"),
        "_tray_balloon": globals().get("_tray_balloon"),
    }


def _discover_plugins(plugins_dir, injected):
    """扫 plugins/*.py → runpy 读 META → 校验契约；返回有序节点列表。

    契约非法 / 导入失败 → 记 error 跳过该节点（防自锁）；重名 → ValueError(fail-fast)。
    节点结构：{"name","role","ticks":[(fn,sw)...],"module","order","depends_on"}
    """
    nodes, seen = [], set()
    for fn in sorted(os.listdir(plugins_dir)):
        if not fn.endswith(".py"):
            continue
        path = os.path.join(plugins_dir, fn)
        try:
            ns = runpy.run_path(path, init_globals=dict(injected))
        except Exception as e:
            log("plugin load ERROR %s: %s: %s" % (fn, type(e).__name__, e))
            continue
        meta = ns.get("META")
        if not isinstance(meta, dict):
            log("plugin meta invalid: %s: 缺少 META(dict)" % fn)
            continue
        name = meta.get("name")
        role = meta.get("role")
        ticks, switches = meta.get("ticks"), meta.get("switches", [])
        if not name or role not in ("guard", "primary", "normal") \
                or not isinstance(ticks, list) or not ticks \
                or not isinstance(switches, list) or len(switches) != len(ticks) \
                or any(not callable(ns.get(t)) for t in ticks):
            log("plugin meta invalid: %s: 契约不合规" % fn)
            continue
        if name in seen:
            raise ValueError("plugin config: 节点重名 %s" % name)
        seen.add(name)
        pairs = [(ns[t], switches[i]) for i, t in enumerate(ticks)]
        # verify_checkin / _retry_network 随插件导出，编排层消费（非 tick、不入 PLUGINS）
        if callable(ns.get("verify_checkin")):
            globals()["_VERIFY_FN"] = ns["verify_checkin"]
        if callable(ns.get("_retry_network")):
            globals()["_RETRY_FN"] = ns["_retry_network"]
        nodes.append({
            "name": name, "role": role, "ticks": pairs, "module": fn,
            "order": meta.get("order", 999),
            "depends_on": meta.get("depends_on") or [],
        })
    return nodes


def _topo_order(nodes):
    """depends_on 偏序拓扑（跨 role 边照常连）；order 同层 tie-breaker；环/自依赖/未知依赖 fail-fast。"""
    by_name = {n["name"]: n for n in nodes}
    indeg = {n["name"]: 0 for n in nodes}
    succ = {n["name"]: [] for n in nodes}
    for n in nodes:
        nm = n["name"]
        for dep in n["depends_on"]:
            if dep == nm:
                raise ValueError("plugin config: 自依赖 %s -> %s" % (nm, dep))
            if dep not in by_name:
                raise ValueError("plugin config: 未知依赖 %s -> %s" % (nm, dep))
            indeg[nm] += 1
            succ[dep].append(nm)
    ready = [n for n in nodes if indeg[n["name"]] == 0]
    out = []
    while ready:
        ready.sort(key=lambda n: (n["order"], n["name"]))
        cur = ready.pop(0)
        out.append(cur)
        for nxt in succ[cur["name"]]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(by_name[nxt])
    if len(out) != len(nodes):
        raise ValueError("plugin config: 依赖环检测失败")
    return out


def _plugin_config_alert(err):
    """插件配置异常一次性弹窗（独立于续签失败态）。"""
    global _PLUGIN_CONFIG_ALERTED
    log("plugin config ERROR: %s" % err)
    if not _PLUGIN_CONFIG_ALERTED:
        _PLUGIN_CONFIG_ALERTED = True
        _alert("WorkBuddy 自动签到", "插件配置异常，需人工介入。", "plugin config")


def _load_plugins():
    """目录自动发现 + META 自声明 + 偏序拓扑 → 产出 PLUGINS。

    保留 runpy 两坑纪律：①插件改状态须 fn.__globals__（本加载器只读函数引用，
    状态留在各自插件模块 globals）；②plugins/ 入 sys.path（冻结态须显式）。
    """
    plugins_dir = os.path.join(BASE, "plugins")
    if not os.path.isdir(plugins_dir):
        log("plugins dir missing: %s" % plugins_dir)
        return []
    if plugins_dir not in sys.path:
        sys.path.insert(0, plugins_dir)
    try:
        nodes = _discover_plugins(plugins_dir, _plugin_injected())
        ordered = _topo_order(nodes)
    except ValueError as e:
        _plugin_config_alert(e)
        return []
    out = []
    for node in ordered:
        for fn, sw in node["ticks"]:
            out.append((fn, sw, node["role"], node["module"]))
    return out


PLUGINS = _load_plugins()
_GUARD_SWITCH = "renewal_enabled"
_PRIMARY_SWITCH = "checkin_enabled"


def main():
    log("daemon started")
    _run("startup")
    while True:
        cfg = _read_cfg()
        target = next_run_at(cfg)
        log("next run at " + target.strftime("%Y-%m-%d %H:%M:%S"))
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
                       "/".join(fmt % t for t in new_sched)), "sched")
                cfg = new_cfg
                target = next_run_at(cfg)
                log("next run at " + target.strftime("%Y-%m-%d %H:%M:%S"))
                continue
            cfg = new_cfg
        _run("schedule")


if __name__ == "__main__":
    main()
