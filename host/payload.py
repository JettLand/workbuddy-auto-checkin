import datetime
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import winreg

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import wbcredential

CONFIG_FILE = os.environ.get("WB_CHECKIN_CONFIG") or os.path.join(
    BASE, "config.json")
LOG = os.path.join(BASE, "logs", "daemon.log")
SCHEDULE = [(0, 5)]  # checkin_time 解析失败时的兜底默认签到时点
RETRY_MAX = 6  # 网络类失败当日重试上限；间隔 10min*次数（累计约 3.5h）
# 活跃度巡检（v3.9.0）：时点可配置、有限自愈、服务端权威判据
SLEEP_SLICE_S = 60  # 主循环分段唤醒周期：时间配置改动 ≤60s 生效
ACTIVITY_RETRY_WINDOW_H = 2  # 巡检机会窗口＝阈值起 2h（兼作重试时间上界）
CHECKIN_REDEEM_OFFSET_MIN = 5  # 兑换/早检窗口＝签到时点 + 5min（绑定签到时点，非独立硬编码）
_ACTIVITY_RETRY_MAX = 3  # 单日检测失败重试次数上限
_ACTIVITY_RETRY_COUNT = 0
_ACTIVITY_CHECKED_DATE = None  # 当日检测完成（活跃/零活跃告警）日期
_ACTIVITY_LAST_DATE = None  # 计数跨日归零用
# 签到后活跃度早检（v3.11.0）：确认定时对话任务是否成功点亮，独立于 16:00 巡检
_EARLY_ACTIVE_DATE = None  # 当日早检出结论（active 或告警已发）的日期
_EARLY_FIRST_ZERO = None  # 首次查到 0 活跃的时刻（datetime，复查节流用）
_EARLY_LAST_DATE = None  # 计数跨日归零用
EARLY_RECHECK_MIN = 10  # 首次 0 活跃后的复查间隔（分钟）
_ACTIVITY_PATH_CANDIDATES = [  # 接口漂移自探测候选（≤3，超时 ≤5s）
    "/activity/growth/heatmap",
    "/activity/growth/heat-map",
    "/activity/growth/calendar",
]
_ACTIVITY_BASE_CANDIDATES = [  # base 变体（主 base 失败时有限探测）
    "https://copilot.tencent.com/v2",
    "https://www.workbuddy.cn/v2",
]
_EXPIRY_WARNED = False  # 登录令牌到期弹窗的进程内去重标记
_EXPIRY_LOG_WARNED = False  # 登录令牌到期日志警告的进程内去重标记
# 连登奖励自动兑换（v3.10.0）：延迟窗口 + pending 不计数 + 有限重试
_REDEEM_RETRY_MAX = 3  # 真失败（401/网络/兑换 POST 失败）重试上限
REDEEM_POLL_MIN = 10  # 机会点节流：兑换 GET 最小间隔（分钟）
_REDEEM_RETRY_COUNT = 0
_REDEEM_CHECKED_DATE = None  # 当日完成日期（成功/全 claimed/abandoned）
_REDEEM_LAST_DATE = None  # 计数跨日归零用
_REDEEM_LAST_ATTEMPT = None  # 上次机会点时刻（datetime，节流用）


def log(msg):
    line = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + msg
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def _new_client_token():
    """生成标准 UUID4 字符串作兑换幂等 token，不依赖 uuid 模块。

    冻结 exe（引导器模式仅冻结 boot.py）的 hidden-import 集合未含 uuid，
    import uuid 会令 payload 线程启动即崩（no-console 静默吞异常，表现为
    当前信息页恒空）。用 os.urandom 就地构造等价 UUID4：version=4、
    variant=10xx，格式与 uuid.uuid4() 完全一致，服务端幂等语义不变。
    """
    b = bytearray(os.urandom(16))
    b[6] = (b[6] & 0x0F) | 0x40  # version 4
    b[8] = (b[8] & 0x3F) | 0x80  # RFC 4122 variant (10xxxxxx)
    h = b.hex()
    return "%s-%s-%s-%s-%s" % (h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])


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
        log("alert -> tray balloon sent (%s)" % tag)
    except Exception as e:
        log("alert ERROR %s: %s" % (type(e).__name__, e))


def _save_config(updates, cfg=None):
    """原子写回 config 的若干键（tmp+json.dump+os.replace）。

    供设备令牌发现（一次写 4 键，保持原子性）与活跃度路径自探测共用；
    失败记日志返回 False，不抛异常（两类场景均属"写回失败但主流程可继续"）。
    cfg 传入时以其内存值为基准合并（设备令牌发现，保留原语义），
    否则从磁盘重读（活跃度自探测，避免覆盖 GUI 确认保存的并发写入）。
    """
    try:
        if cfg is not None:
            merged = dict(cfg)
        else:
            with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
                merged = json.load(f)
        merged.update(updates)
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
        return True
    except (OSError, ValueError) as e:
        log("config write failed: %s" % e)
        return False


