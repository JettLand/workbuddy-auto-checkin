# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：日志查看器。"""

import ctypes
import os
import json
import log_store
from .state import _state
from .win32 import *  # noqa: F401,F403
from .win32 import (U, S, K, A, G, C, w, LRESULT, WNDPROC, _base,
                    _host_log, _crlf, _safe_decode, _tray_hicon, _ctl_text_w,
                    _center_window, _single_instance)

from .settings import _settings_load, _host_dbg  # noqa: F401

def _log_path():
    return log_store.log_path("daemon")

def _scroll_caret(edit):
    """把光标滚入视野（不改变选区）。"""
    U.SendMessageW(edit, EM_SCROLLCARET, 0, 0)

def _repaint_now(edit):
    """按「标签先画、EDIT 后画」强制立即重绘（切页/整页重设后调用）。

    本窗口 z 序反常：标签控件位于一切子控件之上且覆盖整个客户区，
    切页隐藏旧页时暴露区域会触发标签控件重绘白底；若 EDIT 先画了
    文本，标签其后派发的白底绘制会把内容盖住（＝切页白屏、再切一次
    才出内容；无 WS_CLIPSIBLINGS 下最后写者胜出，2026-11-26 实测定
    案）。故先同步刷完标签的待绘制区域，再让 EDIT 最后重绘，顺序
    唯一确定。
    """
    if _state.get("tab"):
        U.UpdateWindow(_state["tab"])  # 先排空标签控件的白底绘制
    U.InvalidateRect(edit, None, True)
    U.UpdateWindow(edit)

def _scroll_end(edit):
    """把光标置于文本末尾并滚入视野（整页重设后使用）。

    ⚠ 不可用惯常的 EM_SETSEL(-1,-1)「全选到尾」：文件头 argtypes 已把
    WPARAM 固化为无符号 c_size_t，-1 会被包装成 2^64-1，EDIT 控件不再
    识别为「选到末尾」而静默忽略（2026-11-26 切页/首载不滚到底的根因）。
    故显式取文本长度作为末尾位置；光标定位在末尾单个位置，避免整页
    反白选区（ES_NOHIDESEL 下失焦也可见）。
    """
    n = U.SendMessageW(edit, WM_GETTEXTLENGTH, 0, 0)
    U.SendMessageW(edit, EM_SETSEL, n, n)
    _scroll_caret(edit)

def _tab_sel():
    """当前选中页索引（0 当前 / 1 历史 / 2 设置）：无选中等异常按第 0 页。"""
    sel = U.SendMessageW(_state["tab"], TCM_GETCURSEL, 0, 0)
    return sel if sel in (0, 1, 2) else 0

def _visible_edit():
    """当前选中页对应的日志 EDIT（设置页无日志 EDIT，返回 None）。"""
    idx = _tab_sel()
    if idx == 0:
        return _state["edit_cur"]
    if idx == 1:
        return _state["edit_hist"]
    return None  # idx==2 设置页

def _mirror_key(idx):
    """页索引 → 镜像文本键（cur_text/hist_text）；设置页 None。"""
    return "cur_text" if idx == 0 else ("hist_text" if idx == 1 else None)

def _dirty_key(idx):
    """页索引 → 脏标记键；设置页 None（不参与日志脏页机制）。"""
    return "dirty_cur" if idx == 0 else ("dirty_hist" if idx == 1 else None)

def _edit_reset(edit, txt, idx):
    """整页重设控件文本（首次加载/换页/截尾/脏页应用），滚到末尾。

    非当前选中页只标脏不写控件——multiline EDIT 在隐藏期间不重算
    换行布局，直接写再显示会出现旧空白视图（需再切一次标签才刷新）。
    """
    if not edit:
        return
    if _tab_sel() != idx:
        _state[_dirty_key(idx)] = True
        return
    U.SetWindowTextW(edit, txt)
    _scroll_end(edit)
    _repaint_now(edit)

