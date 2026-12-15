# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：配置读写/设置页/自启动/提示气泡。"""

import ctypes
import json
import os
import sys
import time

from defaults import DEFAULT_CONFIG
from .state import _state
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance)

def _host_verbose():
    """config.host_verbose 决定是否输出 GUI 流水日志；读失败回落关闭。"""
    global _HOST_VERBOSE
    if _HOST_VERBOSE is None:
        try:
            _HOST_VERBOSE = bool(_read_cfg()["host_verbose"])
        except (OSError, ValueError):
            _HOST_VERBOSE = False
    return _HOST_VERBOSE

def _host_dbg(msg):
    """GUI 流水日志（默认关）：仅 config.host_verbose=true 时落盘。"""
    if _host_verbose():
        _host_log(msg)

def _config_path():
    """静态种子 config.json：与 payload 同目录（程序同目录）。"""
    return os.environ.get("WB_CHECKIN_CONFIG") or os.path.join(
        _base(), "config.json")

def _runtime_path():
    """运行时覆盖层 state/runtime.json：路径由 config 所在目录派生。"""
    return os.environ.get("WB_CHECKIN_RUNTIME") or os.path.join(
        os.path.dirname(_config_path()), "state", "runtime.json")

def _read_cfg():
    """默认源 → 静态种子 → 运行时覆盖层（后者优先）；坏文件降级不抛异常。

    以 DEFAULT_CONFIG 起步，config.json 误删/损坏时仍返回完整默认配置。
    """
    merged = dict(DEFAULT_CONFIG)
    for path in (_config_path(), _runtime_path()):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                merged.update(data)
        except (OSError, ValueError):
            continue
    return merged

def _autostart_cmd():
    """自启动命令动态推导：冻结态为 exe 本体（boot 逻辑已冻结在内）；
    源码态为 python 调 boot.py（含缺失文件诊断）。含空格路径加引号。
    「开机后台运行」开启时追加 --background 参数：该参数仅由注册表
    Run 项携带（手动启动不带），tray_host 据此在启动期决定是否隐藏窗口。
    """
    bg = bool(_read_cfg().get("autostart_background"))
    tail = " --background" if bg else ""
    if getattr(sys, "frozen", False):
        return '"%s"%s' % (sys.executable, tail)
    return '"%s" "%s"%s' % (sys.executable,
                            os.path.join(_base(), "boot.py"), tail)

def _autostart_enabled():
    h = ctypes.c_void_p()
    if A.RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, 0, KEY_QUERY_VALUE,
                       ctypes.byref(h)) != 0:
        return False
    try:
        return A.RegQueryValueExW(h, RUN_VALUE, None, None, None, None) == 0
    finally:
        A.RegCloseKey(h)

def _autostart_set(on):
    h = ctypes.c_void_p()
    rc = A.RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, 0, KEY_SET_VALUE,
                         ctypes.byref(h))
    if rc != 0:
        raise OSError("RegOpenKeyExW rc=%d" % rc)
    try:
        if on:
            data = _autostart_cmd().encode("utf-16-le") + b"\x00\x00"
            rc = A.RegSetValueExW(h, RUN_VALUE, 0, REG_SZ, data, len(data))
        else:
            rc = A.RegDeleteValueW(h, RUN_VALUE)
            if rc == ERROR_FILE_NOT_FOUND:
                return
        if rc != 0:
            raise OSError("rc=%d" % rc)
    finally:
        A.RegCloseKey(h)

def _autostart_lock_sync():
    """按「开机自启动」勾选态锁定/解锁「开机后台运行」勾选框（依赖联动）。

    自启动关闭时后台运行无意义，禁用勾选框使其不可设置；值本身在保存时
    强制写 false，避免残留 true 在未来开启自启动时意外生效。
    """
    ca, cb = _state.get("chk_autostart"), _state.get("chk_autostart_bg")
    if not ca or not cb:
        return
    on = U.SendMessageW(ca, BM_GETCHECK, 0, 0) == BST_CHECKED
    U.EnableWindow(cb, 1 if on else 0)

