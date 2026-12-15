import base64
import ctypes
import ctypes.wintypes as w
import json
import os
import runpy
import sys
import threading
import time

# 冻结态 boot.py 以 runpy.run_path 加载本外置脚本，不会自动把脚本目录
# 加入 sys.path（payload.py 靠自身 sys.path.insert 才能 import 同目录模块）；
# 与 payload.py 同模式显式插入，确保同目录 logutil 可导入。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logutil
from defaults import DEFAULT_CONFIG

U = ctypes.WinDLL("user32", use_last_error=True)
S = ctypes.WinDLL("shell32", use_last_error=True)
K = ctypes.WinDLL("kernel32", use_last_error=True)
A = ctypes.WinDLL("advapi32", use_last_error=True)
G = ctypes.WinDLL("gdi32", use_last_error=True)
C = ctypes.WinDLL("comctl32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

# ⚠ ctypes 签名固化：64 位进程里窗口/GDI 句柄与栈地址常超 32 位 c_int
# 范围，无签名的 ctypes 调用传 `addressof(buf)`/句柄时会随机抛
# OverflowError（2026-11-26 提示气泡 ArgumentError 实证——回调内异常
# 被吞即表现为「无反应」假象）。对涉及句柄/缓冲地址的高频函数显式
# 声明签名，全文件所有地址传参调用点一次性安全化。
U.SendMessageW.restype = LRESULT
U.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
U.GetDC.restype = w.HDC
U.GetDC.argtypes = [w.HWND]
U.ReleaseDC.argtypes = [w.HWND, w.HDC]
G.SelectObject.argtypes = [w.HDC, w.HANDLE]
G.GetTextExtentPoint32W.argtypes = [w.HDC, w.LPCWSTR, ctypes.c_int,
                                    ctypes.POINTER(w.POINT)]
U.ClientToScreen.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
U.RegisterWindowMessageW.restype = w.UINT
U.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
# SetWindowPos / SendMessageW 的签名在 main() 集中声明（restype + argtypes）


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.UINT), ("style", w.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE),
        ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR), ("hIconSm", w.HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT),
        ("uFlags", w.UINT), ("uCallbackMessage", w.UINT), ("hIcon", w.HICON),
        ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
        ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT),
        ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", w.HWND), ("message", w.UINT), ("wParam", w.WPARAM),
        ("lParam", w.LPARAM), ("time", w.DWORD), ("pt", w.POINT),
    ]


class ACCEL(ctypes.Structure):
    """键盘加速键表项（CreateAcceleratorTableW 消费，8 字节）。"""
    _fields_ = [("fVirt", w.BYTE), ("key", w.WORD), ("cmd", w.WORD)]


WM_DESTROY = 2
WM_RBUTTONUP = 0x205
WM_LBUTTONDBLCLK = 0x203
WM_CONTEXTMENU = 0x7B
WM_NULL = 0
NIM_ADD = 0
NIM_DELETE = 2
NIM_MODIFY = 1
NIM_SETVERSION = 4
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4
NIF_INFO = 0x10
NIF_SHOWTIP = 0x80
NIIF_WARNING = 2
MB_ICONWARNING = 0x30
MB_SYSTEMMODAL = 0x1000
MB_TOPMOST = 0x40000
MB_SETFOREGROUND = 0x10000
NOTIFYICON_VERSION_4 = 4
PM_REMOVE = 1
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_EX_TOOLWINDOW = 0x80
WS_CHILD = 0x40000000
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VSCROLL = 0x200000
ES_MULTILINE = 4
ES_AUTOVSCROLL = 0x40
ES_READONLY = 0x800   # 0x400 是 ES_OEMCONVERT（可编辑）——日志 EDIT 必须真只读
WM_CLOSE = 0x10
WM_SIZE = 0x5
WM_SETFONT = 0x30
WM_TIMER = 0x113
EM_SETSEL = 0xB1
EM_SCROLLCARET = 0xB7
IDC_ARROW = 32512
SW_HIDE = 0
SW_SHOW = 5
MF_STRING = 0
MF_CHECKED = 8
MF_SEPARATOR = 0x800
TPM_RETURNCMD = 0x100
TPM_RIGHTBUTTON = 2
IDI_APPLICATION = 32512
LR_DEFAULTCOLOR = 0
SM_CXSMICON = 49
SM_CYSMICON = 50
GUI_W = 760
GUI_H = 480
GUI_TIMER_ID = 1
GUI_TIMER_MS = 2000      # 静默轮询周期（无日志写入时省唤醒）
GUI_TIMER_FAST_MS = 250  # 活跃轮询周期（本轮有新增时逐条呈现）
POLL_IDLE_TICKS = 8      # 连续 N 个快 tick 无新增即回退慢周期（250*8=2s）
GUI_TAIL_BYTES = 4 * 1024 * 1024
GUI_FONT_H = -17  # 约 12.75pt（96dpi）
GUI_FONT_FACE = "Microsoft YaHei UI"
GUI_TAB_FONT_H = -15     # 标签页头约 11.25pt，略小于正文更协调
GUI_TAB_FONT_FACE = "Segoe UI"  # 中文经系统字体链接回退雅黑
WM_NOTIFY = 0x4E
TCM_GETCURSEL = 0x130B
TCM_INSERTITEMW = 0x133E  # TCM_FIRST+62
TCM_GETITEMW = 0x133C     # TCM_FIRST+60；⚠ 0x133D 是 SETITEMW——曾误用，
                          # GETITEM 处发 SETITEM 会把空缓冲写入清空文本