def _edit_append(edit, add, idx):
    """真流式追加：EM_REPLACESEL 只写增量不重写全文，不打断用户翻阅；
    光标原本就在末尾时自动跟随滚动。非当前选中页只标脏（见 _edit_reset）。"""
    if not edit or not add:
        return
    if _tab_sel() != idx:
        _state[_dirty_key(idx)] = True
        return
    s0 = ctypes.c_int()
    e0 = ctypes.c_int()
    U.SendMessageW(edit, EM_GETSEL, ctypes.addressof(s0),
                   ctypes.addressof(e0))
    n = U.SendMessageW(edit, WM_GETTEXTLENGTH, 0, 0)
    follow = e0.value >= n
    U.SendMessageW(edit, EM_SETSEL, n, n)
    # EM_REPLACESEL 的 lParam 是字符串指针；SendMessageW 全局 argtypes
    # 限定 lParam 为整数，故显式传 buffer 地址（同步调用期间 buffer 存活）。
    buf = ctypes.create_unicode_buffer(add)
    U.SendMessageW(edit, EM_REPLACESEL, 0,
                   ctypes.cast(buf, ctypes.c_void_p).value)
    if follow:
        _scroll_caret(edit)

def _mirror_grow(key, txt):
    """把新增文本并入镜像，返回净增文本；镜像超限截尾时返回 None
    （调用方需整页重置以保持控件与镜像一致）。"""
    if not txt:
        return ""
    new = _state[key] + txt
    if len(new) > GUI_TAIL_BYTES:
        _state[key] = new[-GUI_TAIL_BYTES:]
        return None
    _state[key] = new
    return txt

def _marker_split(text):
    """返回 daemon started 所在行的行首下标；无 marker 返回 -1。

    LOG_MARKER 是行内子串，直接按 rfind 切会把该行时间戳前缀（无换行）
    留到历史页——下一轮前缀再拼上来即形成「两个时间戳同行」的怪行，
    且当前页首行会丢掉时间戳。按整行切分保证两页都以完整行为边界。
    """
    idx = text.rfind(LOG_MARKER)
    if idx == -1:
        return -1
    nl = text.rfind("\n", 0, idx)
    return nl + 1

def _log_load_full():
    """全量加载（首次/日志轮转时）：当前页置空起步，历史页收全部已有内容。

    首载发生在 payload 线程写出本轮 daemon started 之前（_create_gui 先于
    payload 线程启动），此时磁盘上最后一个 marker 属于上一轮。若按它切历史页，
    上一轮 marker 之后的签到记录会被划给当前页又被置空，永久丢失（表现为
    「历史信息停在上一轮最后一次启动日」）。故历史页取全部已有内容，当前页
    空白起步，本轮 marker 出现后由 _log_append 把新一轮流式写入当前页。
    """
    p = _log_path()
    data = b""
    try:
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            if size > GUI_TAIL_BYTES:
                f.seek(size - GUI_TAIL_BYTES)
            data = f.read()
        if size > GUI_TAIL_BYTES:
            nl = data.find(b"\n")  # 丢弃截断处的半行
            data = data[nl + 1:] if nl != -1 else b""
        _state["log_pos"] = os.path.getsize(p)
    except OSError:
        _state["log_pos"] = 0
    text = _crlf(data.decode("utf-8", "replace"))
    _state["cur_text"] = ""  # 首载空白：当前页只接收本轮启动后的流式日志
    # 历史页收全部已有内容：此时最后一个 marker 可能是上一轮的，若按它切，
    # 上一轮 marker 之后的记录会被划给当前页又被置空而丢失。
    _state["hist_text"] = text

def _log_append():
    """流式追加：只读新增字节增量写入当前页；若新增中出现 daemon started，
    标记前的内容归历史页、标记起的本轮内容流式追加到当前页（首载已置空）。
    日志变短视为轮转，全量重载。"""
    p = _log_path()
    try:
        size = os.path.getsize(p)
    except OSError:
        return
    pos = _state["log_pos"]
    if size < pos:
        _log_load_full()
        _edit_reset(_state["edit_cur"], _state["cur_text"], 0)
        _edit_reset(_state["edit_hist"], _state["hist_text"], 1)
        return
    if size == pos:
        return
    try:
        with open(p, "rb") as f:
            f.seek(pos)
            new = f.read()
    except OSError:
        return
    _state["log_pos"] = size
    text, carry = _safe_decode(_state["log_carry"] + new)
    _state["log_carry"] = carry
    idx = _marker_split(text)
    if idx != -1:
        hist_add = _mirror_grow("hist_text", _crlf(text[:idx]))
        if hist_add is None:
            _edit_reset(_state["edit_hist"], _state["hist_text"], 1)
        else:
            _edit_append(_state["edit_hist"], hist_add, 1)
        text = text[idx:]
    add = _mirror_grow("cur_text", _crlf(text))
    if add is None:
        _edit_reset(_state["edit_cur"], _state["cur_text"], 0)
    else:
        _edit_append(_state["edit_cur"], add, 0)

