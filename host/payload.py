import datetime
import json
import os
import runpy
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
import logutil
from defaults import DEFAULT_CONFIG

CONFIG_FILE = os.environ.get("WB_CHECKIN_CONFIG") or os.path.join(
    BASE, "config.json")
RUNTIME_FILE = os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
    os.path.dirname(CONFIG_FILE), "state", "runtime.json")
SCHEDULE = [(0, 5)]  # checkin_time 解析失败时的兜底默认签到时点
RETRY_MAX = 6  # 网络类失败当日重试上限；间隔 10min*次数（累计约 3.5h）
SLEEP_SLICE_S = 60  # 主循环分段唤醒周期：时间配置改动 ≤60s 生效
_EXPIRY_WARNED = False  # 登录令牌到期弹窗的进程内去重标记
_EXPIRY_LOG_WARNED = False  # 登录令牌到期日志警告的进程内去重标记


# 日志来源前缀（有序，正文前缀匹配）：集中维护，调用点零改动。
# 用前缀而非子串：alert 正文含 "(activity zero)" 也不误归 activity。
_TAG_RULES = (
    ("checkin", "checkin"), ("verify", "checkin"),
    ("redeem", "redeem"), ("makeup", "makeup"),
    ("activation", "activation"), ("activity", "activity"),
    ("settle", "settle"),
    ("turing", "cred"), ("device token", "cred"), ("identity", "cred"),
    ("login token", "cred"), ("token", "cred"),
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
    genieVersion，addon 同树推导）并原子写回 runtime.json；发现全败但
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
            log("turing 参数发现于 %s -> runtime 已更新" % root)
        else:
            log("turing 配置写入失败（发现于 %s）" % root)
        cfg.update(params)
        return (new_addon, cid, name, ver)
    if addon and os.path.isdir(addon):
        # 动态发现优先；以下仅为全败最后兜底（version 随 config 现值更新）
        return (addon, int(cfg["turing_channel_id"]),
                str(cfg["turing_product_name"]),
                str(cfg.get("turing_product_version") or "5.12.3"))
    log("turing 发现完全失败")
    _alert("WorkBuddy 自动签到",
           "图灵盾参数自动发现失败，今日签到可能不计入活动日历，"
           "请检查 WorkBuddy 客户端是否已安装。", "turing")
    return None


def _electron_exe(cfg):
    """定位客户端主程序 exe（Electron 壳，自带 Node；不硬编码单一名字）。

    不依赖客户端进程运行：以 ELECTRON_RUN_AS_NODE=1 启动即纯 Node。
    候选来源多路（本机实证 addon 与 exe 不同根）：
      1. WB_CHECKIN_NODE 环境变量（用户逃生舱，直接采用）；
      2. addon 路径逐级上溯（versions/<ver> → 安装根）；
      3. _candidate_roots(cfg)（注册表卸载表 + ProgramFiles/LOCALAPPDATA + versions/*）。
    exe 名只做宽松前缀筛选（workbuddy/codebuddy/electron），再用真实探针
    （-e 打印 process.versions.node）实测通过才采信——即使客户端改名也能命中，
    且不会误把卸载器/更新器当内核。返回 (exe_path, needs_env) 或 None。
    """
    override = (os.environ.get("WB_CHECKIN_NODE") or "").strip()
    if override and os.path.isfile(override):
        return (override, True)
    roots = []
    addon = (os.environ.get("WB_CHECKIN_TURING_ADDON")
             or cfg.get("turing_addon_dir") or "").strip()
    if addon:
        d = os.path.normpath(addon)
        for _ in range(8):
            d = os.path.dirname(d)
            if not d or d == os.path.dirname(d):
                break
            roots.append(d)
    roots.extend(_candidate_roots(cfg))
    seen = set()
    for root in roots:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            low = name.lower()
            if not low.endswith(".exe"):
                continue
            if not any(k in low for k in ("workbuddy", "codebuddy", "electron")):
                continue
            if any(k in low for k in ("unins", "updat", "crashpad", "installer")):
                continue
            exe = os.path.join(root, name)
            if exe in seen:
                continue
            seen.add(exe)
            env = dict(os.environ)
            env["ELECTRON_RUN_AS_NODE"] = "1"
            try:
                r = subprocess.run(
                    [exe, "-e", "process.stdout.write(String(process.versions.node||''))"],
                    capture_output=True, text=True, timeout=10, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                out = r.stdout.strip()
                if r.returncode == 0 and out[:1].isdigit() and "." in out:
                    return (exe, True)
            except Exception:
                continue
    return None


def _node_runtimes(cfg):
    """返回设备令牌可用的 (node 可执行, 是否需 ELECTRON_RUN_AS_NODE) 有序列表。

    PATH node 优先（本机快路径，零探针开销）；客户端 Electron 内核兜底
    （异机无 PATH node 时必中，且不依赖客户端进程运行）。
    """
    out = []
    node = shutil.which("node")
    if node:
        out.append((node, False))
    exe = _electron_exe(cfg)
    if exe:
        out.append(exe)
    return out


def device_token(cfg):
    """本地加载客户端图灵 SDK 产出设备令牌；不可用返回 None（退化为无令牌直发）。

    客户端 11-20 升级后签到活动日历按设备令牌事后校验，无令牌的签到
    会"当场受理但不入日历"。参数走缓存式自适应（见 _turing_params）：
    首次运行动态发现并写入 runtime.json，后续直读，配置失效自动重拉
    更新，全部失败发警告弹窗——源码不含绝对路径，升级免维护。

    node 运行时多候选（见 _node_runtimes）：PATH node 优先；无 node 时
    以客户端 Electron 内核 + ELECTRON_RUN_AS_NODE 产令牌——不依赖客户端
    进程运行（隔离副本冷启动实证），故客户端未启动也能产出。

    参数对齐客户端实态（2026-11-23 取证，2026-12-13 5.12.3 复核）：asar
    中后台刷新通道 includesOutdatedMessage:false；客户端进程内存实测令牌
    恒为单段（无设备信息附加段）。故 includesDeviceInfo:false +
    includesOutdatedMessage:false，对齐的是客户端真实产出形态而非 asar
    调用标志——标志虽写 true，客户端实际产出仍是单段；改为 true 反会产出
    带设备信息段的 3 段令牌，与真实不符。长度随时效编码漂移（5.12.3 实测
    客户端单段 743~751、本程序单段 727~827），非固定区间。
    """
    p = _turing_params(cfg)
    if p is None:
        log("device token unavailable: 图灵盾参数发现失败")
        return None
    runtimes = _node_runtimes(cfg)
    if not runtimes:
        log("device token unavailable: 无可用 node 运行时（PATH 无 node，客户端内核未找到）")
        return None
    addon, cid, name, ver = p
    script = (
        "const b=require(%r);"
        "b.configure(%d,%r,%r);"
        "b.fetchDeviceToken({usingCachedMessage:true,"
        "includesOutdatedMessage:false,includesDeviceInfo:false,timeoutMs:15000})"
        ".then(t=>console.log(t),"
        "e=>{console.error(e&&(e.codeName||e.message));process.exit(1)})"
    ) % (addon.replace("\\", "/"), cid, name, ver)
    last_err = ""
    for runtime, use_env in runtimes:
        env = dict(os.environ)
        if use_env:
            env["ELECTRON_RUN_AS_NODE"] = "1"
        try:
            r = subprocess.run([runtime, "-e", script], capture_output=True,
                               text=True, timeout=30, env=env,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            token = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
            if r.returncode == 0 and token.startswith("v3:"):
                return token
            last_err = "rc=%s err=%s" % (r.returncode, (r.stderr or "").strip()[:100])
        except Exception as exc:
            last_err = "%s: %s" % (type(exc).__name__, str(exc)[:80])
    log("device token unavailable: 产令牌失败（%s）" % last_err)
    return None

def checkin_headers(cfg, token):
    h = dict(cfg["auth_headers"])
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
    log("【签到成功】积分 +%s，连续签到 %s 天" % (credit, streak), tag="checkin")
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
        log("token expiry warning: expires %s，剩余 %.2f 天（<=7d）"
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
        log("login token expiry: %s（剩余 %.2f 天）"
            % (deadline, remain))
    else:
        log("login token expiry: unavailable")
    _warn_token_expiry(deadline, remain)
    log("identity 来源：%s" % wbcredential._LAST_IDENTITY_SOURCE)
    base = cfg["api_base"].rstrip("/")
    headers = checkin_headers(cfg, device_token(cfg))
    if headers.get("X-Device-Token"):
        log("device token ready len=%d" % len(headers["X-Device-Token"]))
    else:
        log("device token unavailable；不携带令牌发送")
    # 服务端有效期检测：状态端点（复用同一 Bearer）若齐全地以 401/403
    # 拒绝、且无任何 200，判登录令牌在服务端已失效——提前短路，不发无效
    # 签到 POST。网络错误 code=0 不参与判定；任一 200 即视为令牌有效。
    auth_rejected = False
    auth_accepted = False
    for path in cfg["checkin_status_paths"]:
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
        log("token validity -> invalid（服务端状态端点 401/403）")
        return "token_invalid"
    for path in cfg["checkin_paths"]:
        code, text = post(base + path, token, uid, domain, headers)
        log("checkin %s -> %s %s" % (path, code, text))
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
    base = cfg["api_base"].rstrip("/")
    for attempt in (1, 2):
        for path in cfg["checkin_status_paths"]:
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
            log("retry aborted: next schedule %s 落在等待窗口内"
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
        cfg = _read_cfg()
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
        for tick in TICK_MODULES:  # 机会点统一编排（首启/到点同构）
            tick(cfg)
    except Exception as e:
        log("%s trigger ERROR %s: %s" % (trigger, type(e).__name__, e))


def _read_config():
    """重读合并配置（分段唤醒每轮调用，使 GUI 改时间即时生效）。"""
    return _read_cfg()


def _load_growth():
    """一次性加载外置 growth 模块，注入底座并取回机会点函数列表。"""
    injected = {
        "log": log, "_alert": _alert, "get": get, "post": post,
        "post_stream": post_stream,
        "_resp_data": _resp_data, "_save_config": _save_config,
        "_parse_hhmm": _parse_hhmm, "SCHEDULE": SCHEDULE,
        "_tray_notify": globals().get("_tray_notify"),
        "_tray_balloon": globals().get("_tray_balloon"),
    }
    ns = runpy.run_path(os.path.join(BASE, "growth.py"), init_globals=injected)
    return [ns[name] for name in ("_activation_tick", "_settle_tick")]


TICK_MODULES = _load_growth()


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
        _run("schedule")


if __name__ == "__main__":
    main()
