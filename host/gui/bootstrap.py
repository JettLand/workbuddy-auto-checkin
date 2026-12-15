# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：GUI 初始化/消息循环/入口。"""

import base64
import ctypes
import ctypes.wintypes as w
import os
import runpy
import sys
import threading
import time

from defaults import DEFAULT_CONFIG
from .state import _state
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance, _activate_existing)

from .settings import (_read_cfg, _settings_save, _hint_show,
                       _host_dbg)  # noqa: F401
from .logview import _refresh_log  # noqa: F401
from .search import _hint_popup_proc, _search_proc  # noqa: F401
from .layout import _main_proc, _layout  # noqa: F401
from .tray import (_notify, _balloon, _menu, _tray_register, _proc)  # noqa: F401

def _create_gui(inst, hicon):
    """创建主窗口（标题栏图标＝统一图标）+ 标签页日志区（只读双 EDIT）。

    窗口承担原控制台的交互角色：「当前信息」页展示本次运行输出，
    「历史信息」页展示此前运行日志；点 X 或托盘菜单「缩小到托盘」
    仅隐藏，程序继续在托盘后台运行。
    """
    C.InitCommonControlsEx(ctypes.byref(
        INITCOMMONCONTROLSEX(ctypes.sizeof(INITCOMMONCONTROLSEX),
                             ICC_TAB_CLASSES)))
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = _main_proc
    wc.hInstance = inst
    wc.hIcon = hicon
    wc.hIconSm = hicon
    wc.hCursor = U.LoadCursorW(None, IDC_ARROW)
    wc.hbrBackground = ctypes.c_void_p(6)  # (HBRUSH)(COLOR_WINDOW+1)
    wc.lpszClassName = "WBMain"
    U.RegisterClassExW(ctypes.byref(wc))
    # 开机后台运行：仅注册表 Run 项携带 --background（手动启动不带），
    # 据此令主窗口隐藏启动，托盘图标与 payload 线程照常工作，用户可从
    # 托盘「还原窗口」唤回。
    bg_hidden = "--background" in sys.argv[1:]
    gui = U.CreateWindowExW(0, "WBMain", "WorkBuddy 自动签到",
                            WS_OVERLAPPEDWINDOW | (0 if bg_hidden else WS_VISIBLE),
                            0, 0, GUI_W, GUI_H,
                            None, None, inst, None)
    if bg_hidden:
        _host_log("开机后台运行：主窗口隐藏启动")
    tab = U.CreateWindowExW(0, "SysTabControl32", None,
                            WS_CHILD | WS_VISIBLE,
                            0, 0, 0, 0, gui, None, inst, None)
    _state["gui"] = gui
    _state["tab"] = tab
    # ES_NOHIDESEL：查找命中后焦点仍在搜索框，EDIT 失焦默认隐藏选区
    # 会使命中高亮不可见（表现＝查找"无反应"）。
    # ⚠ 本窗口所有子控件一律不加 WS_CLIPSIBLINGS：真机实测 z 序中
    # 标签控件位于一切之上（GW_CHILD 首个＝SysTabControl32），任何
    # 带此样式的控件绘制时都会裁掉"上方兄弟"＝被标签白底裁死而
    # 永不显示（2026-11-26 全空白回归根因：EDIT 与检索浮层同病灶）。
    # 重叠已由让位布局从根上消除，绘制先后由 _layout 移动顺序
    # （tab→浮层→EDIT）天然保证，无需 CLIPSIBLINGS。
    style = (WS_CHILD | WS_VISIBLE | WS_VSCROLL
             | ES_MULTILINE | ES_AUTOVSCROLL | ES_READONLY | ES_NOHIDESEL)
    edit_cur = U.CreateWindowExW(0, "EDIT", None, style,
                                 0, 0, 0, 0, gui, None, inst, None)
    edit_hist = U.CreateWindowExW(0, "EDIT", None,
                                  style & ~WS_VISIBLE,
                                  0, 0, 0, 0, gui, None, inst, None)
    _state["edit_cur"] = edit_cur
    _state["edit_hist"] = edit_hist
    hfont = G.CreateFontW(GUI_FONT_H, 0, 0, 0, 400, 0, 0, 0,
                          DEFAULT_CHARSET, 0, 0, 0, 0, GUI_FONT_FACE)
    # 标签页插入：显式递增索引（曾两次插 index=0 致默认选中错位）；
    # TCITEMW 必须与 commctrl.h 原型一致（lpReserved 为 UINT，x64 共
    # 40 字节、pszText@16）——此前误声明为 LPARAM 致结构错位、文本恒空。
    for idx, name in enumerate(("当前信息", "历史信息", "设置")):
        buf = ctypes.create_unicode_buffer(name)
        item = TCITEMW()
        item.mask = 1  # TCIF_TEXT
        item.pszText = ctypes.cast(buf, w.LPWSTR)
        item.cchTextMax = len(name) + 1
        U.SendMessageW(tab, TCM_INSERTITEMW, idx, ctypes.addressof(item))
    # 设置页（第三页）控件：签到时间输入框 + GUI 流水开关 + 「确认保存」按钮。
    # 与日志 EDIT 一样不加 WS_CLIPSIBLINGS（本窗口 z 序反常，见上方注释）。
    lbl_checkin = U.CreateWindowExW(0, "STATIC", "签到时间：",
                                    WS_CHILD | SS_CENTERIMAGE,
                                    0, 0, 0, 0, gui,
                                    GUI_LBL_CHECKIN_TIME, inst, None)
    edit_checkin = U.CreateWindowExW(WS_EX_CLIENTEDGE, "EDIT", None,
                                     WS_CHILD | ES_AUTOHSCROLL,
                                     0, 0, 0, 0, gui,
                                     GUI_EDIT_CHECKIN_TIME, inst, None)
    chk_verbose = U.CreateWindowExW(0, "BUTTON", "记录 GUI 流水日志（排障用）",
                                    WS_CHILD | BS_AUTOCHECKBOX,
                                    0, 0, 0, 0, gui, GUI_CHK_VERBOSE, inst, None)
    chk_autostart = U.CreateWindowExW(0, "BUTTON", "开机自启动",
                                      WS_CHILD | BS_AUTOCHECKBOX,
                                      0, 0, 0, 0, gui, GUI_CHK_AUTOSTART, inst, None)
    chk_autostart_bg = U.CreateWindowExW(
        0, "BUTTON", "开机后台运行（需先开启开机自启动）",
        WS_CHILD | BS_AUTOCHECKBOX,
        0, 0, 0, 0, gui, GUI_CHK_AUTOSTART_BG, inst, None)
    btn_save = U.CreateWindowExW(0, "BUTTON", "确认保存",
                                 WS_CHILD,
                                 0, 0, 0, 0, gui, GUI_BTN_SAVE, inst, None)
    _state["chk_verbose"] = chk_verbose
    _state["chk_autostart"] = chk_autostart
    _state["chk_autostart_bg"] = chk_autostart_bg
    _state["lbl_checkin"] = lbl_checkin
    _state["edit_checkin"] = edit_checkin
    _state["btn_save"] = btn_save
    # 检索浮层（记事本样式，默认隐藏不占空间）：Ctrl+F 唤出、Esc/× 关闭、
    # ↓/↑ 上下查找、回车即向下查找（回车/Esc 经子类化处理）
    search = U.CreateWindowExW(WS_EX_CLIENTEDGE, "EDIT", None,
                               WS_CHILD | ES_AUTOHSCROLL,
                               0, 0, 0, 0, gui, GUI_EDIT_SEARCH, inst, None)
    btn_next = U.CreateWindowExW(0, "BUTTON", "↓",
                                 WS_CHILD,
                                 0, 0, 0, 0, gui, GUI_BTN_NEXT, inst, None)
    btn_prev = U.CreateWindowExW(0, "BUTTON", "↑",
                                 WS_CHILD,
                                 0, 0, 0, 0, gui, GUI_BTN_PREV, inst, None)
    btn_close = U.CreateWindowExW(0, "BUTTON", "×",
                                  WS_CHILD,
                                  0, 0, 0, 0, gui, GUI_BTN_CLOSE, inst, None)
    # 未命中提示气泡（复刻记事本）：独立顶层 popup 窗口（owner=gui，
    # 不入任务栏、不占浮层条布局，浮在日志内容上），内嵌居中 STATIC
    # 显示文本。⚠ 不得做成 gui 的子控件——本窗口 z 序反常（标签控件
    # 位于一切之上），子控件渲染有被标签白底裁死的风险（见 EDIT 处注释）。
    wcp = WNDCLASSEXW()
    wcp.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wcp.lpfnWndProc = _hint_popup_proc
    wcp.hInstance = inst
    wcp.hCursor = U.LoadCursorW(None, IDC_ARROW)
    wcp.hbrBackground = ctypes.c_void_p(6)  # (HBRUSH)(COLOR_WINDOW+1)
    wcp.lpszClassName = GUI_HINT_CLASS
    U.RegisterClassExW(ctypes.byref(wcp))
    hint_popup = U.CreateWindowExW(0, GUI_HINT_CLASS, None,
                                   WS_POPUP | WS_BORDER,
                                   0, 0, 0, 0, gui, None, inst, None)
    hint = U.CreateWindowExW(0, "STATIC", None,
                             WS_CHILD | WS_VISIBLE | SS_CENTER
                             | SS_CENTERIMAGE,
                             0, 0, 0, 0, hint_popup, None, inst, None)
    _state["search"] = search
    _state["btn_next"] = btn_next
    _state["btn_prev"] = btn_prev
    _state["btn_close"] = btn_close
    _state["hint"] = hint
    _state["hint_popup"] = hint_popup
    for e in (edit_cur, edit_hist):
        U.SendMessageW(e, WM_SETFONT, hfont, 1)
    # 标签页头指定 Segoe UI（此前一直用 System 默认位图字体，观感差）
    hfont_tab = G.CreateFontW(GUI_TAB_FONT_H, 0, 0, 0, 400, 0, 0, 0,
                              DEFAULT_CHARSET, 0, 0, 0, 0, GUI_TAB_FONT_FACE)
    U.SendMessageW(tab, WM_SETFONT, hfont_tab, 1)
    U.SendMessageW(search, WM_SETFONT, hfont_tab, 1)
    for b in (btn_next, btn_prev, btn_close, btn_save, chk_verbose,
              chk_autostart, chk_autostart_bg):
        U.SendMessageW(b, WM_SETFONT, hfont_tab, 1)
    for e in (edit_checkin,):
        U.SendMessageW(e, WM_SETFONT, hfont_tab, 1)
    for lbl in (lbl_checkin,):
        U.SendMessageW(lbl, WM_SETFONT, hfont_tab, 1)
    U.SendMessageW(hint, WM_SETFONT, hfont_tab, 1)
    _state["hfont_tab"] = hfont_tab  # 提示气泡测量文本宽度用
    # 搜索框子类化：回车即时查找。旧窗口过程句柄存 _state，
    # WNDPROC 回调对象由装饰器持有防 GC。
    _state["search_prev"] = U.SetWindowLongPtrW(
        search, GWLP_WNDPROC,
        ctypes.cast(_search_proc, ctypes.c_void_p).value)
    _layout()
    _center_window(gui)
    U.SetTimer(gui, GUI_TIMER_ID, GUI_TIMER_MS, None)
    # 插入后读回自证：宿主日志记录返回值与控件实际持有的标签文本，
    # 供真机环境闭环（历史空标签根因＝结构体错位，非环境因素）。
    got = []
    for i in range(3):
        rb = ctypes.create_unicode_buffer(64)
        gi = TCITEMW()
        gi.mask = 1
        gi.pszText = ctypes.cast(rb, w.LPWSTR)
        gi.cchTextMax = 64
        rc = U.SendMessageW(tab, TCM_GETITEMW, i, ctypes.addressof(gi))
        got.append((rc, rb.value))
    _host_dbg("tab labels: %r sizeof=%d"
              % (got, ctypes.sizeof(TCITEMW)))
    _refresh_log()
    return gui