def _settings_load():
    """读 config 回填签到时间输入框与三个开关，并同步开机后台运行的依赖锁定。

    仅在切到设置页时调用——不覆盖用户输入（输入/失焦/切页均不写盘，
    只有点「确认保存」才落盘）。开机自启动勾选态取自注册表（与托盘菜单同源），
    开机后台运行取自 runtime。
    """
    try:
        cfg = _read_cfg()
        ct = cfg["checkin_time"]
        verbose = bool(cfg["host_verbose"])
        bg = bool(cfg.get("autostart_background"))
    except (OSError, ValueError) as e:
        _host_log("设置载入失败：%s" % e)
        ct, verbose, bg = "00:05", False, False
    for h, val in (("edit_checkin", ct),):
        if _state.get(h):
            U.SetWindowTextW(_state[h], val)
    for h, val in (("chk_verbose", verbose),
                   ("chk_autostart_bg", bg)):
        if _state.get(h):
            U.SendMessageW(_state[h], BM_SETCHECK,
                           BST_CHECKED if val else 0, 0)
    auto = _autostart_enabled()
    if _state.get("chk_autostart"):
        U.SendMessageW(_state["chk_autostart"], BM_SETCHECK,
                       BST_CHECKED if auto else 0, 0)
    _autostart_lock_sync()

def _settings_save():
    """「确认保存」按钮唯一写盘入口：校验 HH:MM → 原子写回签到时间键
    与 GUI 流水开关；非法时间置顶提示且不写盘（保留输入供修改）。
    """
    vals = {}
    for key, h in (("checkin_time", "edit_checkin"),):
        if not _state.get(h):
            return
        buf = ctypes.create_unicode_buffer(64)
        U.SendMessageW(_state[h], WM_GETTEXT, 64, ctypes.addressof(buf))
        text = buf.value.strip()
        parts = text.split(":")
        valid = False
        if len(parts) == 2:
            try:
                hh, mm = int(parts[0]), int(parts[1])
                valid = 0 <= hh <= 23 and 0 <= mm <= 59
            except ValueError:
                valid = False
        if not valid:
            _hint_show("时间格式无效：请输入 HH:MM（00:00–23:59），未保存")
            _host_log("设置写入被拒：%s=%r" % (key, text))
            return
        vals[key] = "%02d:%02d" % (hh, mm)
    if _state.get("chk_verbose"):
        got = U.SendMessageW(_state["chk_verbose"], BM_GETCHECK, 0, 0)
        vals["host_verbose"] = bool(got == BST_CHECKED)
    # 自启动勾选态取自复选框（与注册表同源），后台运行取自复选框。
    # 自启动关闭时后台运行强制写 false：依赖锁定下该框禁用，且防止残留 true
    # 在未来重新开启自启动时意外令开机进入后台模式。
    want_auto = False
    if _state.get("chk_autostart"):
        want_auto = U.SendMessageW(
            _state["chk_autostart"], BM_GETCHECK, 0, 0) == BST_CHECKED
    want_bg = False
    if _state.get("chk_autostart_bg"):
        want_bg = (want_auto and U.SendMessageW(
            _state["chk_autostart_bg"], BM_GETCHECK, 0, 0) == BST_CHECKED)
    vals["autostart_background"] = bool(want_bg)
    try:
        rp = _runtime_path()
        try:
            with open(rp, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                cfg = {}
        except (OSError, ValueError):
            cfg = {}
        cfg.update(vals)
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        tmp = rp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, rp)
        # 运行时即时生效：同步刷新日志开关缓存，避免"点了保存却没变化"
        if "host_verbose" in vals:
            global _HOST_VERBOSE
            _HOST_VERBOSE = vals["host_verbose"]
        _host_log("设置已保存：%s" % vals)
        # 即时唤醒 payload 重读配置（脉冲：未进 wait 时也保持 set，不丢唤醒）
        _state["cfg_wake"].set()
        # 注册表自启动联动：runtime 先落盘，_autostart_cmd 才能读到最新
        # autostart_background 生成带/不带 --background 的正确命令。
        # 无条件重写（含关闭时删值）：保证命令标志与设置页勾选态始终一致。
        try:
            _autostart_set(want_auto)
            _host_log("开机自启(设置页) -> %s" % ("on" if want_auto else "off"))
        except OSError as e:
            _host_log("开机自启(设置页)失败：%s" % e)
        # 开关打开后，本行及后续流水立即落盘；关闭时本行也不再出现
        _host_dbg("settings applied: host_verbose=%s" % _host_verbose())
        _hint_show("设置已保存，即时生效")
    except (OSError, ValueError) as e:
        _host_log("设置写入失败：%s" % e)
        _hint_show("设置保存失败，请检查日志")

