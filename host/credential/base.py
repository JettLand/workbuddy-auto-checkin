# -*- coding: utf-8 -*-
"""凭据底层原语：常量、ctypes 结构与实例、可变全局状态（唯一真源）。"""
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
# 旧版凭据主目录基准（密钥缓存仍由此派生）；显式覆盖优先于系统 LOCALAPPDATA。
LOCAL = (os.environ.get("WB_CHECKIN_LOCALAPPDATA")
         or os.environ.get("LOCALAPPDATA")
         or os.path.join(HOME, "AppData", "Local"))

# 登录态文件名：客户端新旧两处路径共用同一 basename（app.asar 解包实证
# migrateLegacyWorkbuddyAuthStorage 以 os.path.basename(target) 派生 legacy 文件名）。
AUTH_BASENAME = "workbuddy-desktop.info"


def _resolve_auth_file(env=None, exists=None):
    """登录态文件定位：复刻客户端 auth-storage-paths.resolveAuthFileForSyncRead 仲裁。

    客户端 5.13.1 实测（app.asar 解包取证）：
      - 新路径 target = <WORKBUDDY_CONFIG_DIR 或 ~/.workbuddy>/auth/<basename>；
      - 旧路径 legacy = <LOCALAPPDATA>/CodeBuddyExtension/Data/Public/auth/<basename>；
      - 客户端完成迁移后写 <target>.migrated 标记，活跃登录态落在新路径；
      - 仲裁：target 有文件态(.info/.logged-out)或 .migrated 标记 → 用 target，否则回退 legacy。
    本函数只读仲裁，不执行迁移：签到程序是消费者，不写客户端登录态文件。

    优先级（显式覆盖 > 自动仲裁）：
      1. WB_CHECKIN_AUTH_FILE：直接指定完整文件路径（最高优先逃生口）。
      2. WB_CHECKIN_LOCALAPPDATA：强制旧路径基准（保持历史覆盖语义）。
      3. WORKBUDDY_CONFIG_DIR：强制新路径基准（与客户端 runtime-context 对齐）。
      4. 默认：按上述仲裁规则在新旧路径间选择。

    参数 env/exists 仅供只读测试注入，生产调用取 os.environ / os.path.exists。
    """
    env = os.environ if env is None else env
    exists = os.path.exists if exists is None else exists

    direct = (env.get("WB_CHECKIN_AUTH_FILE") or "").strip()
    if direct:
        return os.path.expanduser(direct)

    legacy_local = (env.get("WB_CHECKIN_LOCALAPPDATA")
                    or env.get("LOCALAPPDATA")
                    or os.path.join(HOME, "AppData", "Local"))
    legacy = os.path.join(legacy_local, "CodeBuddyExtension", "Data", "Public",
                          "auth", AUTH_BASENAME)
    if env.get("WB_CHECKIN_LOCALAPPDATA"):
        return legacy

    config_dir = (env.get("WORKBUDDY_CONFIG_DIR") or "").strip()
    if config_dir:
        return os.path.join(os.path.expanduser(config_dir), "auth", AUTH_BASENAME)

    target = os.path.join(HOME, ".workbuddy", "auth", AUTH_BASENAME)
    same = (os.path.normcase(os.path.abspath(target))
            == os.path.normcase(os.path.abspath(legacy)))
    has_state = (exists(target)
                 or exists(target + ".logged-out")
                 or exists(target + ".migrated"))
    return target if (has_state or same) else legacy


AUTH_FILE = _resolve_auth_file()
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


__all__ = ['AESGCM', 'AUTH_BASENAME', 'AUTH_FILE', 'CACHE_FILE', 'HOME', 'LOCAL', '_B64_32', '_BLOB', '_DRIFT_MARKERS', '_JWT_RE', '_LAST_IDENTITY_SOURCE', '_LAST_PROC_DIAG', '_MAX_SCAN', '_MBI', '_PROC_EXACT', '_PROTECT_ARGS', '_SIG_BYTES', '_c', '_k', '_resolve_auth_file', 'base64', 'ctypes', 'hashlib', 'json', 'os', 're', 'subprocess', 'time', 'w']
