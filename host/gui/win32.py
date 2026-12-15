# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：Win32 类型/常量/底层 helper。"""
import ctypes
import ctypes.wintypes as w
import os
import sys

U = ctypes.WinDLL("user32", use_last_error=True)
S = ctypes.WinDLL("shell32", use_last_error=True)
K = ctypes.WinDLL("kernel32", use_last_error=True)
A = ctypes.WinDLL("advapi32", use_last_error=True)
G = ctypes.WinDLL("gdi32", use_last_error=True)
C = ctypes.WinDLL("comctl32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

from .state import _state  # noqa: F401  _single_instance 消费共享状态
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


U = ctypes.WinDLL("user32", use_last_error=True)
S = ctypes.WinDLL("shell32", use_last_error=True)
K = ctypes.WinDLL("kernel32", use_last_error=True)
A = ctypes.WinDLL("advapi32", use_last_error=True)
G = ctypes.WinDLL("gdi32", use_last_error=True)
C = ctypes.WinDLL("comctl32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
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
CB_MSG = 0x8001
APP_MENU = 0x8002
WM_TASKBAR_CREATED = U.RegisterWindowMessageW("TaskbarCreated")
_HOST_VERBOSE = None  # 首次调用读一次后缓存；设置页「确认保存」时同步刷新（即时生效）
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WorkBuddyCheckin"
HKEY_CURRENT_USER = 0x80000001
KEY_QUERY_VALUE = 1
KEY_SET_VALUE = 2
REG_SZ = 1
ERROR_FILE_NOT_FOUND = 2

def _base():
    return os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, "frozen", False) else __file__))

def _host_log(msg):
    try:
        logutil.append("host", msg)
    except Exception:
        pass

def _crlf(s):
    """换行归一为 EDIT 所需 CRLF（文件为文本模式 CRLF，先归 LF 再转，防 \r\r\n）。"""
    return s.replace("\r\n", "\n").replace("\n", "\r\n")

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

__all__ = ['U', 'S', 'K', 'A', 'G', 'C', 'LRESULT', 'WNDPROC', 'w', 'U', 'S', 'K', 'A', 'G', 'C', 'LRESULT', 'WNDPROC', 'WM_DESTROY', 'WM_RBUTTONUP', 'WM_LBUTTONDBLCLK', 'WM_CONTEXTMENU', 'WM_NULL', 'NIM_ADD', 'NIM_DELETE', 'NIM_MODIFY', 'NIM_SETVERSION', 'NIF_MESSAGE', 'NIF_ICON', 'NIF_TIP', 'NIF_INFO', 'NIF_SHOWTIP', 'NIIF_WARNING', 'MB_ICONWARNING', 'MB_SYSTEMMODAL', 'MB_TOPMOST', 'MB_SETFOREGROUND', 'NOTIFYICON_VERSION_4', 'PM_REMOVE', 'WS_POPUP', 'WS_VISIBLE', 'WS_EX_TOOLWINDOW', 'WS_CHILD', 'WS_OVERLAPPEDWINDOW', 'WS_VSCROLL', 'ES_MULTILINE', 'ES_AUTOVSCROLL', 'ES_READONLY', 'WM_CLOSE', 'WM_SIZE', 'WM_SETFONT', 'WM_TIMER', 'EM_SETSEL', 'EM_SCROLLCARET', 'IDC_ARROW', 'SW_HIDE', 'SW_SHOW', 'MF_STRING', 'MF_CHECKED', 'MF_SEPARATOR', 'TPM_RETURNCMD', 'TPM_RIGHTBUTTON', 'IDI_APPLICATION', 'LR_DEFAULTCOLOR', 'SM_CXSMICON', 'SM_CYSMICON', 'GUI_W', 'GUI_H', 'GUI_TIMER_ID', 'GUI_TIMER_MS', 'GUI_TIMER_FAST_MS', 'POLL_IDLE_TICKS', 'GUI_TAIL_BYTES', 'GUI_FONT_H', 'GUI_FONT_FACE', 'GUI_TAB_FONT_H', 'GUI_TAB_FONT_FACE', 'WM_NOTIFY', 'TCM_GETCURSEL', 'TCM_INSERTITEMW', 'TCM_GETITEMW', 'TCM_ADJUSTRECT', 'TCN_SELCHANGE', 'ICC_TAB_CLASSES', 'WM_GETTEXTLENGTH', 'WM_GETTEXT', 'WM_COMMAND', 'WM_KEYDOWN', 'VK_RETURN', 'VK_ESCAPE', 'GWLP_WNDPROC', 'WS_EX_CLIENTEDGE', 'ES_AUTOHSCROLL', 'BN_CLICKED', 'GUI_BTN_NEXT', 'GUI_BTN_PREV', 'GUI_BTN_CLOSE', 'GUI_EDIT_SEARCH', 'GUI_ACCEL_FIND', 'GUI_EDIT_CHECKIN_TIME', 'GUI_BTN_SAVE', 'GUI_LBL_CHECKIN_TIME', 'GUI_CHK_VERBOSE', 'GUI_CHK_AUTOSTART', 'GUI_CHK_AUTOSTART_BG', 'BS_AUTOCHECKBOX', 'BM_GETCHECK', 'BM_SETCHECK', 'BST_CHECKED', 'FVIRTKEY', 'FCONTROL', 'GUI_SEARCH_BAR_H', 'GUI_BTN_SQ', 'ES_NOHIDESEL', 'GUI_POPUP_PAD_X', 'GUI_POPUP_PAD_Y', 'GUI_HINT_CLASS', 'SWP_NOACTIVATE', 'SW_SHOWNA', 'WS_BORDER', 'SS_CENTER', 'SS_CENTERIMAGE', 'EM_GETSEL', 'EM_REPLACESEL', 'DEFAULT_CHARSET', 'MB_ICONINFORMATION', 'SPI_GETWORKAREA', 'SWP_NOSIZE', 'SWP_NOZORDER', 'ERROR_ALREADY_EXISTS', 'MUTEX_NAME', 'LOG_MARKER', 'CB_MSG', 'APP_MENU', 'WM_TASKBAR_CREATED', '_HOST_VERBOSE', 'RUN_KEY', 'RUN_VALUE', 'HKEY_CURRENT_USER', 'KEY_QUERY_VALUE', 'KEY_SET_VALUE', 'REG_SZ', 'ERROR_FILE_NOT_FOUND', 'WNDCLASSEXW', 'NOTIFYICONDATAW', 'MSG', 'ACCEL', 'NMHDR', 'TCITEMW', 'INITCOMMONCONTROLSEX', '_base', '_host_log', '_crlf', '_safe_decode', '_tray_hicon', '_ctl_text_w', '_center_window', '_single_instance']
