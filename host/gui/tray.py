# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：托盘/菜单/通知。"""

import ctypes
import os
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance)

from .state import _state
from .settings import (_autostart_enabled, _autostart_set,
                       _autostart_lock_sync, _host_dbg)  # noqa: F401
from .log_view import _show_tab  # noqa: F401

def _bubble(title, text, warn):
    """更新托盘气球字段（NIM_MODIFY + NIF_INFO，只动气球不动图标注册）。"""
    nid = _state["nid"]
    if nid:
        nid.uFlags = NIF_INFO
        nid.dwInfoFlags = NIIF_WARNING if warn else 0
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        S.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

def _notify(title, text):
    """缺卡告警双通道：托盘气泡（约 10 秒自消）+ 置顶模态弹窗（不点不消失）。

    弹窗阻塞 payload 线程直到点击；期间激活/补登/兑换收敛 tick
    暂停（同一 payload 线程串行），但告警内容多为重复提醒、点击后恢复，
    GUI 消息循环在独立线程仍响应。属已知权衡——不改造为 GUI 线程弹窗以
    避免新消息处理与回调异常风险（WNDPROC 异常吞没教训）。
    """
    _bubble(title, text, True)
    _host_dbg("balloon title=%s text=%s" % (title[:20], text[:40]))
    try:
        U.MessageBoxW(None, text[:1024], title[:63],
                      MB_ICONWARNING | MB_SYSTEMMODAL | MB_TOPMOST
                      | MB_SETFOREGROUND)
        _host_dbg("alert box dismissed")
    except Exception as e:
        _host_log("告警弹窗失败：%r" % (e,))

def _balloon(title, text):
    """轻量气泡提示（设置类操作反馈，不弹模态窗）。"""
    _bubble(title, text, False)

def _restore():
    g = _state["gui"]
    if g:
        U.ShowWindow(g, SW_SHOW)
        U.SetForegroundWindow(g)
        _show_tab()  # 还原后刷新可见页（含隐藏期间积累的脏数据）

def _hide():
    g = _state["gui"]
    if g:
        U.ShowWindow(g, SW_HIDE)
        _host_dbg("window hidden")

def _menu(hwnd):
    m = U.CreatePopupMenu()
    U.AppendMenuW(m, MF_STRING | (MF_CHECKED if _autostart_enabled() else 0),
                  4, "开机自启动")
    U.AppendMenuW(m, MF_SEPARATOR, 0, None)
    U.AppendMenuW(m, MF_STRING, 1, "还原窗口")
    U.AppendMenuW(m, MF_STRING, 2, "缩小到托盘")
    U.AppendMenuW(m, MF_STRING, 3, "退出程序")
    items = U.GetMenuItemCount(m)
    pt = w.POINT()
    U.GetCursorPos(ctypes.byref(pt))
    fg = U.SetForegroundWindow(hwnd)
    cmd = U.TrackPopupMenu(m, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                           pt.x, pt.y, 0, hwnd, None)
    U.PostMessageW(hwnd, WM_NULL, 0, 0)
    U.DestroyMenu(m)
    _host_dbg("menu items=%s cmd=%s fg=%s err=%s"
              % (items, cmd, fg, ctypes.get_last_error()))
    if cmd == 1:
        _restore()
    elif cmd == 2:
        _hide()
    elif cmd == 4:
        _autostart_toggle()
    elif cmd == 3:
        _host_log("已请求退出")
        _state["stop"].set()
        S.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(_state["nid"]))
        os._exit(0)

def _tray_register():
    """注册/重建托盘图标（首次启动 + 资源管理器重启后 TaskbarCreated 共用）。

    资源管理器重启会重建任务栏通知区域，所有已注册图标失效，Windows 广播
    TaskbarCreated 要求窗口主动重新 NIM_ADD 才能恢复；否则图标消失而进程、
    消息循环仍在，用户无法触达。_bubble 会把 nid.uFlags 改为 NIF_INFO，
    故每次注册前强制恢复完整注册标志，避免重建后图标/回调/TIP 丢失。
    """
    nid = _state["nid"]
    if not nid:
        return (0, 0)
    # 先删后加：资源管理器重启后旧图标可能尚未清理完（广播与销毁有时序
    # 竞争），直接 NIM_ADD 会因 (hWnd,uID) 仍存在而失败返回 0；删除不存在的
    # 图标同样返回 0 但无副作用，故统一「删→加」保证重建确定性。
    S.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
    nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP | NIF_SHOWTIP
    added = S.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
    nid.uVersion = NOTIFYICON_VERSION_4
    versioned = S.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(nid))
    return (added, versioned)

@WNDPROC
def _proc(hwnd, msg, wp, lp):
    if msg == CB_MSG:
        code = lp & 0xFFFF
        if code in (WM_RBUTTONUP, WM_CONTEXTMENU, WM_LBUTTONDBLCLK):
            _host_dbg("tray cb=0x%X" % code)
        if code in (WM_RBUTTONUP, WM_CONTEXTMENU):
            U.PostMessageW(hwnd, APP_MENU, 0, 0)
        elif code == WM_LBUTTONDBLCLK:
            _restore()
        return 0
    if msg in (WM_RBUTTONUP, WM_CONTEXTMENU):
        _host_dbg("tray direct=0x%X" % msg)
        U.PostMessageW(hwnd, APP_MENU, 0, 0)
        return 0
    if msg == WM_LBUTTONDBLCLK:
        _restore()
        return 0
    if WM_TASKBAR_CREATED and msg == WM_TASKBAR_CREATED:
        # 资源管理器重启后任务栏重建： Windows 广播此消息要求窗口重新
        # NIM_ADD，否则图标消失但进程仍在。回调内异常被吞，须显式留痕。
        try:
            added, versioned = _tray_register()
            _host_log("任务栏已重建：tray_add=%s v4=%s"
                      % (added, versioned))
        except Exception as e:
            _host_log("任务栏重建失败：%r" % (e,))
        return 0
    if msg == WM_DESTROY:
        U.PostQuitMessage(0)
        return 0
    return U.DefWindowProcW(hwnd, msg, wp, lp)

def _autostart_toggle():
    on = not _autostart_enabled()
    try:
        _autostart_set(on)
        _host_log("开机自启 -> %s" % ("on" if on else "off"))
        # 与设置页勾选框保持同源：菜单切换后回填勾选态并重算依赖锁定。
        if _state.get("chk_autostart"):
            U.SendMessageW(_state["chk_autostart"], BM_SETCHECK,
                           BST_CHECKED if on else 0, 0)
        _autostart_lock_sync()
        _balloon("开机自启动", "已开启，下次开机自动运行" if on else "已关闭")
    except OSError as e:
        _host_log("开机自启失败：%s" % e)
        _balloon("开机自启动", "设置失败（注册表写入被拒绝）")

__all__ = ["_bubble","_notify","_balloon","_restore","_hide","_menu","_tray_register","_proc","_autostart_toggle"]
