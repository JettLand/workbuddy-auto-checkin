import base64
import ctypes
import ctypes.wintypes as w
import hashlib
import json
import os
import re
import subprocess
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HOME = os.path.expanduser("~")
# 项目级覆盖优先于系统 LOCALAPPDATA（凭据主路径 AUTH_FILE 由此派生）。
LOCAL = (os.environ.get("WB_CHECKIN_LOCALAPPDATA")
         or os.environ.get("LOCALAPPDATA")
         or os.path.join(HOME, "AppData", "Local"))
AUTH_FILE = os.path.join(LOCAL, "CodeBuddyExtension", "Data", "Public", "auth",
                         "workbuddy-desktop.info")
CACHE_FILE = os.environ.get("WB_CHECKIN_KEYCACHE") or os.path.join(
    LOCAL, "WorkBuddyCheckin", "keycache.json")

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.OpenProcess.restype = w.HANDLE
_k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
_k.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                 ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
_k.VirtualQueryEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
_k.CloseHandle.argtypes = [w.HANDLE]
_k.LocalFree.argtypes = [ctypes.c_void_p]
_c = ctypes.WinDLL("crypt32", use_last_error=True)


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", w.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


_PROTECT_ARGS = [ctypes.POINTER(_BLOB), w.LPCWSTR, ctypes.c_void_p,
                 ctypes.c_void_p, ctypes.c_void_p, w.DWORD,
                 ctypes.POINTER(_BLOB)]
_c.CryptProtectData.restype = w.BOOL
_c.CryptProtectData.argtypes = _PROTECT_ARGS
_c.CryptUnprotectData.restype = w.BOOL
_c.CryptUnprotectData.argtypes = _PROTECT_ARGS


class _MBI(ctypes.Structure):
    _fields_ = [("Base", ctypes.c_void_p), ("Alloc", ctypes.c_void_p),
                ("AllocProt", w.DWORD), ("Pad", w.DWORD), ("Size", ctypes.c_size_t),
                ("State", w.DWORD), ("Protect", w.DWORD), ("Type", w.DWORD)]


_B64_32 = re.compile(rb"[A-Za-z0-9+/]{43}=")
_MAX_SCAN = 900 * 1024 * 1024
# 内存 JWT 降级通道（v3.7.0）：JWT 三段式结构特征，仅 3 字节前缀 eyJ 本身
# 无唯一性，须过 payload JSON + exp 校验才采信（防命令行字面量回显假命中）。
_JWT_RE = re.compile(rb"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_SIG_BYTES = {"RS256": 256, "RS384": 384, "RS512": 512,
              "ES256": 64, "ES384": 96, "ES512": 132}
_DRIFT_MARKERS = ("加密套件或密钥标识不匹配", "登录态字段不是 $wbEncrypted 加密信封")
_LAST_IDENTITY_SOURCE = "dpapi"  # 最近一次 get_identity 的凭证来源，供 payload 记日志
_PROC_EXACT = ("workbuddy-app.exe", "workbuddy.exe")  # 已实测映像名（v3.20.4）
_LAST_PROC_DIAG = "未执行进程发现"  # 最近一次 _pids 结果，随密钥错误冒泡供排障


def _pids():
    """返回 WorkBuddy 客户端 PID：先精确名，全未命中再模糊兜底。

    精确名取自实测映像名（WorkBuddy-app.exe 5.12+/WorkBuddy.exe 旧版）；
    模糊仅认「含 workbuddy 且以 .exe 结尾」，避免误扫无关进程。发现结果
    写入 _LAST_PROC_DIAG，随密钥错误冒泡供排障（本模块无 log 通道）。
    """
    global _LAST_PROC_DIAG
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    exact, fuzzy = [], []
    for line in out.splitlines():
        try:
            pid = int(line.split('","')[1].replace('"', ""))
        except (IndexError, ValueError):
            continue
        name = line.split('","')[0].replace('"', "").strip().lower()
        if name in _PROC_EXACT:
            exact.append(pid)
        elif name.endswith(".exe") and "workbuddy" in name:
            fuzzy.append(pid)
    found = exact or fuzzy
    _LAST_PROC_DIAG = ("进程发现：精确 %d / 模糊 %d / 采用 %s"
                       % (len(exact), len(fuzzy),
                          "精确" if exact else ("模糊" if fuzzy else "无")))
    return found