def _registry_roots():
    """从卸载登记表找 WorkBuddy 安装根（覆盖自定义安装位置）。"""
    out = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for path in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                     r"SOFTWARE\WOW6432Node\Microsoft\Windows"
                     r"\CurrentVersion\Uninstall"):
            try:
                key = winreg.OpenKey(hive, path)
            except OSError:
                continue
            try:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        sub = winreg.OpenKey(key, winreg.EnumKey(key, i))
                        name = winreg.QueryValueEx(sub, "DisplayName")[0]
                        if "workbuddy" not in str(name).lower():
                            continue
                        try:
                            loc = winreg.QueryValueEx(
                                sub, "InstallLocation")[0]
                            if loc:
                                out.append(os.path.normpath(loc))
                                continue
                        except OSError:
                            pass
                        try:
                            icon = winreg.QueryValueEx(
                                sub, "DisplayIcon")[0]
                            exe = str(icon).split(",")[0].strip().strip('"')
                            if exe.lower().endswith(".exe"):
                                out.append(os.path.dirname(exe))
                        except OSError:
                            pass
                    except OSError:
                        continue
            finally:
                winreg.CloseKey(key)
    return out


def _candidate_roots(cfg):
    """客户端安装根候选（有序去重）：配置路径上溯 → 注册表 → 常见位置（环境变量拼接）
    → 各根下 versions/* 子目录（客户端 5.12+ 改为版本化安装布局）。"""
    roots = []
    addon = (os.environ.get("WB_CHECKIN_TURING_ADDON")
             or cfg.get("turing_addon_dir") or "").strip()
    if addon:
        roots.append(os.path.normpath(os.path.join(
            os.path.dirname(os.path.normpath(addon)),
            "..", "..", "..", "..")))
    roots.extend(_registry_roots())
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            roots.append(os.path.join(base, "WorkBuddy"))
    expanded = []
    for base in roots:
        expanded.append(base)
        try:
            vdir = os.path.join(base, "versions")
            if os.path.isdir(vdir):
                for name in sorted(os.listdir(vdir), reverse=True):
                    sub = os.path.join(vdir, name)
                    if os.path.isdir(sub):
                        expanded.append(sub)
        except OSError:
            pass
    seen, out = set(), []
    for r in expanded:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


def _turing_params(cfg):
    """缓存式自适应解析图灵盾参数，返回 (addon, channelId, name, version)。

    配置有效（addon 目录存在且参数齐）→ 直读；失效/缺失 → 按候选根
    动态发现（cli/product.json 单文件取 channelId/applicationName/
    genieVersion，addon 同树推导）并原子写回 config.json；发现全败但
    addon 可用时用配置值/默认值兜底直发；连 addon 都没有则发警告
    弹窗并返回 None。
    """
    addon = (os.environ.get("WB_CHECKIN_TURING_ADDON")
             or cfg.get("turing_addon_dir") or "").strip()
    if (addon and os.path.isdir(addon)
            and cfg.get("turing_channel_id")
            and cfg.get("turing_product_name")
            and cfg.get("turing_product_version")):
        return (addon, int(cfg["turing_channel_id"]),
                str(cfg["turing_product_name"]),
                str(cfg["turing_product_version"]))
    for root in _candidate_roots(cfg):
        pj = os.path.join(root, "resources", "app.asar.unpacked",
                          "cli", "product.json")
        new_addon = os.path.join(root, "resources", "app.asar.unpacked",
                                 "native", "turing-sdk")
        if not (os.path.isfile(pj) and os.path.isdir(new_addon)):
            continue
        try:
            with open(pj, "r", encoding="utf-8") as f:
                prod = json.load(f)
            cid = int(((prod.get("config") or {})
                       .get("turingSdk") or {}).get("channelId") or 0)
            name = prod.get("applicationName")
            ver = prod.get("genieVersion")
        except (OSError, ValueError):
            continue
        if not (cid and name and ver):
            continue
        params = {"turing_addon_dir": new_addon.replace("\\", "/"),
                  "turing_channel_id": cid,
                  "turing_product_name": name,
                  "turing_product_version": ver}
        # 不传 cfg：从磁盘重读再合并，避免覆盖 GUI「确认保存」并发写入的时点键
        if _save_config(params):
            log("turing params discovered at %s -> config updated" % root)
        else:
            log("turing config write failed (discovery at %s)" % root)
        cfg.update(params)
        return (new_addon, cid, name, ver)
    if addon and os.path.isdir(addon):
        # 动态发现优先；以下仅为全败最后兜底（version 随 config 现值更新）
        return (addon, int(cfg.get("turing_channel_id") or 109144),
                str(cfg.get("turing_product_name") or "WorkBuddy"),
                str(cfg.get("turing_product_version") or "5.12.3"))
    log("turing discovery failed entirely")
    _alert("WorkBuddy 自动签到",
           "图灵盾参数自动发现失败，今日签到可能不计入活动日历，"
           "请检查 WorkBuddy 客户端是否已安装。", "turing")
    return None