def _hint_expire():
    if _state["miss_at"] and time.monotonic() - _state["miss_at"] >= 2.0:
        _state["miss_at"] = 0.0
        if _state.get("hint_popup"):
            U.ShowWindow(_state["hint_popup"], SW_HIDE)

def _hint_show_impl(text):
    popup = _state.get("hint_popup")
    tip = _state.get("hint")
    if not (popup and tip):
        _host_log("提示气泡跳过：popup=%r tip=%r" % (popup, tip))
        return
    U.SetWindowTextW(tip, text)
    buf = ctypes.create_unicode_buffer(text)
    hdc = U.GetDC(popup)
    if _state.get("hfont_tab"):
        G.SelectObject(hdc, _state["hfont_tab"])
    sz = w.POINT(0, 0)  # SIZE 与 POINT 同布局，GetTextExtentPoint32W 通用
    G.GetTextExtentPoint32W(hdc, buf, len(text), ctypes.byref(sz))
    U.ReleaseDC(popup, hdc)
    pw = sz.x + 2 * GUI_POPUP_PAD_X
    ph = sz.y + 2 * GUI_POPUP_PAD_Y
    gui = _state["gui"]
    rect = w.RECT()
    U.GetClientRect(gui, ctypes.byref(rect))
    tr = w.RECT(0, 0, rect.right, rect.bottom)
    U.SendMessageW(_state["tab"], TCM_ADJUSTRECT, 0, ctypes.addressof(tr))
    pt = w.POINT((rect.right - rect.left - pw) // 2,
                 tr.top + GUI_SEARCH_BAR_H + 8)
    U.ClientToScreen(gui, ctypes.byref(pt))
    U.MoveWindow(tip, 0, 0, pw, ph, True)
    U.SetWindowPos(popup, 0, pt.x, pt.y, pw, ph,
                   SWP_NOZORDER | SWP_NOACTIVATE)
    U.ShowWindow(popup, SW_SHOWNA)
    _state["miss_at"] = time.monotonic()

def _hint_show(text):
    """未命中提示，复刻记事本：搜索栏下方弹独立顶层气泡（白底细边框、
    浮在日志内容上、不占浮层条布局、SW_SHOWNA 不抢搜索框焦点），
    2 秒后由定时刷新自动隐藏。气泡大小按文本自适应。"""
    try:
        _hint_show_impl(text)
    except Exception as e:
        # 窗口过程回调内异常会被吞掉（onefile exe 无 stderr），不显式
        # 落盘日志则表现为「无反应」假象——必须显式留痕。
        _host_log("提示气泡显示失败：%r" % (e,))

__all__ = ["_host_verbose","_host_dbg","_config_path", "_runtime_path", "_read_cfg", "_settings_load", "_settings_save", "_autostart_cmd", "_autostart_enabled", "_autostart_set", "_autostart_lock_sync", "_hint_show", "_hint_show_impl", "_hint_expire"]