def _read(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not _k.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
        return b""
    return buf.raw[:got.value]


def _key_from_payload(payload):
    try:
        if len(base64.b64decode(payload, validate=True)) != 32:
            return None
    except Exception:
        return None
    return hashlib.sha256(payload).digest()


def _key_id(key):
    return hashlib.sha256(key).hexdigest()[:16]


def _protect(raw):
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    src = _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = _BLOB()
    if not _c.CryptProtectData(ctypes.byref(src), u"WBCheckinKey", None, None,
                               None, 0, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return bytes(bytearray(out.pbData[:out.cbData]))
    finally:
        _k.LocalFree(out.pbData)


def _unprotect(raw):
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    src = _BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = _BLOB()
    if not _c.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0,
                                 ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return bytes(bytearray(out.pbData[:out.cbData]))
    finally:
        _k.LocalFree(out.pbData)


def _load_key(key_id):
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if obj.get("keyId") != key_id:
            return None
        key = _unprotect(base64.b64decode(obj["protected"]))
        if len(key) != 32 or _key_id(key) != key_id:
            return None
        return key
    except Exception:
        return None


def _save_key(key_id, key):
    try:
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
        blob = base64.b64encode(_protect(key)).decode("ascii")
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"keyId": key_id, "protected": blob}, f)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


def _iter_process_regions():
    """遍历 WorkBuddy 进程的可读已提交内存块，逐块 yield 字节串。

    进程枚举 / OpenProcess / VirtualQueryEx 遍历 / 区域过滤 / _read 收敛于此，
    两条提取通道（at-rest 密钥、内存 JWT）只保留各自的匹配逻辑。过滤条件
    与句柄生命周期（finally 关闭，含提前 return）唯一真相源在此，避免两处
    漂移（曾因打桩 addr==0 误判付出排障成本）。
    """
    for pid in _pids():
        h = _k.OpenProcess(0x0410, False, pid)
        if not h:
            continue
        total = 0
        try:
            addr = 0
            mbi = _MBI()
            while addr < 0x7FFFFFFFFFFF and total < _MAX_SCAN:
                if _k.VirtualQueryEx(h, ctypes.c_void_p(addr),
                                     ctypes.cast(ctypes.byref(mbi), ctypes.c_void_p),
                                     ctypes.sizeof(mbi)) == 0:
                    break
                size = mbi.Size or 0x1000
                base = mbi.Base or 0
                prot = mbi.Protect or 0
                if (mbi.State == 0x1000 and prot and not (prot & 0x101)
                        and 0 < size <= 32 * 1024 * 1024):
                    data = _read(h, base, min(size, 32 * 1024 * 1024))
                    total += len(data)
                    yield data
                nxt = base + size
                if nxt <= addr:
                    break
                addr = nxt
        finally:
            _k.CloseHandle(h)


def _scan_processes(key_id):
    for data in _iter_process_regions():
        for m in _B64_32.finditer(data):
            key = _key_from_payload(m.group())
            if key and _key_id(key) == key_id:
                return key
    return None


def _find_key(key_id):
    key = _load_key(key_id)
    if key is not None:
        return key
    key = _scan_processes(key_id)
    if key is not None:
        _save_key(key_id, key)
    return key


def _aad(key_id):
    def lp(value):
        raw = value.encode() if isinstance(value, str) else value
        return len(raw).to_bytes(4, "big") + raw
    return (b"WB-AAD\0" + b"\x01" + lp("WBEV1") + lp("sym-v1")
            + (1).to_bytes(4, "big") + lp(key_id) + b"\x02\x00\x00")


def _envelope(field):
    if not isinstance(field, dict) or field.get("$wbEncrypted") != 1:
        raise RuntimeError("登录态字段不是 $wbEncrypted 加密信封")
    raw = field["envelope"]
    try:
        return json.loads(raw)
    except Exception:
        return json.loads(base64.b64decode(raw).decode("utf-8"))


def _decrypt(field, key):
    env = _envelope(field)
    if env.get("suite") != 1 or env.get("keyId") != _key_id(key):
        raise RuntimeError("加密套件或密钥标识不匹配")
    body = base64.b64decode(env["ciphertext"]) + base64.b64decode(env["authTag"])
    plain = AESGCM(key).decrypt(base64.b64decode(env["nonce"]), body,
                                _aad(env["keyId"]))
    return plain.decode("utf-8")


def _b64url_decode(seg):
    """base64url 解码（自动补 padding），失败返回 None。"""
    try:
        raw = seg.encode("ascii") if isinstance(seg, str) else seg
        return base64.urlsafe_b64decode(raw + b"=" * (-len(raw) % 4))
    except Exception:
        return None


