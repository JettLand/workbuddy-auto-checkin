# -*- coding: utf-8 -*-
"""分享版构筑器（直取源码真源）。

用法：
    python build.py              # 默认 all：sync -> patch -> cython -> nuitka -> verify
    python build.py sync        # 从主仓真源拉取白名单源码到产物目录 .work/（覆盖、幂等）
    python build.py patch       # 在 .work/ 上做静态化改造（精确锚点、失败即停）
    python build.py cython      # 编译 cython_src/*.pyx（无则跳过）
    python build.py nuitka      # 编译静态入口为 exe（依赖预检）
    python build.py verify      # 校验产物与无明文泄漏

设计要点：
    - 入库于源码库 share-build/，构筑产物仍落平级 checkin-secure-build/；
    - 真源＝源码库 host/，sync 只拉取编译必需白名单（排除 tests/field_probe/build/boot 等），
      写入产物目录 .work/ 中间态（非 git、每次清空），主仓源码零改动；
    - 原程序动态加载链 boot->tray_host->payload->plugins 经静态化改造为 import，
      供 Nuitka 静态可见；业务判据零改动。
    - 所有路径基准统一为 exe 所在目录（WB_SECURE_BASE 可覆盖，源码态自测用）。
    - 严格 fail-closed：任何锚点缺失/不唯一立即报错停止，绝不猜测或静默降级。
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

# 路径推导（动态，无硬编码绝对路径）：
#   ROOT = <repo>/share-build ; REPO = <repo> ; OUT = 工作区根
ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
OUT = os.path.dirname(REPO)
MAIN_HOST = os.path.join(REPO, "host")                       # 源码真源
PRODUCT = os.path.join(OUT, "checkin-secure-build")          # 产物目录
WORK = os.path.join(PRODUCT, ".work")                        # 中间态（非 git）
CY_SRC = os.path.join(PRODUCT, "cython_src")
BUILD = os.path.join(PRODUCT, "build")
DIST = os.path.join(PRODUCT, "dist")
MANIFEST = os.path.join(PRODUCT, "manifest.sha256")


def _die(msg):
    print("[FAIL] " + msg)
    raise SystemExit(1)


def _discover_plugins():
    """扫描 host/plugins/ 下 <数字>_<名>.py，按序号升序返回 [(order, modname, src)]。

    排除 <数字>_field_probe.py（临时诊断插件，不入分享版）；无 <数字>_ 结构
    的 .py 一律 fail-closed，避免静态 import 漏采。序号即主仓启动序，构筑器
    不硬编码任何插件名或序号——插件增删／改序时本文件零改动。
    """
    pdir = os.path.join(MAIN_HOST, "plugins")
    if not os.path.isdir(pdir):
        _die("主仓 plugins 目录不存在：" + pdir)
    found = []
    for fn in sorted(os.listdir(pdir)):
        if not fn.endswith(".py") or fn == "__init__.py":
            continue
        head, sep, tail = fn[:-3].partition("_")
        if not sep or not head.isdigit() or not tail:
            _die("插件文件名缺 <数字>_<名> 结构（无法静态定序）：" + fn)
        modname = tail
        if modname == "field_probe":          # 临时诊断插件，不入分享版
            continue
        found.append((int(head), modname, "plugins/" + fn))
    found.sort(key=lambda x: (x[0], x[1]))
    return found


_PLUGINS = _discover_plugins()               # [(order, modname, src_name)]，按序号升序
# 静态化②③的 new 串由发现结果拼接：插件增删／改序时构筑器零改动。
_STATIC_IMPORTS = "import " + ", ".join("plugins." + m for _, m, _ in _PLUGINS)
_STATIC_MOD_TUPLE = "(" + ", ".join("plugins." + m for _, m, _ in _PLUGINS) + ")"
_STATIC_ORDER_TUPLE = "(" + ", ".join(str(o) for o, _, _ in _PLUGINS) + ")"

# 精确编译白名单（分享版运行必需；plugins 段由 _discover_plugins 动态生成，开发/测试脚本排除）
PY_FILES = (
    # 顶层 5（boot.py 由 secure_boot 替代、build.py 为开发期工具，均不入）
    "tray_host.py", "payload.py", "log_store.py", "credential_store.py", "defaults.py",
    # core/ 13（含非空 __init__.py；notify/schedule/token/plugin_helpers/selftest 为分层后新增）
    "core/__init__.py", "core/config.py", "core/http.py", "core/logging.py",
    "core/notify.py", "core/schedule.py", "core/token.py", "core/plugin_helpers.py",
    "core/daemon.py", "core/orchestrator.py", "core/plugins.py", "core/plugin_spec.py",
    "core/selftest.py",
    # gui/ 9（含非空 __init__.py）
    "gui/__init__.py", "gui/state.py", "gui/win32.py", "gui/settings.py",
    "gui/log_view.py", "gui/search.py", "gui/tray.py", "gui/layout.py", "gui/bootstrap.py",
    # credential/ 5（四层单向无环包 + 非空 __init__.py，薄入口 credential_store 依赖）
    "credential/__init__.py", "credential/base.py", "credential/crypto.py",
    "credential/scan.py", "credential/store.py",
    # plugins/：动态发现（源码 plugins/*.py 排除 field_probe，按序号升序）
    *tuple(src for _, _, src in _PLUGINS),
)
PLUGIN_INIT = "__init__.py"


def _dst_name(name):
    """源名 -> 落盘名：plugins/<数字>_<名>.py 剥离数字前缀。

    静态 import 要求合法模块名（不能以数字开头），故落盘去前缀；主仓
    _order_from_filename 对落盘名取默认 0，靠 depends_on 链全序。
    """
    d, base = os.path.split(name)
    if d == "plugins" and "_" in base:
        head, tail = base.split("_", 1)
        if head.isdigit():
            return os.path.join(d, tail)
    return name


STATIC_MODULES = tuple(_dst_name(n) for n in PY_FILES)  # 落盘名，参与静态编译与 runpy 残留扫描
SECURE_ENTRY = "secure_boot.py"
EXE_NAME = "wb-checkin-bate"
# 图标源：复用原版 host exe 内的图标资源（与原程序视觉一致，不编译进产物）
ICON_EXE = os.path.join(MAIN_HOST, "wb-checkin-host.exe")

# secure_boot.py 全文：静态入口，替代 boot.py 的 runpy 动态加载与外置文件校验。
# 关键：先建 .work/ 根到 sys.path，使 core/gui/plugins 包可被静态 import 定位。
SECURE_BOOT_SRC = '''# -*- coding: utf-8 -*-
"""加密版静态入口：由 Nuitka 编译进 exe，静态 import 全部分发模块。