def device_token(cfg):
    """本地加载客户端图灵 SDK 产出设备令牌；不可用返回 None（退化为无令牌直发）。

    客户端 11-20 升级后签到活动日历按设备令牌事后校验，无令牌的签到
    会"当场受理但不入日历"。参数走缓存式自适应（见 _turing_params）：
    首次运行动态发现并写入 config.json，后续直读，配置失效自动重拉
    更新，全部失败发警告弹窗——源码不含绝对路径，升级免维护。

    参数对齐客户端实态（2026-11-23 内存取证）：客户端实时令牌为单段
    v3 令牌（无设备信息附加段），后台刷新通道 includesOutdatedMessage
    为 false，故 includesDeviceInfo:false + includesOutdatedMessage:false，
    产出与客户端同构同世代（长度随世代 683~699 漂移，属正常时效编码）。
    """
    p = _turing_params(cfg)
    if p is None or shutil.which("node") is None:
        return None
    addon, cid, name, ver = p
    script = (
        "const b=require(%r);"
        "b.configure(%d,%r,%r);"
        "b.fetchDeviceToken({usingCachedMessage:true,"
        "includesOutdatedMessage:false,includesDeviceInfo:false,timeoutMs:15000})"
        ".then(t=>console.log(t),"
        "e=>{console.error(e&&(e.codeName||e.message));process.exit(1)})"
    ) % (addon, cid, name, ver)
    try:
        r = subprocess.run(["node", "-e", script], capture_output=True,
                           text=True, timeout=30,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        token = r.stdout.strip().splitlines()[-1] if r.returncode == 0 else ""
        return token if token.startswith("v3:") else None
    except Exception:
        return None


def checkin_headers(cfg, token):
    h = dict(cfg.get("auth_headers") or {})
    if token:
        h["X-Device-Token"] = token
    return h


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


def _announce_success(text):
    """签到受理 200 时输出明确成功日志与托盘信息气泡（轻量，不弹模态窗）。"""
    credit = streak = "?"
    try:
        d = json.loads(text) or {}
        data = d.get("data") or {}
        if d.get("credit") is not None or data.get("credit") is not None:
            credit = d.get("credit") if d.get("credit") is not None \
                else data.get("credit")
        if d.get("streak_days") is not None or data.get("streak_days") \
                is not None:
            streak = d.get("streak_days") if d.get("streak_days") is not None \
                else data.get("streak_days")
    except Exception:
        pass
    log("checkin SUCCESS: credit +%s, streak %s days" % (credit, streak))
    balloon = globals().get("_tray_balloon")
    if balloon:
        try:
            balloon("签到成功", "今日积分 +%s，连续签到 %s 天" % (credit, streak))
        except Exception as e:
            log("success balloon ERROR %s: %s" % (type(e).__name__, e))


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


def _activity_fetch(cfg, token, uid, domain, paths, timeout=15):
    """遍历候选路径取 heatmap data.today。

    返回 (kind, today)：kind='ok' 拿到 today 字典；'auth' 令牌/网络错；
    'missing' 全部路径 404 或字段缺失。三种 kind 供上层分别处置。
    """
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")
    for path in paths:
        code, text = get(base + path, token, uid, domain, headers, timeout)
        if code == 200:
            today = (_resp_data(text).get("today") or {})
            if isinstance(today, dict) and today:
                return "ok", today
        elif code in (401, 403) or code == 0:
            return "auth", None
    return "missing", None


def _activity_rediscover(cfg, token, uid, domain):
    """接口漂移自探测：候选路径 × base 变体有限探测一轮。

    命中返回新 path 并原子写回 config.activity_paths；全败返回 None。
    候选数 ≤3、单次超时 ≤5s；只处理 404/字段缺失，不覆盖 auth 错误。
    """
    for base in _ACTIVITY_BASE_CANDIDATES:
        probe_cfg = dict(cfg)
        probe_cfg["api_base"] = base
        for path in _ACTIVITY_PATH_CANDIDATES:
            kind, today = _activity_fetch(
                probe_cfg, token, uid, domain, [path], timeout=5)
            if kind == "ok":
                if _save_config({"activity_paths": [path]}):
                    log("activity path rediscovered -> %s (base %s)"
                        % (path, base))
                else:
                    log("activity path rediscovered -> %s (config write failed)"
                        % path)
                cfg["activity_paths"] = [path]
                cfg["api_base"] = base
                return path
            if kind == "auth":
                # 探测途中令牌失效：不做替换，交上层按 auth 处置
                return None
    return None


def check_activity(cfg, identity):
    """当日活跃度巡检：服务端权威判据 today.is_active，零活跃告警。

    identity 由主循环注入，与签到同凭证语义。返回 True=检测完成
    （活跃/零活跃告警/已判定不打扰），False=失败（触发有限重试）。
    失败一律只记日志、不弹窗，避免登录态失效时误报 0 活跃。
    """
    global _ACTIVITY_RETRY_COUNT, _ACTIVITY_CHECKED_DATE, _ACTIVITY_LAST_DATE
    today = datetime.date.today().isoformat()
    if _ACTIVITY_CHECKED_DATE == today:
        return True  # 去重（正常由 _activity_due 拦截，此处双保险）
    if _ACTIVITY_LAST_DATE != today:
        _ACTIVITY_RETRY_COUNT = 0
        _ACTIVITY_LAST_DATE = today
    token, uid, domain = identity
    paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
    kind, data = _activity_fetch(cfg, token, uid, domain, paths)
    if kind == "missing":
        if _activity_rediscover(cfg, token, uid, domain) is not None:
            kind, data = _activity_fetch(cfg, token, uid, domain,
                                         cfg.get("activity_paths"))
    if kind == "auth":
        log("activity check skipped (token/network)")
        return False
    if kind != "ok" or not data:
        log("activity path unavailable")
        return False
    active = data.get("is_active")
    score = data.get("score") or 0
    if active is True or (active is None and isinstance(score, (int, float))
                          and score > 0):
        log("activity check -> active (score=%s)" % score)
    else:
        log("activity check -> ZERO (score=%s)" % score)
        _alert("WorkBuddy 自动签到",
               "今日活跃度为 0，请打开 WorkBuddy 完成一次对话以点亮"
               "活跃地图", "activity zero")
    _ACTIVITY_CHECKED_DATE = today
    _ACTIVITY_RETRY_COUNT = 0
    return True


def _activity_early_tick(cfg, probe=False):
    """签到后活跃度早检：确认定时对话任务是否点亮活跃地图（v3.11.0）。

    与兑换共用由 checkin_time 派生的窗口（签到后 5 分钟），零新增配置。
    与 16:00 常规巡检状态独立——不碰 _ACTIVITY_CHECKED_DATE，巡检当日仍会
    再查一次，互不干扰。首次查到 0 不急报（对话自动化可能尚未跑完），隔
    EARLY_RECHECK_MIN 分钟复查仍为 0 才弹窗，抑制误报。

    probe=True 时不发弹窗（供机检探针纯逻辑验证），返回值语义不变。
    返回 (done, alerted)：done=当日已出结论，alerted=本次发了告警。
    """
    global _EARLY_ACTIVE_DATE, _EARLY_FIRST_ZERO, _EARLY_LAST_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前，复用 _activity_tick 同类 bug 教训）
    if _EARLY_LAST_DATE != today:
        _EARLY_ACTIVE_DATE = None
        _EARLY_FIRST_ZERO = None
        _EARLY_LAST_DATE = today
    if _EARLY_ACTIVE_DATE == today:
        return True, False  # 当日已出结论
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if not (threshold <= now < end):
        return False, False  # 未到时点或过点不补
    if _EARLY_FIRST_ZERO is not None and (
            now - _EARLY_FIRST_ZERO).total_seconds() < EARLY_RECHECK_MIN * 60:
        return False, False  # 复查节流：距首次 0 未满 10min
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activity early identity ERROR %s: %s" % (type(e).__name__, e))
        return False, False  # 令牌错只记日志，下个机会点再试（同 check_activity）
    token, uid, domain = identity
    paths = cfg.get("activity_paths") or ["/activity/growth/heatmap"]
    kind, data = _activity_fetch(cfg, token, uid, domain, paths)
    if kind != "ok" or not data:
        log("activity early check skipped (token/network/path)")
        return False, False  # 接口/令牌错只记日志，不误报
    active = data.get("is_active")
    score = data.get("score") or 0
    if active is True or (active is None and isinstance(score, (int, float))
                          and score > 0):
        log("activity early -> active (score=%s, probe=%s)" % (score, probe))
        _EARLY_ACTIVE_DATE = today
        return True, False
    # 零活跃：首次只记时刻不弹窗；复查仍 0 才告警
    if _EARLY_FIRST_ZERO is None:
        _EARLY_FIRST_ZERO = now
        log("activity early -> ZERO first seen (score=%s), "
            "recheck after %dmin" % (score, EARLY_RECHECK_MIN))
        return False, False
    log("activity early -> ZERO recheck still zero (score=%s)" % score)
    _EARLY_ACTIVE_DATE = today
    if not probe:
        _alert("WorkBuddy 自动签到",
               "签到后活跃度检测为 0，定时对话任务可能失败——请确认今日"
               "已完成一次对话以点亮活跃地图（签到积分与活跃地图是两套体系）。",
               "activity early zero")
    return True, True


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


def _warn_token_expiry(deadline, remain):
    """登录令牌到期双层预警：≤7 天日志警告、≤1 天弹窗告警，各自进程内只提醒一次。

    客户端有 refreshToken 自动续期，临近到期多为客户端长期未运行，提醒
    用户启动一次客户端刷新登录态。已过期（remain<0）由 route_a 硬阻断，
    此处不弹窗——避免与凭证失败报错重复。
    """
    global _EXPIRY_WARNED, _EXPIRY_LOG_WARNED
    if remain is None or remain < 0:
        return
    if remain <= 7 and not _EXPIRY_LOG_WARNED:
        _EXPIRY_LOG_WARNED = True
        log("token expiry warning: expires %s, %.2f days remaining (<=7d)"
            % (deadline, remain))
    if remain <= 1 and not _EXPIRY_WARNED:
        _EXPIRY_WARNED = True
        _alert("WorkBuddy 自动签到",
               "登录令牌将在 1 天内到期（%s，剩余 %.1f 天），签到可能失败。"
               "请启动并登录一次 WorkBuddy 客户端以刷新登录态。"
               % (deadline, remain), "token expiry")


def run_once(cfg, identity):
    """单次签到：cfg 与 identity 由 _run 统一读取一次后注入（#2+#5 收敛）。"""
    token, uid, domain = identity
    deadline, remain = _token_expiry_info(cfg)
    if deadline:
        log("login token expiry: %s (%.2f days remaining)"
            % (deadline, remain))
    else:
        log("login token expiry: unavailable")
    _warn_token_expiry(deadline, remain)
    log("identity source: %s" % wbcredential._LAST_IDENTITY_SOURCE)
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = checkin_headers(cfg, device_token(cfg))
    if headers.get("X-Device-Token"):
        log("device token ready len=%d" % len(headers["X-Device-Token"]))
    else:
        log("device token unavailable; posting without it")
    # 服务端有效期检测：状态端点（复用同一 Bearer）若齐全地以 401/403
    # 拒绝、且无任何 200，判登录令牌在服务端已失效——提前短路，不发无效
    # 签到 POST。网络错误 code=0 不参与判定；任一 200 即视为令牌有效。
    auth_rejected = False
    auth_accepted = False
    for path in cfg.get("checkin_status_paths") or []:
        code, text = post(base + path, token, uid, domain, cfg.get("auth_headers"))
        if code in (401, 403):
            auth_rejected = True
            continue
        if code != 200:
            continue
        auth_accepted = True
        data = _resp_data(text)
        if data.get("active") is False:
            return "inactive"
        if data.get("today_checked_in") is True:
            return "already"
        break
    if auth_rejected and not auth_accepted:
        log("token validity -> invalid (server 401/403 on status endpoints)")
        return "token_invalid"
    for path in cfg.get("checkin_paths") or []:
        code, text = post(base + path, token, uid, domain, headers)
        log("checkin %s -> %s %s" % (path, code, text[:160]))
        if code == 200:
            _announce_success(text)
            return "ok"
        if code in (401, 403):
            return "auth_failed"
        try:
            payload = json.loads(text) or {}
        except Exception:
            payload = {}
        if code == 400 and (payload.get("code") == 10001
                            or "已签到" in (payload.get("msg") or "")):
            return "already (server confirmed)"
    return "error"


def verify_checkin(cfg, identity):
    """复核今日签到是否真实到账。

    客户端升级后服务端按设备令牌"当场受理、事后判定"，直发返回 200
    不代表到账（21/22 缺卡成因）。缺卡间隔重试一次再判定，宁可迟报
    不漏报；checkin-status 为假状态，仅 activity-status 可作真源。

    checkin_dates 字段实测恒返回 null，原「今日在日期列表」判据长期
    失效；改用 today_checked_in + today_credit 双条件确认（真状态才带
    今日积分，假状态全 0）。identity 由 _run 注入，与签到同一次凭证，
    避免重复取凭证漂移。
    """
    token, uid, domain = identity
    base = (cfg.get("api_base") or "").rstrip("/")
    for attempt in (1, 2):
        for path in cfg.get("checkin_status_paths") or []:
            code, text = post(base + path, token, uid, domain,
                              cfg.get("auth_headers"))
            if code != 200:
                continue
            data = _resp_data(text)
            if (data.get("today_checked_in") is True
                    and (data.get("today_credit") or 0) > 0):
                return True
        if attempt == 1:
            time.sleep(8)
    return False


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


def _activity_bounds(cfg):
    """当日巡检窗口 (threshold, window_end)；时间非法回落 16:00。"""
    parsed = _parse_hhmm((cfg or {}).get("activity_check_time")) or (16, 0)
    now = datetime.datetime.now()
    threshold = now.replace(hour=parsed[0], minute=parsed[1],
                            second=0, microsecond=0)
    return threshold, threshold + datetime.timedelta(
        hours=ACTIVITY_RETRY_WINDOW_H)


def _activity_due(cfg):
    """活跃度巡检机会点：阈值 <= now < 阈值+2h 且当日未检测完成。

    窗口上界与有限重试共用一个常量（ACTIVITY_RETRY_WINDOW_H）——过点
    （如 20:00 开机）不补检，与「当日未运行则不检」边界一致。
    """
    if _ACTIVITY_CHECKED_DATE == datetime.date.today().isoformat():
        return False
    threshold, end = _activity_bounds(cfg)
    now = datetime.datetime.now()
    return threshold <= now < end


def _activity_tick(cfg):
    """一次巡检机会点：有限重试计数 + 双重触顶停止 + 凭证注入。

    check_activity 内部置当日标记/归零计数；这里只在失败时 +1，并在
    次数或时间窗口触顶时记 abandoned、置标记（当日不再检）。
    """
    global _ACTIVITY_RETRY_COUNT, _ACTIVITY_CHECKED_DATE, _ACTIVITY_LAST_DATE
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前）：否则前一日触顶留下的 count=MAX
    # 会让次日 tick 直接撞上限、整天无法检测。
    if _ACTIVITY_LAST_DATE != today:
        _ACTIVITY_RETRY_COUNT = 0
        _ACTIVITY_LAST_DATE = today
    if _ACTIVITY_CHECKED_DATE == today:
        return
    threshold, end = _activity_bounds(cfg)
    now = datetime.datetime.now()
    if now >= end:
        if _ACTIVITY_RETRY_COUNT > 0:
            log("activity check abandoned (retry window 2h elapsed)")
            _ACTIVITY_CHECKED_DATE = today
        return
    if _ACTIVITY_RETRY_COUNT >= _ACTIVITY_RETRY_MAX:
        log("activity check abandoned (retry limit: %d/%dh)"
            % (_ACTIVITY_RETRY_MAX, ACTIVITY_RETRY_WINDOW_H))
        _ACTIVITY_CHECKED_DATE = today
        return
    if not _activity_due(cfg):
        return
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("activity check identity ERROR %s: %s" % (type(e).__name__, e))
        _ACTIVITY_RETRY_COUNT += 1
        return
    if not check_activity(cfg, identity):
        _ACTIVITY_RETRY_COUNT += 1


def _redeem_bounds(cfg):
    """当日兑换/早检窗口 (threshold, end)：绑定签到时点 + 5min。

    时点真源为 checkin_time（设置页可改），派生 CHECKIN_REDEEM_OFFSET_MIN
    分钟作阈值；非法/缺失回落 SCHEDULE 默认签到时点（(0,5)→00:10）。
    改签到时间后兑换与早检自动跟随，零新增配置键。旧 config 若残留
    redeem_check_time 一律忽略。
    """
    checkin = _parse_hhmm((cfg or {}).get("checkin_time")) or SCHEDULE[0]
    now = datetime.datetime.now()
    threshold = now.replace(hour=checkin[0], minute=checkin[1],
                            second=0, microsecond=0)
    threshold += datetime.timedelta(minutes=CHECKIN_REDEEM_OFFSET_MIN)
    return threshold, threshold + datetime.timedelta(
        hours=ACTIVITY_RETRY_WINDOW_H)


def _redeem_due(cfg):
    """机会点：当日未完成、窗口内、距上次尝试 ≥ REDEEM_POLL_MIN 分钟。"""
    if _REDEEM_CHECKED_DATE == datetime.date.today().isoformat():
        return False
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if not (threshold <= now < end):
        return False
    if _REDEEM_LAST_ATTEMPT is not None and (
            now - _REDEEM_LAST_ATTEMPT).total_seconds() < REDEEM_POLL_MIN * 60:
        return False
    return True


def _redeem_attempt(identity, cfg):
    """查询连登状态并兑换 available 档位，返回 success/pending/error。

    pending＝等待对话点亮（locked 或 POST 403），不消耗失败次数；
    error＝接口字段缺失 / 401 / 网络错 / 兑换非 409-403 失败。
    """
    token, uid, domain = identity
    base = (cfg.get("api_base") or "").rstrip("/")
    headers = cfg.get("auth_headers")  # 不带 X-Device-Token（红线 4）
    code, text = get(base + "/activity/growth/streak",
                     token, uid, domain, headers)
    if code == 200:
        rs = (_resp_data(text).get("redemption_status") or {})
        tiers = rs.get("tiers")
        statuses = {k: rs.get(k) for k in (
            "tier_7d_status", "tier_14d_status", "tier_28d_status")}
        if (not isinstance(tiers, list) or not tiers
                or not any(v in ("available", "claimed", "locked")
                           for v in statuses.values())):
            log("redeem status unavailable (fields missing)")
            return "error"
        log("redeem status: 7d=%s 14d=%s 28d=%s" % (
            statuses["tier_7d_status"], statuses["tier_14d_status"],
            statuses["tier_28d_status"]))
    elif code in (401, 403) or code == 0:
        log("redeem status skipped (token/network, code=%s)" % code)
        return "error"
    else:
        log("redeem status unavailable (HTTP %s)" % code)
        return "error"

    any_success = False
    any_pending = False
    for t in tiers:
        tier = t.get("tier") if isinstance(t, dict) else None
        if not tier:
            continue
        status = rs.get("tier_%s_status" % tier)
        if status == "claimed":
            continue
        if status == "available":
            body = json.dumps({
                "tier": tier,
                "client_token": "u-" + _new_client_token(),
            }).encode("utf-8")
            rcode, rtext = post(base + "/activity/growth/redeem",
                                token, uid, domain, headers, body=body)
            if rcode == 200:
                try:
                    d = json.loads(rtext) or {}
                    if d.get("code") == 0:
                        data = d.get("data") or {}
                        log("redeem %s SUCCESS: credit +%s energy +%s "
                            "cards +%s chances +%s" % (
                                tier, data.get("credit_granted"),
                                data.get("energy_granted"),
                                data.get("cards_granted"),
                                data.get("chances_granted")))
                        any_success = True
                        continue
                except Exception:
                    pass
                log("redeem %s POST 200 but code!=0" % tier)
                return "error"
            if rcode == 403:
                any_pending = True  # 天数不足＝等待点亮，与 locked 同类
                continue
            if rcode == 409:
                continue  # 已兑换，业务常态
            log("redeem %s POST failed (code=%s)" % (tier, rcode))
            return "error"
        if status == "locked":
            any_pending = True
    if any_success:
        balloon = globals().get("_tray_balloon")
        if balloon:
            try:
                balloon("连登奖励已领取", "连续登录奖励已自动兑换到账")
            except Exception as e:
                log("redeem balloon ERROR %s: %s" % (type(e).__name__, e))
        return "success"
    if any_pending:
        log("redeem pending (waiting for activity to light up)")
        return "pending"
    return "success"  # 全部 claimed（历史已领）


def _redeem_tick(cfg):
    """一次兑换机会点：跨日归零 + pending 不计数 + 真失败有限重试。"""
    global _REDEEM_RETRY_COUNT, _REDEEM_CHECKED_DATE, _REDEEM_LAST_DATE
    global _REDEEM_LAST_ATTEMPT
    today = datetime.date.today().isoformat()
    # 跨日先归零（必须在触顶判断之前，复用 _activity_tick 同类 bug 教训）
    if _REDEEM_LAST_DATE != today:
        _REDEEM_RETRY_COUNT = 0
        _REDEEM_LAST_DATE = today
        _REDEEM_LAST_ATTEMPT = None
    if _REDEEM_CHECKED_DATE == today:
        return
    threshold, end = _redeem_bounds(cfg)
    now = datetime.datetime.now()
    if now >= end:
        if _REDEEM_RETRY_COUNT > 0:
            log("redeem abandoned (retry window elapsed)")
            _REDEEM_CHECKED_DATE = today
        return
    if _REDEEM_RETRY_COUNT >= _REDEEM_RETRY_MAX:
        log("redeem abandoned (retry limit %d)" % _REDEEM_RETRY_MAX)
        _REDEEM_CHECKED_DATE = today
        return
    if not _redeem_due(cfg):
        return
    _REDEEM_LAST_ATTEMPT = datetime.datetime.now()
    try:
        identity = wbcredential.get_identity()
    except Exception as e:
        log("redeem identity ERROR %s: %s" % (type(e).__name__, e))
        _REDEEM_RETRY_COUNT += 1
        return
    kind = _redeem_attempt(identity, cfg)
    if kind == "error":
        # 令牌/网络错保留有限重试（这类请求有意义，非无意义轮询）
        _REDEEM_RETRY_COUNT += 1
    else:
        # success 全 claimed 或 pending（locked/403）均当日即止：
        # 连登天数按天累计、每天最多 +1，当天对话补不齐整天数——
        # pending 重试 12 次全是徒劳，按阁主裁定收敛为每天 1 次 GET。
        _REDEEM_CHECKED_DATE = today


def _retry_network(cfg):
    """网络类失败（run_once 归为 error）的当日有限重试。

    间隔 = 10min * 重试次数（10/20/.../60 分钟，累计约 3.5h），与阁主
    2026-11-25 裁定一致。等待将跨过下一定时点时提前让位——定时触发
    会带状态预检重新尝试，等价于重试。全部失败发置顶告警；阁主点掉
    弹窗后主循环恢复，next_run_at() 已过即自动补签。

    每次重试重新取凭证（间隔 10~60 分钟，期间客户端可能刷新登录态），
    与原 run_once 自取凭证语义一致；仅同一轮内的 run_once↔verify 复用
    _run 注入的凭证（#2 收敛范围）。
    """
    for attempt in range(1, RETRY_MAX + 1):
        wait = 10 * 60 * attempt
        nxt = next_run_at(cfg)  # 复审补：让位判断基于可配置签到时点
        if (datetime.datetime.now()
                + datetime.timedelta(seconds=wait)) >= nxt:
            log("retry aborted: next schedule %s within wait window"
                % nxt.strftime("%Y-%m-%d %H:%M:%S"))
            return None
        time.sleep(wait)
        try:
            identity = wbcredential.get_identity()
            result = run_once(cfg, identity)
        except Exception as e:
            log("retry %d ERROR %s: %s" % (attempt, type(e).__name__, e))
            continue
        log("retry %d -> %s" % (attempt, result))
        if result != "error":
            return result
    _alert("WorkBuddy 自动签到",
           "网络异常导致今日签到失败（已重试 %d 次），请检查网络后"
           "重启本程序补签，或打开客户端使用补签卡。" % RETRY_MAX, "network")
    return "error"


def _run(trigger):
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
        identity = wbcredential.get_identity()
        result = run_once(cfg, identity)
        log("%s trigger -> %s" % (trigger, result))
        if result == "token_invalid":
            # 服务端已明确拒签（登录令牌失效），重试与复核都无意义——
            # 直接弹窗告知刷新登录态；模态窗阻塞 payload 线程无碍。
            _alert("WorkBuddy 自动签到",
                   "登录令牌在服务端已失效（签到状态查询返回 401/403），"
                   "今日签到未发出。请启动并登录一次 WorkBuddy 客户端"
                   "刷新登录态后重启本程序。", "token invalid")
            return
        if result == "error":
            result = _retry_network(cfg)
        if result in ("ok", "already (server confirmed)"):
            if verify_checkin(cfg, identity):
                log("verify -> ok (in activity calendar)")
            else:
                log("verify -> MISSING from activity calendar")
                _alert("WorkBuddy 自动签到",
                       "今日签到可能未生效（活动日历缺卡），"
                       "请打开客户端确认或使用补签卡。", "verify missing")
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e))