TCM_ADJUSTRECT = 0x1328
TCN_SELCHANGE = -551
ICC_TAB_CLASSES = 8
WM_GETTEXTLENGTH = 0x0E
WM_GETTEXT = 0x000D
WM_COMMAND = 0x111
WM_KEYDOWN = 0x100
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
GWLP_WNDPROC = -4
WS_EX_CLIENTEDGE = 0x200
ES_AUTOHSCROLL = 0x80
BN_CLICKED = 0
GUI_BTN_NEXT = 2001   # ↓ 向下查找
GUI_BTN_PREV = 2002   # ↑ 向上查找
GUI_BTN_CLOSE = 2003  # × 关闭检索栏
GUI_EDIT_SEARCH = 2004
GUI_ACCEL_FIND = 2005  # Ctrl+F 加速键命令 ID
# 设置页（第三页）控件 ID——避开检索浮层 2001~2005
GUI_EDIT_CHECKIN_TIME = 2006   # 签到时间输入框
GUI_BTN_SAVE = 2008            # 确认保存按钮
GUI_LBL_CHECKIN_TIME = 2009    # 签到时间文字标签
GUI_CHK_VERBOSE = 2011         # GUI 流水日志开关勾选框
GUI_CHK_AUTOSTART = 2012       # 开机自启动勾选框（与托盘菜单同源，读写注册表）
GUI_CHK_AUTOSTART_BG = 2013    # 开机后台运行勾选框（依赖自启动，写 runtime）
BS_AUTOCHECKBOX = 0x3
BM_GETCHECK = 0xF0
BM_SETCHECK = 0xF1
BST_CHECKED = 1
FVIRTKEY = 0x01
FCONTROL = 0x08
GUI_SEARCH_BAR_H = 32  # 检索浮层行高（唤出时日志区让位此高度）
GUI_BTN_SQ = 34        # 浮层内方形按钮宽高
ES_NOHIDESEL = 0x100   # 失焦仍显示选区（查找命中高亮在焦点位于搜索框时可见）
GUI_POPUP_PAD_X = 16   # 提示气泡水平内边距（文本两侧）
GUI_POPUP_PAD_Y = 8    # 提示气泡垂直内边距
GUI_HINT_CLASS = "WBHintPopup"  # 提示气泡独立顶层窗口类
SWP_NOACTIVATE = 0x10
SW_SHOWNA = 8          # 显示但不激活（气泡不抢搜索框焦点）
WS_BORDER = 0x800000
SS_CENTER = 0x1
SS_CENTERIMAGE = 0x200
EM_GETSEL = 0xB0
EM_REPLACESEL = 0xC2
DEFAULT_CHARSET = 1
MB_ICONINFORMATION = 0x40
SPI_GETWORKAREA = 0x0030
SWP_NOSIZE = 0x1
SWP_NOZORDER = 0x4
ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "WorkBuddyCheckin"
LOG_MARKER = "daemon started"


class NMHDR(ctypes.Structure):
    _fields_ = [("hwndFrom", w.HWND), ("idFrom", ctypes.c_size_t),
                ("code", ctypes.c_int)]