def _set_poll_interval(fast):
    """切换 GUI 轮询周期：活跃用快周期逐条呈现，静默回退慢周期省唤醒。

    仅在实际模式变化时 KillTimer+SetTimer，避免每 tick 空转重建定时器；
    _state["gui"] 在 _create_gui 创建窗口后即赋值，首载调用时已可用。
    """
    if _state["poll_fast"] == fast:
        return
    _state["poll_fast"] = fast
    gui = _state["gui"]
    if gui:
        U.KillTimer(gui, GUI_TIMER_ID)
        U.SetTimer(gui, GUI_TIMER_ID,
                   GUI_TIMER_FAST_MS if fast else GUI_TIMER_MS, None)

def _refresh_log():
    """定时刷新（流式）：首次全量加载，此后每轮只把新增字节追加进控件。

    动态周期：首载即切快周期（250ms），payload 随后分批写出的日志可被逐
    批捕获；连续 POLL_IDLE_TICKS 轮无新增则回退慢周期（2000ms）省唤醒。
    若首载不切快，定时器以 2000ms 慢周期起步，首轮 tick 时 payload 已把
    启动日志全写完，一次读入即整批刷新（表现为首启瞬间全刷）。
    """
    if _state["log_pos"] is None:
        _log_load_full()
        _edit_reset(_state["edit_cur"], _state["cur_text"], 0)
        _edit_reset(_state["edit_hist"], _state["hist_text"], 1)
        # 首载自证：两页字符数与读取位置——空白屏回归时判定文本是否载入
        _host_dbg("first load cur=%d hist=%d pos=%s"
                  % (len(_state["cur_text"]), len(_state["hist_text"]),
                     _state["log_pos"]))
        # 首载即快：payload 线程此时尚未写日志，慢周期首轮 tick 会错过整批
        _set_poll_interval(True)
        return
    before = _state["log_pos"]
    _log_append()
    if _state["log_pos"] > before:
        _state["poll_idle"] = 0
        _set_poll_interval(True)
    elif _state["poll_fast"]:
        _state["poll_idle"] += 1
        if _state["poll_idle"] >= POLL_IDLE_TICKS:
            _state["poll_idle"] = 0
            _set_poll_interval(False)

def _show_tab():
    """按 Tab 选中态切换三页可见性；日志两页脏页机制不变，设置页切换时
    从 config 重新载入输入值（不覆盖用户输入——仅切页时读盘填充）。"""
    idx = _tab_sel()
    if _state["edit_cur"]:
        U.ShowWindow(_state["edit_cur"], SW_SHOW if idx == 0 else SW_HIDE)
    if _state["edit_hist"]:
        U.ShowWindow(_state["edit_hist"], SW_SHOW if idx == 1 else SW_HIDE)
    for k in ("edit_checkin", "btn_save",
              "lbl_checkin", "chk_verbose",
              "chk_autostart", "chk_autostart_bg"):
        if _state.get(k):
            U.ShowWindow(_state[k], SW_SHOW if idx == 2 else SW_HIDE)
    if idx == 2:
        _settings_load()
        return
    e = _state["edit_cur"] if idx == 0 else _state["edit_hist"]
    if not e:
        return
    key = _dirty_key(idx)
    if _state[key]:
        _state[key] = False
        _edit_reset(e, _state[_mirror_key(idx)], idx)
    else:
        _scroll_end(e)
        _repaint_now(e)

__all__ = ["_log_path", "_log_load_full", "_log_append", "_refresh_log", "_show_tab", "_tab_sel", "_visible_edit", "_scroll_end", "_scroll_caret", "_edit_reset"]