def _read_config():
    """从磁盘重读 config（分段唤醒每轮调用，使 GUI 改时间即时生效）。"""
    with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def main():
    log("daemon started")
    _run("startup")
    while True:
        cfg = _read_config()
        target = next_run_at(cfg)
        log("next run at " + target.strftime("%Y-%m-%d %H:%M:%S"))
        while True:
            remaining = (target - datetime.datetime.now()).total_seconds()
            if remaining <= 0:
                break
            time.sleep(min(remaining, SLEEP_SLICE_S))
            # 每次唤醒重读 config：签到时间变更即重算 target（≤60s 生效）
            new_cfg = _read_config()
            if _schedule_from_cfg(new_cfg) != _schedule_from_cfg(cfg):
                cfg = new_cfg
                break
            cfg = new_cfg
            _activity_tick(cfg)  # 巡检机会点判定（窗口内才检测）
            _activity_early_tick(cfg)  # 签到后活跃度早检（窗口/复查在 tick 内判定）
            _redeem_tick(cfg)  # 连登兑换机会点（窗口/节流在 tick 内判定）
        _run("schedule")
        _activity_tick(_read_config())  # 签到后判一次（启动/对点位补检）
        _activity_early_tick(_read_config())  # 签到后判一次（未到阈值则静默）
        _redeem_tick(_read_config())  # 签到后判一次（未到阈值则静默）


if __name__ == "__main__":
    main()