与原 boot.py 的区别：
    - 原 boot 用 runpy.run_path 动态加载 tray_host.py，并校验同目录外置 .py；
    - 本入口静态 import tray_host（Nuitka 可见），外置文件已不存在无需校验。
"""
import os
import sys

# 静态 import 前提：编译目录加入 sys.path，使 core/gui/plugins 包可被定位。
_BASE = (os.environ.get("WB_SECURE_BASE")
         or os.path.dirname(os.path.abspath(sys.argv[0])))
if _BASE not in sys.path:
    sys.path.insert(0, _BASE)

import tray_host


def main():
    tray_host.main()


if __name__ == "__main__":
    main()
'''

# patch 规则：(文件, old, new, 期望出现次数)。次数不符即 fail-closed。
# 只改加载方式与路径基准，业务逻辑（签到/激活/补登/兑换判据）零改动。
PATCH_RULES = (
    # 静态化①：gui/bootstrap._payload 的 runpy -> 静态 import payload + 三符号注入。
    # 托盘符号注入先在 payload globals 就位，payload 顶层转发循环即可转发到 core 模块。
    ("gui/bootstrap.py",
     'def _payload():\n'
     '    p = os.path.join(_base(), "payload.py")\n'
     '    if os.path.isfile(p):\n'
     '        runpy.run_path(p, run_name="__main__",\n'
     '                       init_globals={"_tray_notify": _notify,\n'
     '                                     "_tray_balloon": _balloon,\n'
     '                                     "_cfg_wake": _state["cfg_wake"]})',
     'def _payload():\n'
     '    # 静态化：import 取代 runpy；托盘三符号先注入 payload globals，\n'
     '    # 供 payload 顶层转发循环送往 core 消费模块（同 runpy init_globals 语义）。\n'
     '    import payload\n'
     '    payload._tray_notify = _notify\n'
     '    payload._tray_balloon = _balloon\n'
     '    payload._cfg_wake = _state["cfg_wake"]\n'
     '    payload.main()',
     1),
    # 静态化②：core/plugins 顶层 import 插件模块，使 Nuitka 静态可见（模块名动态发现）。
    # 治本补偿：动态版 runpy 用 init_globals 在插件模块体执行前注入底座符号；静态 import
    # 则在模块体执行时即需 make_note/new_client_token（growth/buddy_box 顶层 note=make_note()）。
    # 这里在 import 插件前把 ctx 工厂预热到 builtins（插件全局查找回退），import 完成由
    # 静态化③的 setattr 用同一 ctx 真源覆盖——等价动态语义，符号单一真源、零硬编码插件名。
    ("core/plugins.py",
     'from .plugin_spec import PluginSpec, effective_phase, make_ctx\n',
     'from .plugin_spec import PluginSpec, effective_phase, make_ctx\n'
     + 'import builtins as _static_blt\n'
     + 'for _ctx_k in ("make_note", "new_client_token"):\n'
     + '    if not hasattr(_static_blt, _ctx_k):\n'
     + '        setattr(_static_blt, _ctx_k, getattr(make_ctx(), _ctx_k))\n'
     + 'del _static_blt, _ctx_k\n'
     + _STATIC_IMPORTS + '  # 静态化：Nuitka 可见（动态发现 %d 插件，排除 field_probe）\n' % len(_PLUGINS),
     1),
    # 静态化③：_discover_plugins 遍历已导入模块对象，属性注入等价 init_globals。
    # 保留 SPEC(typed) 校验 / 重名检查 / depends_on 拓扑 / 能力校验 / hook 解析逐字不变。
    # 模块 tuple 与虚拟序号 tuple 均由 _PLUGINS 派生（序号＝主仓文件名前缀）。
    ("core/plugins.py",
     '    for fn in sorted(os.listdir(plugins_dir)):\n'
     '        if not fn.endswith(".py"):\n'
     '            continue\n'
     '        path = os.path.join(plugins_dir, fn)\n'
     '        try:\n'
     '            ns = runpy.run_path(path, init_globals=dict(injected))\n'
     '        except Exception as e:\n'
     '            log("plugin load ERROR %s: %s: %s" % (fn, type(e).__name__, e), tag="misc")\n'
     '            continue\n',
     '    # 静态化：遍历顶层已 import 的插件模块对象，属性注入等价 init_globals。\n'
     '    # 文件名前缀已从落盘剥离，这里按 import 顺序补虚拟前缀喂给 _order_from_filename。\n'
     '    for _idx, _mod in enumerate(' + _STATIC_MOD_TUPLE + '):\n'
     '        fn = "%d_%s.py" % (' + _STATIC_ORDER_TUPLE + '[_idx], _mod.__name__.rsplit(".", 1)[-1])\n'
     '        for _k, _v in injected.items():\n'
     '            setattr(_mod, _k, _v)\n'
     '        ns = vars(_mod)\n',
     1),
    # 静态化④：去 onefile 下必然失败的磁盘 plugins/ 检查（模块已编进 exe）。
    ("core/plugins.py",
     '    plugins_dir = os.path.join(_BASE, "plugins")\n'
     '    if not os.path.isdir(plugins_dir):\n'
     '        log("plugins dir missing: %s" % plugins_dir, tag="misc")\n'
     '        return []\n',
     '    plugins_dir = os.path.join(_BASE, "plugins")\n',
     1),
    # 路径基准①：log_store.py 由 __file__ 改 exe 目录（补 import sys）。
    ("log_store.py",
     'import datetime\nimport os\nimport time\n',
     'import datetime\nimport os\nimport sys\nimport time\n',
     1),
    ("log_store.py",
     '# 本模块恒为外置脚本（随 exe 同目录），__file__ 即真实路径：\n'
     '# 冻结态 runpy 加载外置脚本时其 __file__ 亦指向磁盘文件，无需 sys。\n'
     'BASE = os.path.dirname(os.path.abspath(__file__))',
     '# 静态化：编译后 __file__ 指向临时目录，改以 exe 所在目录为准。\n'
     'BASE = (os.environ.get("WB_SECURE_BASE")\n'
     '        or os.path.dirname(os.path.abspath(sys.argv[0])))',
     1),
    # 路径基准②：payload.py 的 BASE。
    ("payload.py",
     'BASE = os.path.dirname(os.path.abspath(__file__))\n'
     'sys.path.insert(0, BASE)',
     'BASE = (os.environ.get("WB_SECURE_BASE")\n'
     '        or os.path.dirname(os.path.abspath(sys.argv[0])))\n'
     'sys.path.insert(0, BASE)',
     1),
    # 路径基准③：core/config.py（补 import sys；datetime/time 已迁出，现头 2 行）。
    ("core/config.py",
     'import json\nimport os\n',
     'import json\nimport os\nimport sys\n',
     1),
    ("core/config.py",
     'BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))',
     '# 静态化：编译后 __file__ 指向临时目录，改以 exe 所在目录为准。\n'
     'BASE = (os.environ.get("WB_SECURE_BASE")\n'
     '        or os.path.dirname(os.path.abspath(sys.argv[0])))',
     1),
    # 路径基准④：core/plugins.py 的 _BASE。
    ("core/plugins.py",
     '_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))',
     '_BASE = (os.environ.get("WB_SECURE_BASE")\n'
     '         or os.path.dirname(os.path.abspath(sys.argv[0])))',
     1),
    # 路径基准⑤：gui/win32.py 的 _base()（Nuitka 不设 sys.frozen，走 __file__ 会指临时目录）。
    ("gui/win32.py",
     'def _base():\n'
     '    return os.path.dirname(os.path.abspath(\n'
     '        sys.executable if getattr(sys, "frozen", False) else __file__))',
     'def _base():\n'
     '    # 静态化：Nuitka 不设 sys.frozen，统一以 exe 所在目录为准。\n'
     '    return (os.environ.get("WB_SECURE_BASE")\n'
     '            or os.path.dirname(os.path.abspath(sys.argv[0])))',
     1),
    # 用户侧收敛：分享版剔除 host.log（GUI 诊断通道无任何消费者——日志面板只读 daemon.log）。
    # 保留 _host_log 符号（近 30 处 from .win32 import 依赖），仅掏空写入动作。
    ("gui/win32.py",
     'def _host_log(msg):\n'
     '    try:\n'
     '        log_store.append("host", msg)\n'
     '    except Exception:\n'
     '        pass\n',
     'def _host_log(msg):\n'
     '    # 分享版剔除 host.log：纯 GUI 诊断通道，无消费者（日志面板只读 daemon.log）。\n'
     '    pass\n',
     1),
    # 路径基准⑥：gui/settings.py 的 _autostart_cmd()（开机自启动命令）。
    # 原逻辑靠 sys.frozen 判冻结态：Nuitka 不设该标志→误走源码态分支，把
    # onefile 临时解释器 + 同目录 boot.py 写进注册表 Run 项（均不存在）。
    # 统一以 sys.argv[0]（原 exe 本体，与 _base/secure_boot 同源）为准，
    # 保留 --background 尾参语义；源码态主仓文件零改动。
    ("gui/settings.py",
     '    if getattr(sys, "frozen", False):\n'
     '        return \'"%s"%s\' % (sys.executable, tail)\n'
     '    return \'"%s" "%s"%s\' % (sys.executable,\n'
     '                            os.path.join(_base(), "boot.py"), tail)',
     '    # 静态化：Nuitka 不设 sys.frozen，sys.executable 指向 onefile 临时解释器，\n'
     '    # 二者皆不可用于开机启动项；统一以 sys.argv[0]（原 exe 本体）为准。\n'
     '    return \'"%s"%s\' % (os.path.abspath(sys.argv[0]), tail)',
     1),
)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# onefile 运行时基准禁用符号：Nuitka 不设 sys.frozen、sys.executable 指向
# 临时解压目录的 python.exe，凡依赖二者推导路径/命令的模块在分享版必失效。
# 静态化必须统一收敛到 sys.argv[0]；以下符号只允许出现在注释中。
_FORBIDDEN_RUNTIME_BASE = ("sys.executable", "sys.frozen", 'getattr(sys, "frozen"')


def _scan_runtime_base(text):
    """扫代码行（剔除 # 注释）里的 onefile 非法运行时基准，返回命中行列表。

    patch 规则自身的说明注释允许提及这些符号（说明为何要替换），故只扫
    去掉行尾注释后的代码部分；docstring 内若出现会被计入——当前参与编译
    模块无此情况，新增模块若引入即被护栏拦下（fail-closed 优于静默失效）。
    """
    hits = []
    for ln in text.splitlines():
        code = ln.split("#", 1)[0].strip()
        if not code:
            continue
        if any(tok in code for tok in _FORBIDDEN_RUNTIME_BASE):
            hits.append(ln.strip())
    return hits


def stage_sync():
    """从主仓真源拉取白名单源码到 .work/（覆盖、幂等），写 SHA256 清单。"""
    if not os.path.isdir(MAIN_HOST):
        _die("主仓 host 目录不存在：" + MAIN_HOST)
    # 每次清空中间态，避免旧架构残留（持久 src/ 已退役）。
    if os.path.isdir(WORK):
        shutil.rmtree(WORK)
    os.makedirs(WORK, exist_ok=True)
    lines = []
    for name in PY_FILES:
        src = os.path.join(MAIN_HOST, name)
        if not os.path.isfile(src):
            _die("主仓缺少源文件：" + src)
        landed = _dst_name(name)
        dst = os.path.join(WORK, landed)
        parent = os.path.dirname(dst)
        if parent:
            os.makedirs(parent, exist_ok=True)
        shutil.copyfile(src, dst)
        lines.append("%s  %s" % (_sha256(src), landed))
    # plugins 作为包：生成空 __init__.py 使顶层静态 import 被 Nuitka 发现。
    pkg_dir = os.path.join(WORK, "plugins")
    os.makedirs(pkg_dir, exist_ok=True)
    init = os.path.join(pkg_dir, PLUGIN_INIT)
    with open(init, "w", encoding="utf-8", newline="\n") as f:
        f.write("")
    lines.append("%s  %s" % (_sha256(init), "plugins/" + PLUGIN_INIT))
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("[sync] 已拉取 %d 个文件到 .work/，清单：%s" % (len(lines), MANIFEST))


def stage_patch():
    """在 .work/ 上做静态化改造；任何锚点缺失/次数不符即停。"""
    for name, old, new, expect in PATCH_RULES:
        path = os.path.join(WORK, name)
        if not os.path.isfile(path):
            _die("patch 目标缺失：" + path + "（先运行 sync）")
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        found = text.count(old)
        if found != expect:
            _die("patch 锚点异常 %s：期望 %d 处，实际 %d 处（源码结构已变？）"
                 % (name, expect, found))
        text = text.replace(old, new)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("[patch] %s：命中 %d 处已替换" % (name, found))
    entry = os.path.join(WORK, SECURE_ENTRY)
    with open(entry, "w", encoding="utf-8", newline="\n") as f:
        f.write(SECURE_BOOT_SRC)
    print("[patch] 已生成静态入口 " + entry)
    # fail-closed 复核：runpy 必须从参与编译的模块中清除。
    for name in STATIC_MODULES:
        path = os.path.join(WORK, name)
        with open(path, "r", encoding="utf-8") as f:
            live = [ln for ln in f.read().splitlines()
                    if ln.strip().startswith("runpy.run_path")]
        if live:
            _die("patch 后仍残留 runpy.run_path 调用：" + name)


def stage_cython():
    """可选：编译 cython_src/*.pyx 到 build/；无 .pyx 则跳过并说明。"""
    os.makedirs(BUILD, exist_ok=True)
    if not os.path.isdir(CY_SRC):
        print("[cython] 跳过：无 cython_src/ 目录（Cython 为可选增强）")
        return True
    pyx = [f for f in os.listdir(CY_SRC) if f.endswith(".pyx")]
    if not pyx:
        print("[cython] 跳过：cython_src/ 下无 .pyx 文件")
        return True
    if not _has_module("Cython"):
        _die("检测到 .pyx 但缺 Cython，请先安装：" + _pip_hint("Cython"))
    setup = os.path.join(CY_SRC, "setup.py")
    if not os.path.isfile(setup):
        _die("cython_src/ 下有 .pyx 但缺 setup.py（需人工提供 cythonize 构建脚本）")
    cmd = [sys.executable, setup, "build_ext", "--inplace"]
    print("[cython] 执行：" + " ".join(cmd))
    rc = subprocess.call(cmd, cwd=CY_SRC)
    if rc != 0:
        _die("Cython 编译失败，返回码 %d" % rc)
    for f in os.listdir(CY_SRC):
        if f.endswith((".pyd", ".so")):
            shutil.copyfile(os.path.join(CY_SRC, f), os.path.join(BUILD, f))
            print("[cython] 已归集扩展模块：" + f)
    return True


def _has_module(name):
    import importlib.util
    return importlib.util.find_spec(name) is not None


def _pip_hint(name):
    py = sys.executable
    return '"%s" -m pip install %s' % (py, name)


def stage_nuitka():
    """编译静态入口为 exe（依赖预检；缺依赖只给安装指引，不假装成功）。"""
    if not _has_module("nuitka"):
        print("[nuitka] 依赖缺失，未编译。安装命令：")
        print("  " + _pip_hint("nuitka"))
        print("安装后重跑：python build.py nuitka")
        return False
    os.makedirs(DIST, exist_ok=True)
    entry = os.path.join(WORK, SECURE_ENTRY)
    if not os.path.isfile(entry):
        _die("静态入口缺失：" + entry + "（先运行 patch）")
    if not os.path.isfile(ICON_EXE):
        _die("图标源缺失：" + ICON_EXE + "（分享版图标来自原版 host exe）")
    # Nuitka onefile 含 cryptography 时触发 onefile_dll_mode，中文路径下
    # getWindowsShortPathName 转换 def 文件失败导致 LNK1104；故输出到纯 ASCII
    # 临时目录编译，成功后拷回 DIST（图标/入口在中文路径无碍）。
    tmp_out = tempfile.mkdtemp(prefix="wb_nuitka_")
    cmd = [sys.executable, "-m", "nuitka", "--onefile", "--lto=no",
           "--assume-yes-for-downloads",
           "--windows-console-mode=disable",
           "--windows-icon-from-exe=" + ICON_EXE,
           "--output-dir=" + tmp_out,
           "--output-filename=" + EXE_NAME + ".exe",
           # wbcredential 顶层 from cryptography...import AESGCM；cryptography 含
           # 动态加载的 Rust 扩展，Nuitka 静态分析漏采，缺此旗标则运行时 import 失败。
           "--include-package=cryptography"]
    # 逃生口：部分安全软件（实测火绒）拦截 ccache 子进程写临时 .txt，
    # 令 C 编译阶段 Permission denied。设 WB_NUITKA_NO_CCACHE=1 关闭 ccache
    # 改用普通编译（慢但可过）；默认不设，保持常规加速行为。
    if os.environ.get("WB_NUITKA_NO_CCACHE") == "1":
        cmd.append("--disable-cache=ccache")
    if os.path.isdir(BUILD):
        for f in sorted(os.listdir(BUILD)):
            if f.endswith((".pyd", ".so")):
                cmd.append("--include-data-file=" + os.path.join(BUILD, f) + "=" + f)
    cmd.append(entry)
    print("[nuitka] 执行：" + " ".join(cmd))
    try:
        rc = subprocess.call(cmd, cwd=WORK)
        if rc != 0:
            _die("Nuitka 编译失败，返回码 %d" % rc)
        built = os.path.join(tmp_out, EXE_NAME + ".exe")
        if not os.path.isfile(built):
            _die("Nuitka 产物缺失：" + built)
        shutil.copyfile(built, os.path.join(DIST, EXE_NAME + ".exe"))
        print("[nuitka] 已回源产物：" + os.path.join(DIST, EXE_NAME + ".exe"))
    finally:
        shutil.rmtree(tmp_out, ignore_errors=True)
    print("[nuitka] 产物目录：" + DIST)
    return True


def stage_verify():
    """校验：.work/ 无 runpy 残留、dist/ 产物存在、产物目录无明文 .py。"""
    ok = True
    for name in STATIC_MODULES:
        path = os.path.join(WORK, name)
        if not os.path.isfile(path):
            print("[verify][FAIL] .work 缺文件：" + name)
            ok = False
            continue
        with open(path, "r", encoding="utf-8") as f:
            live = [ln for ln in f.read().splitlines()
                    if ln.strip().startswith("runpy.run_path")]
        if live:
            print("[verify][FAIL] .work 残留 runpy.run_path 调用：" + name)
            ok = False
        # onefile 运行时基准护栏：静态化后参与编译模块不得裸用 sys.executable /
        # sys.frozen（Nuitka 下分别指临时解释器、恒为 False，路径与命令必错）。
        # 治本点：防未来新增/回归模块再用这两个符号而漏 patch——fail-closed。
        with open(path, "r", encoding="utf-8") as f:
            bad = _scan_runtime_base(f.read())
        if bad:
            print("[verify][FAIL] %s 含 onefile 非法运行时基准：%s"
                  % (name, " | ".join(bad[:3])))
            ok = False
    if not os.path.isfile(os.path.join(WORK, SECURE_ENTRY)):
        print("[verify][FAIL] 缺静态入口 " + SECURE_ENTRY)
        ok = False
    pkg_init = os.path.join(WORK, "plugins", PLUGIN_INIT)
    if not os.path.isfile(pkg_init):
        print("[verify][FAIL] 缺插件包标记：plugins/" + PLUGIN_INIT)
        ok = False
    exe = os.path.join(DIST, EXE_NAME + ".exe")
    if not os.path.isfile(exe):
        print("[verify][WARN] 产物 exe 尚未生成（Nuitka 未运行或缺依赖）")
    else:
        leaks = [f for f in os.listdir(DIST) if f.endswith(".py")]
        if leaks:
            print("[verify][FAIL] dist 目录出现明文源码：" + ", ".join(leaks))
            ok = False
        else:
            print("[verify] exe 存在、dist 无明文 .py：" + exe)
    print("[verify] " + ("PASS" if ok else "FAIL"))
    return ok


def main():
    ap = argparse.ArgumentParser(description="分享版构筑器（直取源码真源）")
    ap.add_argument("stage", nargs="?", default="all",
                    choices=("all", "sync", "patch", "cython", "nuitka", "verify"))
    args = ap.parse_args()
    stages = ("sync", "patch", "cython", "nuitka", "verify") if args.stage == "all" else (args.stage,)
    for st in stages:
        print("\n===== stage: %s =====" % st)
        fn = getattr(sys.modules[__name__], "stage_" + st)
        result = fn()
        if result is False:
            print("[all] %s 返回 False，后续阶段仍需人工确认后继续。" % st)
            if st not in ("cython", "nuitka"):
                raise SystemExit(1)


if __name__ == "__main__":
    main()
