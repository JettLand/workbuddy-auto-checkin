# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：GUI 布局/窗口过程/消息循环/入口。"""

import base64
import ctypes
import ctypes.wintypes as w
import os
import runpy
import threading
import time

from defaults import DEFAULT_CONFIG
from .state import _state
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance)

from .settings import (_read_cfg, _settings_save, _autostart_lock_sync,
                       _hint_show, _hint_expire, _settings_load,
                       _host_dbg)  # noqa: F401
from .logview import (_log_load_full, _refresh_log, _show_tab, _scroll_end,
                      _tab_sel, _visible_edit)  # noqa: F401
from .search import (_find_next, _find_prev, _search_show, _search_hide,
                     _hint_popup_proc, _search_proc)  # noqa: F401
from .tray import (_notify, _balloon, _menu, _tray_register, _proc,
                   _restore, _hide)  # noqa: F401

@WNDPROC
def _main_proc(hwnd, msg, wp, lp):
    """GUI 主窗口过程：右上角关闭（X）仅隐藏到托盘，不退出程序。"""
    if msg == WM_CLOSE:
        U.ShowWindow(hwnd, SW_HIDE)
        _host_log("窗口已关闭至托盘（X）")
        return 0
    if msg == WM_SIZE:
        _layout()
        return 0
    if msg == WM_COMMAND:
        cid, code = wp & 0xFFFF, (wp >> 16) & 0xFFFF
        if cid == GUI_BTN_NEXT and code == BN_CLICKED:
            _find_next()
        elif cid == GUI_BTN_PREV and code == BN_CLICKED:
            _find_prev()
        elif cid == GUI_BTN_CLOSE and code == BN_CLICKED:
            _search_hide()
        elif cid == GUI_BTN_SAVE and code == BN_CLICKED:
            _settings_save()  # 唯一写盘入口：仅此按钮触发
        elif cid == GUI_CHK_AUTOSTART and code == BN_CLICKED:
            _autostart_lock_sync()  # 勾选变化即时锁定/解锁后台框（未写盘）
        elif cid == GUI_ACCEL_FIND:  # Ctrl+F 唤出检索浮层（设置页屏蔽）
            if _tab_sel() != 2:
                _search_show()
        return 0
    if msg == WM_NOTIFY:
        try:
            nm = ctypes.cast(ctypes.c_void_p(lp),
                             ctypes.POINTER(NMHDR)).contents
        except Exception:
            return 0
        if nm.code == TCN_SELCHANGE and nm.hwndFrom == _state["tab"]:
            _show_tab()
            return 0
        return 0
    if msg == WM_TIMER and wp == GUI_TIMER_ID:
        try:
            _refresh_log()
            _hint_expire()  # 浮层提示 2 秒自动清除
        except Exception as e:
            _host_log("界面刷新失败：%r" % (e,))
        return 0
    return U.DefWindowProcW(hwnd, msg, wp, lp)

def _layout():
    """按窗口尺寸与检索浮层开合重排。

    浮层打开时日志区让出顶部一行高度（记事本语义：检索栏占独立行，
    不覆盖日志文本），浮层条与日志区互不重叠，从根上消除遮挡与
    重绘闪烁透视；关闭时日志区恢复全高（Ctrl+F 唤出才占位）。
    """
    gui, tab = _state["gui"], _state["tab"]
    if not gui or not tab:
        return
    rect = w.RECT()
    U.GetClientRect(gui, ctypes.byref(rect))
    cw, ch = rect.right - rect.left, rect.bottom - rect.top
    m = 6
    U.MoveWindow(tab, 0, 0, cw, ch, True)
    r = w.RECT(0, 0, cw, ch)
    U.SendMessageW(tab, TCM_ADJUSTRECT, 0, ctypes.addressof(r))
    if not _state.get("layout_logged"):
        _state["layout_logged"] = True
        # 首次布局自证：空白屏回归时区分「几何异常」与「文本未载入」
        _host_dbg("layout cw=%d ch=%d r=(%d,%d,%d,%d)"
                  % (cw, ch, r.left, r.top, r.right, r.bottom))
    if _state["search_open"]:
        bar_h = GUI_SEARCH_BAR_H
        bw = GUI_BTN_SQ
        # 浮层条：× 贴右，↑↓ 依次向左，搜索框占剩余宽度
        # （未命中提示是独立顶层气泡，不占浮层条布局）
        bx_close = r.right - m - bw
        bx_prev = bx_close - bw
        bx_next = bx_prev - bw
        y = r.top + 2
        bh = bar_h - 4
        U.MoveWindow(_state["btn_close"], bx_close, y, bw, bh, True)
        U.MoveWindow(_state["btn_prev"], bx_prev, y, bw, bh, True)
        U.MoveWindow(_state["btn_next"], bx_next, y, bw, bh, True)
        U.MoveWindow(_state["search"], r.left + 2, y,
                     bx_next - m - (r.left + 2), bh, True)
    else:
        bar_h = 0
    for e in (_state["edit_cur"], _state["edit_hist"]):
        if e:
            U.MoveWindow(e, r.left, r.top + bar_h, r.right - r.left,
                         r.bottom - r.top - bar_h, True)
    # 设置页控件布局（idx==2 才显示，其余页隐藏不占位）：
    # 全控件共用统一左边缘 x0（内容区整体居中），避免签到时间组与勾选框
    # 各自居中造成勾选框相对窗口右偏；整块垂直居中，随窗口自适应。
    if _state.get("edit_checkin"):
        cw2 = r.right - r.left
        ch2 = r.bottom - r.top
        lw, iw, gap, ih = 90, 150, 12, 26  # 标签宽 / 输入框宽 / 间距 / 控件高
        checks = ("chk_verbose", "chk_autostart", "chk_autostart_bg")
        # 勾选框宽按文字实测动态推导：贴合文字，避免宽控件露出大块灰底
        chk_ws = [_ctl_text_w(_state[k]) + 36 if _state.get(k) else 0
                  for k in checks]  # 36=方框+左右留白
        content_w = max([lw + gap + iw] + chk_ws)
        x0 = r.left + (cw2 - content_w) // 2  # 统一左边缘（内容区水平居中）
        row_step = ih + 14                   # 行纵向间距（较紧凑）
        btn_gap = 20                         # 按钮与最后一行的间距
        block_h = row_step * len(checks) + ih + btn_gap + ih
        y0 = r.top + max(m * 2, (ch2 - block_h) // 2) + bar_h
        lbl, edt, ry = "lbl_checkin", "edit_checkin", y0
        if _state.get(lbl):
            U.MoveWindow(_state[lbl], x0, ry, lw, ih, True)
        U.MoveWindow(_state[edt], x0 + lw + gap, ry, iw, ih, True)
        for i, key in enumerate(checks):
            if _state.get(key):
                U.MoveWindow(_state[key], x0,
                             y0 + row_step * (i + 1), chk_ws[i], ih, True)
        if _state.get("btn_save"):
            bw = 120
            bx = x0 + (content_w - bw) // 2  # 按钮在内容区内居中
            U.MoveWindow(_state["btn_save"], bx,
                         y0 + row_step * len(checks) + ih + btn_gap, bw, ih, True)

__all__ = ["_main_proc", "_layout"]

# _layout 供 search 内部回调（浮层显隐后重排）；search 不能顶层反向 import
# layout（会成环），故定义完成后注入其模块全局——与图标字节源注入同一惯例。
import gui.search as _gui_search
_gui_search._layout = _layout