class TCITEMW(ctypes.Structure):
    """与 commctrl.h TCITEMW 原型严格一致（x64 共 40 字节）。

    历史教训：lpReserved1/2 曾误声明为 LPARAM(8B)，整体错位
    （pszText 落 @24 而控件读 @16）→ 插入"成功"但文本恒空。
    """
    _fields_ = [("mask", w.UINT), ("lpReserved1", w.UINT),
                ("lpReserved2", w.UINT), ("pszText", w.LPWSTR),
                ("cchTextMax", ctypes.c_int), ("iImage", ctypes.c_int),
                ("lParam", w.LPARAM)]


class INITCOMMONCONTROLSEX(ctypes.Structure):
    _fields_ = [("dwSize", w.DWORD), ("dwICC", w.DWORD)]
# 统一图标（绿色圆底+白色对勾）：base64 多帧 PNG-in-ICO 字节，与 exe 资源图标
# 同源（打包 --icon 消费同一条数据，构建时临时落盘、用后即删）。
TICON_B64 = ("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")
CB_MSG = 0x8001
APP_MENU = 0x8002
# 资源管理器重启后任务栏重建时系统广播此消息；返回 0 表示注册失败，
# _proc 分支以真值判断跳过，避免 msg=0（WM_NULL）误触发托盘重建。
WM_TASKBAR_CREATED = U.RegisterWindowMessageW("TaskbarCreated")

_state = {"nid": None, "gui": None, "tab": None,
          "edit_cur": None, "edit_hist": None,
          "edit_checkin": None, "btn_save": None,
          "lbl_checkin": None, "chk_verbose": None,
          "chk_autostart": None, "chk_autostart_bg": None,
          "search": None, "btn_next": None, "btn_prev": None,
          "btn_close": None, "hint": None, "hint_popup": None,
          "hfont_tab": None, "search_prev": None,
          "search_open": False, "miss_at": 0.0,
          "dirty_cur": False, "dirty_hist": False,
          "log_pos": None, "log_carry": b"",
          "poll_fast": False, "poll_idle": 0,
          "cur_text": "", "hist_text": "",
          "stop": threading.Event(), "last_menu": 0.0, "mutex": None,
          "cfg_wake": threading.Event()}


def _base():
    return os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, "frozen", False) else __file__))


def _host_log(msg):
    try:
        logutil.append("host", msg)
    except Exception:
        pass


_HOST_VERBOSE = None  # 首次调用读一次后缓存；设置页「确认保存」时同步刷新（即时生效）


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


def _crlf(s):
    """换行归一为 EDIT 所需 CRLF（文件为文本模式 CRLF，先归 LF 再转，防 \r\r\n）。"""
    return s.replace("\r\n", "\n").replace("\n", "\r\n")


def _log_path():
    return logutil.log_path("daemon")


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


def _safe_decode(b):
    """UTF-8 增量解码：结尾不完整的字符留作 carry 与下一批拼接。"""
    if not b:
        return "", b""
    i = len(b) - 1
    while i >= 0 and (b[i] & 0xC0) == 0x80:
        i -= 1
    if i >= 0 and (b[i] & 0x80):
        c = b[i]
        total = (2 if (c & 0xE0) == 0xC0 else 3 if (c & 0xF0) == 0xE0 else 4)
        if len(b) - i < total:
            try:
                return b[:i].decode("utf-8"), b[i:]
            except UnicodeDecodeError:
                pass
    try:
        return b.decode("utf-8"), b""
    except UnicodeDecodeError:
        return b.decode("utf-8", "replace"), b""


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


def _ctl_text_w(hwnd):
    """量控件文字像素宽（复用气泡测量法）：WM_GETTEXT 取文字、取控件
    HDC 与字体，GetTextExtentPoint32W 实测。异常返回 0（布局侧加固定余量）。"""
    try:
        n = U.SendMessageW(hwnd, WM_GETTEXTLENGTH, 0, 0)
        if not n:
            return 0
        buf = ctypes.create_unicode_buffer(n + 1)
        # SendMessageW.argtypes 第 4 参是 LPARAM(整数)，缓冲须转整数地址传入
        U.SendMessageW(hwnd, WM_GETTEXT, n + 1,
                       ctypes.cast(buf, ctypes.c_void_p).value)
        hdc = U.GetDC(hwnd)
        if _state.get("hfont_tab"):
            G.SelectObject(hdc, _state["hfont_tab"])
        sz = w.POINT(0, 0)  # SIZE 与 POINT 同布局
        G.GetTextExtentPoint32W(hdc, buf, n, ctypes.byref(sz))
        U.ReleaseDC(hwnd, hdc)
        return sz.x
    except Exception:
        return 0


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


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WorkBuddyCheckin"
HKEY_CURRENT_USER = 0x80000001
KEY_QUERY_VALUE = 1
KEY_SET_VALUE = 2
REG_SZ = 1
ERROR_FILE_NOT_FOUND = 2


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