def _parse_jwt_candidate(token):
    """解析 JWT 候选 → (exp, 规范 token)；结构或 exp 不合法返回 None。

    应对取证中的 1516 邻接变体：正则贪婪可能把令牌尾部邻接的 base64url
    字符吃进签名段，按 alg 对应的签名字节数截断回正确长度——多一个字符
    服务端即 401，故必须精确还原。
    """
    parts = token.split(b".")
    if len(parts) != 3 or not parts[0].startswith(b"eyJ"):
        return None
    header = _b64url_decode(parts[0])
    payload = _b64url_decode(parts[1])
    if header is None or payload is None:
        return None
    try:
        alg = (json.loads(header) or {}).get("alg")
        claims = json.loads(payload) or {}
    except Exception:
        return None
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        return None
    sig = parts[2]
    want = _SIG_BYTES.get(alg)
    if want:
        # 规范 base64url 无 padding 长度；邻接多一字符会被正则吃进签名段，
        # 必须精确截断（343 与 342 字符都能解出 256 字节，靠解码长度判不出）。
        expect_len = 4 * ((want + 2) // 3) - ((3 - want % 3) % 3)
        if len(sig) < expect_len:
            return None
        sig = sig[:expect_len]
    return exp, b".".join((parts[0], parts[1], sig)).decode("ascii")


def _extract_memory_jwt():
    """从客户端进程内存提取当前有效明文 JWT；无候选返回 None。

    仅在主路遭遇协议漂移错误时调用——完全绕开加密信封协议。候选须过
    JWT 结构解析 + 未过期 exp 校验；并存多版本时取 exp 最大者（取证：
    内存同时有 4 个不同 exp 的令牌，取首个命中会拿到旧令牌）。令牌不落盘、
    不写日志（只由 payload 记来源与长度）。内存块遍历见 _iter_process_regions。
    """
    best = None
    for data in _iter_process_regions():
        for m in _JWT_RE.finditer(data):
            parsed = _parse_jwt_candidate(m.group())
            if parsed and (best is None or parsed[0] > best[0]):
                best = parsed
    return best[1] if best else None


def _is_protocol_drift(exc):
    """仅识别两个精确协议漂移文案；其它失败原样抛出，不掩盖真问题。"""
    text = str(exc)
    return any(marker in text for marker in _DRIFT_MARKERS)


def route_a():
    with open(AUTH_FILE, "r", encoding="utf-8-sig") as f:
        obj = json.load(f)
    auth = obj.get("auth") or {}
    expires_at = auth.get("expiresAt") or 0
    if expires_at and expires_at / 1000 <= time.time():
        raise RuntimeError("主登录态已过期，拒绝发放过期令牌")
    key_id = _envelope(auth["accessToken"])["keyId"]
    key = _find_key(key_id)
    if key is None:
        raise RuntimeError("未能取得 at-rest 密钥（%s；请确认客户端进程可被发现并保持运行）"
                           % _LAST_PROC_DIAG)
    token = _decrypt(auth["accessToken"], key)
    uid = (obj.get("account") or {}).get("uid") or ""
    domain = auth.get("domain") or "www.workbuddy.cn"
    return token, uid, domain


def token_expiry(cfg):
    """返回登录令牌到期毫秒时间戳（auth.expiresAt）；读取失败返回 0。

    只读登录态明文字段，不解密令牌、不发网络请求——供到期预警判断
    剩余天数。真正的服务端有效性由 payload 的状态查询 401/403 判定。
    """
    try:
        with open(AUTH_FILE, "r", encoding="utf-8-sig") as f:
            obj = json.load(f)
        return (obj.get("auth") or {}).get("expiresAt") or 0
    except Exception:
        return 0


def get_identity():
    """凭证双通道：主路 DPAPI 自解；协议漂移时降级提取内存明文 JWT。

    主路：DPAPI 缓存 → 进程内存扫描取 atRestSecretKey → AES-GCM 自解。
    降级：仅当主路抛协议漂移类错误（套件/keyId 不符、信封格式变更）时，
          从客户端进程内存直接取明文 JWT——完全绕开加密信封协议，客户端
          升级加密方案不再导致签到失败。其它错误（过期/无密钥/文件读失败）
          原样抛出，不降级、不掩盖真问题。
    原 CDP 兜底（route_b）已于 v3.2.0 退役——其触发前提（客户端以
    --remote-debugging-port 启动）在正常部署中从不成立。
    """
    global _LAST_IDENTITY_SOURCE
    try:
        token, uid, domain = route_a()
        _LAST_IDENTITY_SOURCE = "dpapi"
        return token, uid, domain
    except Exception as exc:
        if not _is_protocol_drift(exc):
            _LAST_IDENTITY_SOURCE = "dpapi"
            raise RuntimeError("取登录态失败（%s: %s）"
                               % (type(exc).__name__, exc)) from exc
        token = _extract_memory_jwt()
        if not token:
            _LAST_IDENTITY_SOURCE = "dpapi"
            raise RuntimeError(
                "取登录态失败（%s: %s）| 内存 JWT 降级亦失败（无有效未过期候选）"
                % (type(exc).__name__, exc)) from exc
        _LAST_IDENTITY_SOURCE = "memory-jwt"
        try:
            with open(AUTH_FILE, "r", encoding="utf-8-sig") as f:
                obj = json.load(f)
            uid = (obj.get("account") or {}).get("uid") or ""
            domain = (obj.get("auth") or {}).get("domain") or "www.workbuddy.cn"
        except Exception:
            uid, domain = "", "www.workbuddy.cn"
        return token, uid, domain


def read_refresh_token():
    """解 auth.refreshToken 信封 → (refresh_jwt, key_id)。

    复用主路密钥链（_find_key），令牌明文仅内存返回、不落盘不写日志。
    失败原样抛异常，由 renewal.guard 捕获转 failed 状态。
    """
    with open(AUTH_FILE, "r", encoding="utf-8-sig") as f:
        obj = json.load(f)
    field = (obj.get("auth") or {}).get("refreshToken")
    if not isinstance(field, dict):
        raise RuntimeError("无 refreshToken 信封")
    key_id = _envelope(field)["keyId"]
    key = _find_key(key_id)
    if key is None:
        raise RuntimeError("未能取得 at-rest 密钥（%s）" % _LAST_PROC_DIAG)
    return _decrypt(field, key), key_id


def write_renewed_session(new_access, new_refresh, expires_at,
                          refresh_expires_at, key_id=None, session_state=None):
    """令牌换发后原子写回状态文件：仅改两个令牌信封 + 时间戳字段。

    AAD 与客户端编解码器逐字节一致（_aad），信封结构与实测同构：
    base64(json{suite,keyId,nonce,authTag,ciphertext})、无 scheme 键、
    AES-256-GCM、nonce 12B、tag 16B。保留 account/accounts/allAccounts/
    sessionState/tokenType/domain/expiresIn/refreshExpiresIn 等其余字段。
    令牌明文不落盘（只写密文）；写后调用方须只读复核。

    参数：
      new_access/new_refresh：换发返回的明文 JWT 字符串。
      expires_at/refresh_expires_at：毫秒时间戳（由 expiresIn 秒数推算）。
      key_id：可选；缺省取现 accessToken 信封 keyId（续期不改变密钥）。
      session_state：可选；换发响应含新 sessionState 时写入，与客户端
        storeSession 全量替换会话保持一致；None 表示保留原值。
    """
    with open(AUTH_FILE, "r", encoding="utf-8-sig") as f:
        obj = json.load(f)
    auth = obj.get("auth") or {}
    if not key_id:
        key_id = _envelope(auth["accessToken"])["keyId"]
    key = _find_key(key_id)
    if key is None:
        raise RuntimeError("未能取得 at-rest 密钥（%s）" % _LAST_PROC_DIAG)

    def enc(plain):
        nonce = os.urandom(12)
        aad = _aad(key_id)
        sealed = AESGCM(key).encrypt(nonce, plain.encode("utf-8"), aad)
        # AESGCM 返回 ciphertext||tag(16B)
        ciphertext, tag = sealed[:-16], sealed[-16:]
        env = {
            "suite": 1,
            "keyId": key_id,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "authTag": base64.b64encode(tag).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        return {"$wbEncrypted": 1,
                "envelope": base64.b64encode(
                    json.dumps(env, separators=(",", ":")).encode("utf-8")
                ).decode("ascii")}

    auth["accessToken"] = enc(new_access)
    auth["refreshToken"] = enc(new_refresh)
    auth["expiresAt"] = int(expires_at)
    auth["refreshExpiresAt"] = int(refresh_expires_at)
    auth["lastRefreshTime"] = int(time.time() * 1000)
    if session_state:
        auth["sessionState"] = session_state
    obj["auth"] = auth

    tmp = AUTH_FILE + ".wb.tmp"
    with open(tmp, "w", encoding="utf-8-sig") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, AUTH_FILE)
    return True
