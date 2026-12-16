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


__all__ = ['AESGCM', 'AUTH_FILE', 'CACHE_FILE', 'HOME', 'LOCAL', '_B64_32', '_BLOB', '_DRIFT_MARKERS', '_JWT_RE', '_LAST_IDENTITY_SOURCE', '_LAST_PROC_DIAG', '_MAX_SCAN', '_MBI', '_PROC_EXACT', '_PROTECT_ARGS', '_SIG_BYTES', '_c', '_k', 'base64', 'ctypes', 'hashlib', 'json', 'os', 're', 'subprocess', 'time', 'w']
