# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：查找浮层/未命中气泡。"""

import ctypes
import os
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance)

from .state import _state
from .settings import _hint_show, _host_dbg  # noqa: F401
from .log_view import _scroll_end, _tab_sel, _visible_edit, _scroll_caret  # noqa: F401

# 由 gui.layout 在定义完成后注入真实重排函数（避免 search↔layout 顶层循环导入）。
_layout = None

def _find(direction):
    """查找共用实现：direction>0 向下（从选区末尾，末尾回绕开头），
    direction<0 向上（从选区起点，开头回绕末尾）；不区分大小写。
    两向的取端点、匹配方向、回绕与日志标签由 direction 统一推导，
    命中提示 / 选区高亮 / 滚动 / 日志样板只维护一份。
    """
    tag = "find-next" if direction > 0 else "find-prev"
    edit = _visible_edit()
    needle = _search_text()
    if direction > 0:
        _host_dbg("find-next enter edit=%r needle=%r"
                  % (edit, needle[:20]))
    if not edit or not needle:
        return
    hay = _edit_text(edit).lower()
    if not hay:
        _hint_show("无内容")
        return
    pos = ctypes.c_int()
    if direction > 0:
        U.SendMessageW(edit, EM_GETSEL, 0, ctypes.addressof(pos))
    else:
        U.SendMessageW(edit, EM_GETSEL, ctypes.addressof(pos), 0)
    ned = needle.lower()
    if direction > 0:
        hit = hay.find(ned, pos.value)
        if hit == -1:
            hit = hay.find(ned)  # 回绕：从开头再找一次
    else:
        hit = hay.rfind(ned, 0, pos.value)
        if hit == -1:
            hit = hay.rfind(ned)  # 回绕：从末尾再找一次
    if hit == -1:
        _hint_show("未找到")
        _host_dbg("%s q=%r miss" % (tag, needle[:20]))
        return
    _state["miss_at"] = 0.0
    if _state["hint"]:
        U.SetWindowTextW(_state["hint"], "")
    U.SendMessageW(edit, EM_SETSEL, hit, hit + len(ned))
    _scroll_caret(edit)
    _host_dbg("%s q=%r hit=%d from=%d len=%d"
              % (tag, needle[:20], hit, pos.value, len(hay)))

def _find_next():
    """向下查找：从选区末尾起匹配（不区分大小写），到末尾回绕开头。"""
    _find(1)

def _find_prev():
    """向上查找：从选区起点向前匹配（不区分大小写），到开头回绕末尾。"""
    _find(-1)

@WNDPROC
def _hint_popup_proc(hwnd, msg, wp, lp):
    """提示气泡顶层窗口过程：纯转发（文本由内嵌 STATIC 承担）。"""
    return U.DefWindowProcW(hwnd, msg, wp, lp)

def _search_show():
    """Ctrl+F（加速键）唤出检索浮层：日志区让位一行，浮层条占其顶部。"""
    _state["search_open"] = True
    _layout()  # 先重排（日志区让位），再显示浮层控件
    for k in ("search", "btn_next", "btn_prev", "btn_close"):
        h = _state[k]
        if h:
            U.ShowWindow(h, SW_SHOW)
    # hint 不在此列：仅检索未命中时按需显示（空 STATIC 也占位灰块）
    s = _state["search"]
    if s:
        U.SetFocus(s)
        U.SendMessageW(s, EM_SETSEL, 0, -1)
    # 几何自证：记录浮层各控件在主窗口客户区的位置与可见性，供真机
    # 裁决布局问题。原点经 MapWindowPoints 映射（GetWindowRect 是屏幕
    # 坐标，直接当客户坐标喂映射会叠加偏移得出假值）。
    geo = []
    for k in ("search", "btn_next", "btn_prev", "btn_close", "hint_popup"):
        h = _state[k]
        if not h:
            geo.append((k, None))
            continue
        rc = w.RECT()
        U.GetWindowRect(h, ctypes.byref(rc))
        pt = w.POINT(0, 0)
        U.MapWindowPoints(h, _state["gui"], ctypes.byref(pt), 1)
        geo.append((k, (pt.x, pt.y, rc.right - rc.left,
                        rc.bottom - rc.top)))
    _host_dbg("search shown geo(x,y,w,h)=%s vis=%s"
              % (geo, [bool(U.IsWindowVisible(_state[k]))
                       for k in ("search", "btn_next", "btn_prev",
                                 "btn_close", "hint_popup")]))

def _search_hide():
    """关闭检索浮层（Esc 或 ×）：隐藏浮层控件、日志区恢复全高。"""
    _state["search_open"] = False
    _state["miss_at"] = 0.0
    for k in ("search", "btn_next", "btn_prev", "btn_close", "hint_popup"):
        h = _state[k]
        if h:
            U.ShowWindow(h, SW_HIDE)
    _layout()
    e = _visible_edit()
    if e:
        U.SetFocus(e)
        _scroll_end(e)
    _host_dbg("search hidden")

def _search_text():
    """搜索框当前词（去首尾空白）。"""
    s = _state["search"]
    if not s:
        return ""
    n = U.GetWindowTextLengthW(s)
    buf = ctypes.create_unicode_buffer(n + 1)
    U.GetWindowTextW(s, buf, n + 1)
    return buf.value.strip()

def _edit_text(edit):
    """读出 EDIT 全部文本（WM_GETTEXT 指针参数须显式传缓冲地址）。"""
    total = U.SendMessageW(edit, WM_GETTEXTLENGTH, 0, 0)
    if total <= 0:
        return ""
    tb = ctypes.create_unicode_buffer(total + 1)
    U.SendMessageW(edit, WM_GETTEXT, total + 1,
                   ctypes.cast(tb, ctypes.c_void_p).value)
    return tb.value

@WNDPROC
def _search_proc(hwnd, msg, wp, lp):
    """搜索框子类化：回车向下查找、Esc 关闭检索栏，其余交回原过程。"""
    if msg == WM_KEYDOWN and wp == VK_RETURN:
        _find_next()
        return 0
    if msg == WM_KEYDOWN and wp == VK_ESCAPE:
        _search_hide()
        return 0
    return U.CallWindowProcW(_state["search_prev"], hwnd, msg, wp, lp)

__all__ = ["_find", "_find_next", "_find_prev", "_search_show", "_search_hide", "_search_text", "_edit_text", "_hint_popup_proc", "_search_proc"]