def _payload():
    p = os.path.join(_base(), "payload.py")
    if os.path.isfile(p):
        runpy.run_path(p, run_name="__main__",
                       init_globals={"_tray_notify": _notify,
                                     "_tray_balloon": _balloon,
                                     "_cfg_wake": _state["cfg_wake"]})

def main():
    if not _single_instance():
        _host_log("已有实例运行，拉起其窗口并提示")
        _activate_existing()  # 弹窗同时把已运行实例的窗口拉到前台
        U.MessageBoxW(None, "WorkBuddy 自动签到已在运行。\n"
                      "已为你打开窗口，也可从系统托盘图标查看。",
                      "WorkBuddy 自动签到",
                      MB_ICONINFORMATION | MB_SYSTEMMODAL
                      | MB_SETFOREGROUND | MB_TOPMOST)
        return
    U.DefWindowProcW.restype = LRESULT
    U.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    U.RegisterClassExW.restype = w.UINT
    U.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    U.CreateWindowExW.restype = w.HWND
    U.CreateWindowExW.argtypes = [
        w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p,
    ]
    U.GetMessageW.argtypes = [ctypes.POINTER(MSG), w.HWND, w.UINT, w.UINT]
    U.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    U.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    U.LoadIconW.restype = w.HICON
    U.LoadIconW.argtypes = [w.HINSTANCE, ctypes.c_void_p]
    U.CreateIconFromResourceEx.restype = w.HICON
    U.CreateIconFromResourceEx.argtypes = [ctypes.c_void_p, w.UINT, w.BOOL,
                                           w.DWORD, ctypes.c_int, ctypes.c_int,
                                           w.UINT]
    U.GetSystemMetrics.restype = ctypes.c_int
    U.GetSystemMetrics.argtypes = [ctypes.c_int]
    U.CreatePopupMenu.restype = w.HMENU
    U.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
    U.GetMenuItemCount.restype = ctypes.c_int
    U.GetMenuItemCount.argtypes = [w.HMENU]
    U.TrackPopupMenu.restype = w.UINT
    U.TrackPopupMenu.argtypes = [
        w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        w.HWND, ctypes.c_void_p,
    ]
    U.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
    U.SetForegroundWindow.argtypes = [w.HWND]
    U.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    U.DestroyMenu.argtypes = [w.HMENU]
    U.DestroyWindow.argtypes = [w.HWND]
    U.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    U.EnableWindow.restype = w.BOOL
    U.EnableWindow.argtypes = [w.HWND, w.BOOL]
    U.PostQuitMessage.argtypes = [ctypes.c_int]
    U.PeekMessageW.restype = w.BOOL
    U.PeekMessageW.argtypes = [ctypes.POINTER(MSG), w.HWND, w.UINT,
                               w.UINT, w.UINT]
    U.GetParent.restype = w.HWND
    U.GetParent.argtypes = [w.HWND]
    U.GetAncestor.restype = w.HWND
    U.GetAncestor.argtypes = [w.HWND, w.UINT]
    U.LoadCursorW.restype = w.HANDLE
    U.LoadCursorW.argtypes = [w.HINSTANCE, ctypes.c_void_p]
    U.SetTimer.restype = ctypes.c_size_t
    U.SetTimer.argtypes = [w.HWND, ctypes.c_size_t, w.UINT, ctypes.c_void_p]
    U.KillTimer.restype = w.BOOL
    U.KillTimer.argtypes = [w.HWND, ctypes.c_size_t]
    U.MoveWindow.restype = w.BOOL
    U.MoveWindow.argtypes = [w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, w.BOOL]
    U.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    U.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
    U.CallWindowProcW.restype = LRESULT
    U.CallWindowProcW.argtypes = [ctypes.c_void_p, w.HWND, w.UINT,
                                  w.WPARAM, w.LPARAM]
    U.SetFocus.restype = w.HWND
    U.SetFocus.argtypes = [w.HWND]
    U.GetWindowTextLengthW.restype = ctypes.c_int
    U.GetWindowTextLengthW.argtypes = [w.HWND]
    U.GetWindowTextW.restype = ctypes.c_int
    U.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    U.CreateAcceleratorTableW.restype = ctypes.c_void_p
    U.CreateAcceleratorTableW.argtypes = [ctypes.POINTER(ACCEL), ctypes.c_int]
    U.TranslateAcceleratorW.restype = ctypes.c_int
    U.TranslateAcceleratorW.argtypes = [w.HWND, ctypes.c_void_p,
                                        ctypes.POINTER(MSG)]
    U.SetWindowTextW.restype = w.BOOL
    U.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
    U.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    U.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    U.SystemParametersInfoW.restype = w.BOOL
    U.SystemParametersInfoW.argtypes = [w.UINT, w.UINT, ctypes.c_void_p, w.UINT]
    U.SetWindowPos.restype = w.BOOL
    U.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, w.UINT]
    U.MapWindowPoints.restype = ctypes.c_int
    U.MapWindowPoints.argtypes = [w.HWND, w.HWND, ctypes.c_void_p, w.UINT]
    K.CreateMutexW.restype = w.HANDLE
    K.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
    G.CreateFontW.restype = ctypes.c_void_p
    G.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, w.DWORD, w.DWORD,
                              w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.DWORD,
                              w.DWORD, w.LPCWSTR]
    S.Shell_NotifyIconW.restype = w.BOOL
    S.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    K.GetModuleHandleW.restype = w.HINSTANCE
    K.GetModuleHandleW.argtypes = [w.LPCWSTR]
    A.RegOpenKeyExW.restype = ctypes.c_long
    A.RegOpenKeyExW.argtypes = [ctypes.c_void_p, w.LPCWSTR, w.DWORD,
                                w.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    A.RegCloseKey.restype = ctypes.c_long
    A.RegCloseKey.argtypes = [ctypes.c_void_p]
    A.RegQueryValueExW.restype = ctypes.c_long
    A.RegQueryValueExW.argtypes = [ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_void_p]
    A.RegSetValueExW.restype = ctypes.c_long
    A.RegSetValueExW.argtypes = [ctypes.c_void_p, w.LPCWSTR, w.DWORD, w.DWORD,
                                 ctypes.c_void_p, w.DWORD]
    A.RegDeleteValueW.restype = ctypes.c_long
    A.RegDeleteValueW.argtypes = [ctypes.c_void_p, w.LPCWSTR]

    inst = K.GetModuleHandleW(None)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = _proc
    wc.hInstance = inst
    wc.lpszClassName = "WBHost"
    U.RegisterClassExW(ctypes.byref(wc))
    hwnd = U.CreateWindowExW(WS_EX_TOOLWINDOW, "WBHost", "",
                             WS_POPUP | WS_VISIBLE, 0, 0, 0, 0,
                             None, None, inst, None)
    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP | NIF_SHOWTIP
    nid.uCallbackMessage = CB_MSG
    nid.hIcon = (_tray_hicon(U.GetSystemMetrics(SM_CXSMICON) or 16,
                             U.GetSystemMetrics(SM_CYSMICON) or 16)
                 or U.LoadIconW(None, IDI_APPLICATION))
    nid.szTip = "WorkBuddy 自动签到"
    _state["nid"] = nid
    added, versioned = _tray_register()
    big_icon = (_tray_hicon(32, 32)
                or U.LoadIconW(None, IDI_APPLICATION))
    gui = _create_gui(inst, big_icon)
    _host_log("宿主就绪 hwnd=%s tray_add=%s v4=%s gui=%s err=%s"
              % (hwnd, added, versioned, gui, ctypes.get_last_error()))
    # Ctrl+F 加速键（通用惯例）：焦点在任何控件上都触发，GUI_ACCEL_FIND
    # 命令经 WM_COMMAND 到达 _main_proc → _search_show（浮层唤出）。
    acc = ACCEL(FCONTROL | FVIRTKEY, ord("F"), GUI_ACCEL_FIND)
    haccel = U.CreateAcceleratorTableW(ctypes.byref(acc), 1)
    threading.Thread(target=_payload, daemon=True).start()
    m = MSG()
    while U.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
        if m.message == APP_MENU:
            if time.monotonic() - _state["last_menu"] >= 0.8:
                _menu(hwnd)
                _state["last_menu"] = time.monotonic()
                drain = MSG()
                while U.PeekMessageW(ctypes.byref(drain), None,
                                     APP_MENU, APP_MENU, PM_REMOVE):
                    pass
            continue
        if haccel and U.TranslateAcceleratorW(gui, haccel, ctypes.byref(m)):
            continue  # 加速键已派发为 WM_COMMAND，不再 Translate/Dispatch
        U.TranslateMessage(ctypes.byref(m))
        U.DispatchMessageW(ctypes.byref(m))
    # 消息循环退出自证：静默退出（非托盘「退出程序」）在此留痕
    _host_log("宿主消息循环结束（WM_QUIT 或 GetMessageW error）")

__all__ = ["main"]