def _tray_hicon(cx, cy):
    """从内嵌 ICO 字节选最接近目标尺寸的帧创建 HICON；失败返回 0。

    ICO 容器＝6 字节 ICONDIR + N×16 字节 ICONDIRENTRY（宽、高、颜色数、
    保留、色平面、位深、帧长、帧偏移；256 记 0）+ 各帧 PNG 数据。
    """
    if not TICON_B64:
        return 0
    raw = base64.b64decode(TICON_B64)
    count = int.from_bytes(raw[4:6], "little")
    best = None
    for i in range(count):
        e = raw[6 + 16 * i:22 + 16 * i]
        ew = e[0] or 256
        eh = e[1] or 256
        score = abs(ew - cx) + abs(eh - cy)
        if best is None or score < best[0]:
            best = (score, int.from_bytes(e[12:16], "little"),
                    int.from_bytes(e[8:12], "little"))
    _, off, size = best
    frame = raw[off:off + size]
    buf = (ctypes.c_char * len(frame)).from_buffer_copy(frame)
    return U.CreateIconFromResourceEx(buf, len(frame), True, 0x00030000,
                                      cx, cy, LR_DEFAULTCOLOR)


def _payload():
    p = os.path.join(_base(), "payload.py")
    if os.path.isfile(p):
        runpy.run_path(p, run_name="__main__",
                       init_globals={"_tray_notify": _notify,
                                     "_tray_balloon": _balloon,
                                     "_cfg_wake": _state["cfg_wake"]})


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


@WNDPROC
def _hint_popup_proc(hwnd, msg, wp, lp):
    """提示气泡顶层窗口过程：纯转发（文本由内嵌 STATIC 承担）。"""
    return U.DefWindowProcW(hwnd, msg, wp, lp)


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
def _search_proc(hwnd, msg, wp, lp):
    """搜索框子类化：回车向下查找、Esc 关闭检索栏，其余交回原过程。"""
    if msg == WM_KEYDOWN and wp == VK_RETURN:
        _find_next()
        return 0
    if msg == WM_KEYDOWN and wp == VK_ESCAPE:
        _search_hide()
        return 0
    return U.CallWindowProcW(_state["search_prev"], hwnd, msg, wp, lp)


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


def _center_window(hwnd):
    """窗口居中到工作区（排除任务栏），失败静默保持原位。"""
    r = w.RECT()
    if not U.GetWindowRect(hwnd, ctypes.byref(r)):
        return
    wa = w.RECT()
    if U.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(wa), 0):
        pass
    else:
        wa.left = wa.top = 0
        wa.right = U.GetSystemMetrics(0)   # SM_CXSCREEN
        wa.bottom = U.GetSystemMetrics(1)  # SM_CYSCREEN
    x = wa.left + (wa.right - wa.left - (r.right - r.left)) // 2
    y = wa.top + (wa.bottom - wa.top - (r.bottom - r.top)) // 2
    U.SetWindowPos(hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER)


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


def _single_instance():
    """防重复拉起：命名互斥量持锁判定；重复实例弹窗提示后由调用方退出。

    默认命名空间为会话局部（同用户同桌面防重即可，无需 Global\\ 前缀）。
    句柄存入 _state 防 GC 提前释放互斥量。
    """
    h = K.CreateMutexW(None, False, MUTEX_NAME)
    _state["mutex"] = h
    if not h or ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return False
    return True


def main():
    if not _single_instance():
        _host_log("已有实例运行，退出")
        U.MessageBoxW(None, "WorkBuddy 自动签到已在运行。\n"
                      "请从系统托盘图标打开窗口。",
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


if __name__ == "__main__":
    main()
