import ctypes
import os
import runpy
import sys

# 冻结态取 exe 所在目录，源码态取本文件所在目录；全程运行时动态推导，
# 不写入任何固定路径，多文件整体搬迁或改名后仍能定位同目录外置文件。
BASE = os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__))

# 引导锚点唯一真源：入口与必需清单内联于 boot（config.json 已删除）。
# 业务层静态配置种子＝defaults.DEFAULT_CONFIG，与引导层职责分离。
DEFAULT_ENTRY = "tray_host.py"
DEFAULT_REQUIRED = ("payload.py", "credential_store.py", "log_store.py", "defaults.py")


def _fatal(msg):
    # noconsole 无控制台可写，诊断经系统弹窗呈现（用户关闭后进程退出）。
    ctypes.windll.user32.MessageBoxW(None, msg, "WorkBuddy 自动签到", 0x30)
    sys.exit(2)


def _safe_name(name):
    """仅接受同目录纯文件名，拒绝子路径与上级跳转。"""
    return (isinstance(name, str) and bool(name)
            and name == os.path.basename(name)
            and "/" not in name and "\\" not in name and ".." not in name)


# 引导层零新增 import——冻结 exe 严禁新增 import（既有 uuid 事故前科）。
# 入口与必需清单直接取内联常量，不再读任何外部配置文件。
entry = DEFAULT_ENTRY
required = DEFAULT_REQUIRED
if not _safe_name(entry):
    _fatal("启动失败：入口脚本名不合法：%r" % (entry,))
if not isinstance(required, (list, tuple)) or not all(
        _safe_name(n) for n in required):
    _fatal("启动失败：必需文件清单含非法文件名（须为同目录纯文件名）")

checks = list(dict.fromkeys([entry] + list(required)))
missing = [name for name in checks
           if not os.path.isfile(os.path.join(BASE, name))]
if missing:
    _fatal("启动失败：同目录缺少 " + "、".join(missing) + "\n\n"
           "请将程序本体与必需脚本放在同一目录；"
           "该目录可任意改名或搬迁。\n\n当前程序目录：" + BASE)

runpy.run_path(os.path.join(BASE, entry), run_name="__main__")
