# -*- coding: utf-8 -*-
"""进程内存扫描与 JWT 解析：密钥发现、内存明文令牌提取、协议漂移判定。"""

import base64
import ctypes
import json
import re
import subprocess
import time

from . import base as _state
from .base import _B64_32, _DRIFT_MARKERS, _JWT_RE, _MAX_SCAN, _MBI, _PROC_EXACT, _SIG_BYTES, _k

from . import crypto

def _pids():
    """返回 WorkBuddy 客户端 PID：先精确名，全未命中再模糊兜底。

    精确名取自实测映像名（WorkBuddy-app.exe 5.12+/WorkBuddy.exe 旧版）；
    模糊仅认「含 workbuddy 且以 .exe 结尾」，避免误扫无关进程。发现结果
    写入 _LAST_PROC_DIAG，随密钥错误冒泡供排障（本模块无 log 通道）。
    """
    out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    exact, fuzzy = ([], [])
    for line in out.splitlines():
        try:
            pid = int(line.split('","')[1].replace('"', ''))
        except (IndexError, ValueError):
            continue
        name = line.split('","')[0].replace('"', '').strip().lower()
        if name in _PROC_EXACT:
            exact.append(pid)
        elif name.endswith('.exe') and 'workbuddy' in name:
            fuzzy.append(pid)
    found = exact or fuzzy
    _state._LAST_PROC_DIAG = '进程发现：精确 %d / 模糊 %d / 采用 %s' % (len(exact), len(fuzzy), '精确' if exact else '模糊' if fuzzy else '无')
    return found

def _read(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t()
    if not _k.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
        return b''
    return buf.raw[:got.value]

def _iter_process_regions():
    """遍历 WorkBuddy 进程的可读已提交内存块，逐块 yield 字节串。

    进程枚举 / OpenProcess / VirtualQueryEx 遍历 / 区域过滤 / _read 收敛于此，
    两条提取通道（at-rest 密钥、内存 JWT）只保留各自的匹配逻辑。过滤条件
    与句柄生命周期（finally 关闭，含提前 return）唯一真相源在此，避免两处
    漂移（曾因打桩 addr==0 误判付出排障成本）。
    """
    for pid in _pids():
        h = _k.OpenProcess(1040, False, pid)
        if not h:
            continue
        total = 0
        try:
            addr = 0
            mbi = _MBI()
            while addr < 140737488355327 and total < _MAX_SCAN:
                if _k.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.cast(ctypes.byref(mbi), ctypes.c_void_p), ctypes.sizeof(mbi)) == 0:
                    break
                size = mbi.Size or 4096
                base = mbi.Base or 0
                prot = mbi.Protect or 0
                if mbi.State == 4096 and prot and (not prot & 257) and (0 < size <= 32 * 1024 * 1024):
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
            key = crypto._key_from_payload(m.group())
            if key and crypto._key_id(key) == key_id:
                return key
    return None

def _find_key(key_id):
    key = crypto._load_key(key_id)
    if key is not None:
        return key
    key = _scan_processes(key_id)
    if key is not None:
        crypto._save_key(key_id, key)
    return key

def _b64url_decode(seg):
    """base64url 解码（自动补 padding），失败返回 None。"""
    try:
        raw = seg.encode('ascii') if isinstance(seg, str) else seg
        return base64.urlsafe_b64decode(raw + b'=' * (-len(raw) % 4))
    except Exception:
        return None

def _parse_jwt_candidate(token):
    """解析 JWT 候选 → (exp, 规范 token)；结构或 exp 不合法返回 None。

    应对取证中的 1516 邻接变体：正则贪婪可能把令牌尾部邻接的 base64url
    字符吃进签名段，按 alg 对应的签名字节数截断回正确长度——多一个字符
    服务端即 401，故必须精确还原。
    """
    parts = token.split(b'.')
    if len(parts) != 3 or not parts[0].startswith(b'eyJ'):
        return None
    header = _b64url_decode(parts[0])
    payload = _b64url_decode(parts[1])
    if header is None or payload is None:
        return None
    try:
        alg = (json.loads(header) or {}).get('alg')
        claims = json.loads(payload) or {}
    except Exception:
        return None
    exp = claims.get('exp')
    if not isinstance(exp, (int, float)) or exp <= time.time():
        return None
    sig = parts[2]
    want = _SIG_BYTES.get(alg)
    if want:
        expect_len = 4 * ((want + 2) // 3) - (3 - want % 3) % 3
        if len(sig) < expect_len:
            return None
        sig = sig[:expect_len]
    return (exp, b'.'.join((parts[0], parts[1], sig)).decode('ascii'))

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
    return any((marker in text for marker in _DRIFT_MARKERS))

__all__ = ['_pids', '_read', '_iter_process_regions', '_scan_processes', '_find_key', '_b64url_decode', '_parse_jwt_candidate', '_extract_memory_jwt', '_is_protocol_drift']
