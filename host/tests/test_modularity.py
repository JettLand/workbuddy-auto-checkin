# -*- coding: utf-8 -*-
"""模块化标准机检套件（对应施工计划书 §9.1 M1–M8 + 行为三场景）。
stdlib unittest + ast，零第三方依赖。运行：python -m unittest discover -s host/tests -v
"""
import ast
import glob
import importlib
import json
import os
import re
import sys
import threading
import unittest

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

CORE_MODULES = ["logging", "notify", "http", "config", "schedule", "token",
                "plugin_helpers", "plugins", "orchestrator", "daemon"]
CREDENTIAL_MODULES = ["base", "crypto", "scan", "store"]
GUI_MODULES = ["state", "win32", "settings", "log_view", "search", "tray", "layout", "bootstrap"]
ALL_MODULES = (["core." + m for m in CORE_MODULES]
               + ["credential." + m for m in CREDENTIAL_MODULES]
               + ["gui." + m for m in GUI_MODULES])
COMPOSITION_ROOTS = {"core.daemon", "core.orchestrator", "gui.bootstrap", "gui.layout"}


def _path(mod):
    parts = mod.split(".")
    return os.path.join(HOST, parts[0], parts[1] + ".py")


def _tree(mod):
    with open(_path(mod), encoding="utf-8") as f:
        return ast.parse(f.read())


def _local_deps(mod):
    deps = set()
    for n in ast.walk(_tree(mod)):
        if isinstance(n, ast.ImportFrom):
            if n.level >= 1 and n.module:
                deps.add(mod.rsplit(".", 1)[0] + "." + n.module)
            elif n.level >= 1 and not n.module:
                # from . import base / crypto（分包内相对导入子模块）
                for a in n.names:
                    deps.add(mod.rsplit(".", 1)[0] + "." + a.name)
            elif n.module and ("core." in n.module or "gui." in n.module):
                deps.add(n.module)
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.startswith(("core.", "gui.")):
                    deps.add(a.name)
    return {d for d in deps if d in ALL_MODULES}


class TestModularity(unittest.TestCase):
    def test_m1_single_responsibility(self):
        """M1: 每模块有职责声明 docstring，且顶层函数 ≤ 20（防退化成新单体）。
        函数数不作单一职责的硬指标（log_view 的 EDIT 操作族内聚但函数多），
        职责边界以各模块 docstring + 计划书 §3 声明为准。"""
        for mod in ALL_MODULES:
            t = _tree(mod)
            self.assertIsNotNone(ast.get_docstring(t), "%s 缺职责 docstring" % mod)
            nfunc = sum(1 for n in t.body if isinstance(n, ast.FunctionDef))
            self.assertLessEqual(nfunc, 20, "%s 顶层函数 %d > 20" % (mod, nfunc))

    def test_m2_size(self):
        """M2: 模块 ≤ 400 行；单函数 ≤ 180 行。"""
        for mod in ALL_MODULES:
            with open(_path(mod), encoding="utf-8") as f:
                lines = len(f.read().splitlines())
            self.assertLessEqual(lines, 400, "%s %d 行 > 400" % (mod, lines))
            for n in _tree(mod).body:
                if isinstance(n, ast.FunctionDef):
                    flen = n.end_lineno - n.lineno + 1
                    self.assertLessEqual(flen, 180,
                                         "%s:%s %d 行 > 180" % (mod, n.name, flen))

    def test_m3_public_api(self):
        """M3: 每模块 __all__ 存在且非空。"""
        for mod in ALL_MODULES:
            t = _tree(mod)
            has = any(isinstance(n, ast.Assign)
                      and any(isinstance(x, ast.Name) and x.id == "__all__"
                              for x in n.targets) for n in t.body)
            self.assertTrue(has, "%s 缺 __all__" % mod)

    def test_m4_acyclic(self):
        """M4: 依赖图无环；core 不依赖 gui。"""
        seen, stack = set(), []

        def dfs(n):
            if n in stack:
                raise AssertionError("依赖环: " + "->".join(stack + [n]))
            if n in seen:
                return
            stack.append(n)
            for m in sorted(_local_deps(n)):
                dfs(m)
            stack.pop()
            seen.add(n)

        for mod in ALL_MODULES:
            dfs(mod)
        for mod in ALL_MODULES:
            if mod.startswith("core."):
                self.assertFalse(any(d.startswith("gui.") for d in _local_deps(mod)),
                                 "%s 反向依赖 gui" % mod)

    def test_m5_fanout(self):
        """M5: 普通模块扇出 ≤ 5；composition root ≤ 8。"""
        for mod in ALL_MODULES:
            cap = 8 if mod in COMPOSITION_ROOTS else 5
            n = len(_local_deps(mod))
            self.assertLessEqual(n, cap, "%s 扇出 %d > %d" % (mod, n, cap))

    def test_m6_independent_import(self):
        """M6: 每模块可独立导入无异常。"""
        for mod in ALL_MODULES:
            try:
                importlib.import_module(mod)
            except Exception as e:
                self.fail("%s 独立导入失败: %s: %s" % (mod, type(e).__name__, e))

    def test_m7_behavior_golden(self):
        """M7: 配置解析/时点/拓扑/路径派生行为等价。"""
        import core.config as C
        import core.plugins as P
        # 路径派生（config.json 已删除：CONFIG_FILE 不复存在，runtime 由 BASE 派生）
        self.assertEqual(C.BASE, HOST)
        self.assertFalse(hasattr(C, "CONFIG_FILE"), "CONFIG_FILE 应随 config.json 退役")
        self.assertEqual(C.RUNTIME_FILE, os.path.join(HOST, "state", "runtime.json"))
        # 配置解析：验证「DEFAULT_CONFIG → runtime.json」两层覆盖语义，
        # 不断言具体时点值（用户可改的运行时数据）。
        import json
        from defaults import DEFAULT_CONFIG
        self.assertFalse(os.path.exists(os.path.join(HOST, "config.json")),
                         "config.json 应已删除")
        runtime = {}
        if os.path.isfile(C.RUNTIME_FILE):
            with open(C.RUNTIME_FILE, encoding="utf-8-sig") as f:
                runtime = json.load(f)
        expected = dict(DEFAULT_CONFIG)
        expected.update(runtime)  # 运行时覆盖层最终优先
        cfg = C._read_cfg()
        self.assertEqual(cfg.get("checkin_time"), expected.get("checkin_time"))
        self.assertEqual(cfg.get("api_base"), expected.get("api_base"))
        # 时点无 1 秒漂移（显式传入固定时点，与用户配置无关）
        t = C.next_run_at({"checkin_time": "01:23"})
        self.assertEqual((t.hour, t.minute, t.second, t.microsecond), (1, 23, 0, 0))
        # 拓扑：6 tick / 5 插件（D6：从执行图摊平，PLUGINS 兼容视图已退役）
        P._init()
        self.assertFalse(hasattr(P, "PLUGINS"), "PLUGINS 兼容视图应退役（D6）")
        flat = [(fn, sw, node["role"], node["module"])
                for node in P.PLUGIN_GRAPH for fn, sw in node["ticks"]]
        roles = [r for _, _, r, _ in flat]
        self.assertEqual(roles, ["guard", "normal", "primary", "normal", "normal", "normal"])
        mods = []
        for _, _, _, m in flat:
            if m not in mods:
                mods.append(m)
        # field_probe 文件名前缀 02：guard 之后、写插件之前（probe 阶段先于所有写回参）
        self.assertEqual(mods, ["01_renewal.py", "02_field_probe.py", "03_checkin.py",
                                "04_growth.py", "05_buddy_box.py"])
        self.assertEqual(len(flat), 6)
        # 钩子来源（D8）：从执行图的 SPEC.hooks + node.hook_fns 取，非全局 getattr 探测
        checkin_node = next(n for n in P.PLUGIN_GRAPH if n["name"] == "checkin")
        self.assertEqual(checkin_node["spec"].hooks["ok"], "verify_checkin")
        self.assertEqual(checkin_node["spec"].hooks["error"], "_retry_network")
        self.assertTrue(callable(checkin_node["hook_fns"]["verify_checkin"]))
        self.assertTrue(callable(checkin_node["hook_fns"]["_retry_network"]))
        self.assertFalse(hasattr(P, "_VERIFY_FN") and P._VERIFY_FN,
                         "_VERIFY_FN 全局应退役（D8）")

    def test_m8_thin_entry(self):
        """M8: payload.py ≤ 40 行、tray_host.py ≤ 60 行（薄入口含 re-export 清单）。"""
        for name, cap in (("payload.py", 40), ("tray_host.py", 60)):
            with open(os.path.join(HOST, name), encoding="utf-8") as f:
                n = len(f.read().splitlines())
            self.assertLessEqual(n, cap, "%s %d 行 > %d" % (name, n, cap))

    def test_r5_settings_text_and_wake(self):
        """R5: 设置文案逐字 + cfg_wake 置位保留。"""
        with open(os.path.join(HOST, "gui", "settings.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('_state["cfg_wake"].set()', src)
        self.assertIn("设置已保存，即时生效", src)

    def test_r1_ticon_regex(self):
        """R1: TICON_B64 正则命中恰好 1 处。"""
        import re
        with open(os.path.join(HOST, "tray_host.py"), encoding="utf-8") as f:
            s = f.read()
        self.assertEqual(len(re.findall(r'TICON_B64\s*=\s*\(\s*"([^"]+)"', s)), 1)

    def test_r2_wndproc_four(self):
        """R2: 四个 @WNDPROC 回调分布在 gui 包。"""
        n = 0
        for m in GUI_MODULES:
            with open(_path("gui." + m), encoding="utf-8") as f:
                n += f.read().count("@WNDPROC")
        self.assertEqual(n, 4, "@WNDPROC 总数 %d != 4" % n)

    def test_r6_icon_injection_closure(self):
        """R6: 图标字节源注入链闭合，防 _tray_hicon 拆分回归 NameError。"""
        def _src(p):
            with open(p, encoding="utf-8") as f:
                return f.read()
        w32 = _src(_path("gui.win32"))
        entry = _src(os.path.join(HOST, "tray_host.py"))
        boot = _src(_path("gui.bootstrap"))
        # win32 自带 base64 与降级默认值；入口在导入 gui 包后注入真值
        self.assertIn("import base64", w32)
        self.assertIn("TICON_B64 = \"\"", w32)
        self.assertIn("_gui_win32.TICON_B64 = TICON_B64", entry)
        # 常量字面仍只在入口一处（build.py 正则源）
        import re
        self.assertEqual(len(re.findall(r'TICON_B64\s*=\s*\(\s*"([^"]+)"', entry)), 1)
        # 单实例失败分支：弹窗与拉起都在
        self.assertIn("_activate_existing()", boot)
        self.assertIn("MessageBoxW", boot)
        self.assertIn("def _activate_existing", w32)
        self.assertIn("SW_RESTORE", w32)

    def test_r7_stdlib_import_selfcontained(self):
        """R7: gui/core 模块用到的标准库名须本模块显式导入，防拆分回归。

        模块化前各模块同文件共享 import；拆分后 from .win32 import * 只带入
        win32 的 __all__ 符号（U/w/_base 等），不带标准库模块名。曾致
        tray._tray_register 用 ctypes、win32._tray_hicon 用 base64 抛 NameError。
        """
        stdlib = {"ctypes", "base64", "os", "sys", "time", "json", "re",
                  "threading", "subprocess", "hashlib", "datetime", "runpy"}
        for mod in ALL_MODULES:
            t = _tree(mod)
            imported = set()
            for n in ast.walk(t):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        imported.add(a.asname or a.name.split(".")[0])
                elif isinstance(n, ast.ImportFrom):
                    for a in n.names:
                        imported.add(a.asname or a.name)
            used = {n.id for n in ast.walk(t)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            missing = []
            for name in sorted(stdlib & used - imported):
                # 仅当以模块方式使用（name.attr）才算，避免局部变量同名误报
                is_module_use = any(
                    isinstance(n, ast.Attribute)
                    and isinstance(n.value, ast.Name) and n.value.id == name
                    for n in ast.walk(t))
                if is_module_use:
                    missing.append(name)
            self.assertFalse(missing,
                             "%s 用了标准库 %s 但未导入" % (mod, missing))

    def test_r8_single_windll_instance(self):
        """R8: WinDLL 实例只定义一次，防重建覆盖函数签名致 GUI 起不来。"""
        with open(_path("gui.win32"), encoding="utf-8") as f:
            w32 = f.read()
        for dll in ("user32", "shell32", "kernel32", "advapi32", "gdi32", "comctl32"):
            n = len(re.findall(r'ctypes\.WinDLL\(["\']%s["\']' % dll, w32))
            self.assertEqual(n, 1, "%s WinDLL %s 定义 %d 次" % (dll, dll, n))
        # 签名声明须在唯一 U 实例之后（用行号验证顺序）
        u_line = next(i for i, l in enumerate(w32.splitlines())
                      if 'ctypes.WinDLL("user32"' in l)
        sig_line = next(i for i, l in enumerate(w32.splitlines())
                        if "U.SendMessageW.argtypes" in l)
        self.assertLess(u_line, sig_line, "SendMessageW 签名须在 U 定义之后")

    def test_r9_cross_module_symbols_visible(self):
        """R9: 跨模块 _符号引用须在本模块可见（导入或声明注入点）。

        模块化前同文件共享名字；拆分后 _host_dbg/_search_proc/_show_tab/
        _layout/_state 等曾在消费模块缺失，运行到才抛 NameError。
        """
        defs = {}
        for mod in ALL_MODULES:
            names = set()
            for n in _tree(mod).body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef)):
                    names.add(n.name)
                elif isinstance(n, ast.Assign):
                    for tg in n.targets:
                        if isinstance(tg, ast.Name):
                            names.add(tg.id)
            defs[mod] = names
        allnames = set().union(*defs.values())
        for mod in ALL_MODULES:
            t = _tree(mod)
            imported = set()
            for n in ast.walk(t):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        imported.add(a.asname or a.name.split(".")[0])
                elif isinstance(n, ast.ImportFrom):
                    for a in n.names:
                        if a.name != "*":
                            imported.add(a.asname or a.name)
                    if any(a.name == "*" for a in n.names) and n.module:
                        tgt = n.module.split(".")[-1]
                        full = mod.rsplit(".", 1)[0] + "." + tgt
                        if full in defs:
                            imported |= defs[full]
                        with open(_path(full), encoding="utf-8") as f:
                            at = ast.parse(f.read())
                        for x in at.body:
                            if isinstance(x, ast.Assign) and any(
                                    isinstance(z, ast.Name) and z.id == "__all__"
                                    for z in x.targets):
                                try:
                                    imported |= set(ast.literal_eval(x.value))
                                except Exception:
                                    pass
            # 局部绑定（函数形参/局部赋值）不算跨模块符号或本地模块引用
            local_bound = set()
            for fn in ast.walk(t):
                if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    local_bound |= {a.arg for a in
                                    (list(fn.args.args) + list(fn.args.kwonlyargs))}
                    if fn.args.vararg:
                        local_bound.add(fn.args.vararg.arg)
                    if fn.args.kwarg:
                        local_bound.add(fn.args.kwarg.arg)
                if isinstance(fn, ast.Name) and isinstance(fn.ctx, ast.Store):
                    local_bound.add(fn.id)
            used = {n.id for n in ast.walk(t)
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
                    and n.id not in local_bound}
            missing = sorted(n for n in used
                             if n.startswith("_") and n not in defs[mod]
                             and n not in imported and n in allnames)
            self.assertFalse(missing,
                             "%s 引用跨模块符号 %s 但不可见" % (mod, missing))
            # 本地顶层 .py 模块（log_store/defaults/credential_store 等）须显式导入
            localmods = {"boot", "build", "defaults", "log_store", "payload",
                         "tray_host", "credential_store"}
            miss_mod = sorted((used & localmods) - imported)
            self.assertFalse(miss_mod,
                             "%s 使用本地模块 %s 但未导入" % (mod, miss_mod))

    def test_r10_star_import_constant_coverage(self):
        """R10: 星号导入带入的大写常量须在 win32.__all__ 且有定义。

        6 个 gui 模块靠 from .win32 import * 带入 WM_*/SW_*/BN_* 等常量；
        R7 只查标准库名、R9 只查 _ 前缀符号与本地模块，均不覆盖大写常量。
        常量改名或漏进 __all__ 时机检不报、运行期才炸，故补静态断言。
        """
        w32 = _tree("gui.win32")
        exported = set()
        for n in w32.body:
            if isinstance(n, ast.Assign):
                for tg in n.targets:
                    if isinstance(tg, ast.Name) and tg.id == "__all__":
                        try:
                            exported |= set(ast.literal_eval(n.value))
                        except Exception:
                            pass
        self.assertTrue(exported, "gui.win32.__all__ 不可静态解析")
        # hasattr 判据用运行时属性；import gui.win32 无 GUI 副作用（M6 已导入）
        import gui.win32 as _w32
        self.assertTrue(all(hasattr(_w32, x) for x in exported),
                        "gui.win32.__all__ 含未定义符号")
        for mod in GUI_MODULES:
            t = _tree("gui." + mod)
            if not any(isinstance(n, ast.ImportFrom) and n.module == "win32"
                       and any(a.name == "*" for a in n.names)
                       for n in ast.walk(t)):
                continue
            loads = {n.id for n in ast.walk(t)
                     if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
            bound = {n.id for n in ast.walk(t)
                     if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            bound |= {a.asname or a.name for n in ast.walk(t)
                      if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            caps = {x for x in loads if x.isupper() and x not in bound}
            not_exported = sorted(x for x in caps if x not in exported)
            self.assertFalse(not_exported,
                             "%s 用大写常量 %s 但不在 win32.__all__" % (mod, not_exported))
            undefined = sorted(x for x in caps if not hasattr(_w32, x))
            self.assertFalse(undefined,
                             "%s 用大写常量 %s 但 win32 无定义" % (mod, undefined))

    def test_r11_required_files_coverage(self):
        """R11: 启动前置清单须覆盖全部顶层本地依赖 + 三个分包真源完整。

        defaults.py 被 core/config、gui/bootstrap/layout/settings 四处 import，
        却不在 boot.py 前置检查的 required_files 内，缺文件时拖到 import 期才炸。
        """
        # config.json 已删除：入口/必需清单内联于 boot.py。禁止 import boot
        # （其顶层 runpy.run_path 会拉起整个程序），改用 AST 静态取值。
        with open(os.path.join(HOST, "boot.py"), encoding="utf-8") as f:
            boot_tree = ast.parse(f.read())
        boot_anchors = {}
        for node in boot_tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                    and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name in ("DEFAULT_ENTRY", "DEFAULT_REQUIRED"):
                    boot_anchors[name] = ast.literal_eval(node.value)
        req = set(boot_anchors["DEFAULT_REQUIRED"])
        self.assertEqual(boot_anchors["DEFAULT_ENTRY"], "tray_host.py")
        # 顶层被 from X import 的本地模块（defaults 被 core/config + gui 依赖）
        topdeps = {"payload.py", "credential_store.py", "log_store.py", "defaults.py"}
        self.assertTrue(topdeps <= req,
                        "required_files 漏顶层依赖: %s" % sorted(topdeps - req))
        # 分包存在且按各自真源列出对应 .py；不 import 任何模块（静态可判定）
        for pkg, declared in (("core", ["logging", "notify", "http", "config",
                                        "schedule", "token", "plugin_helpers",
                                        "plugins", "orchestrator", "daemon", "selftest"]),
                              ("credential", ["base", "crypto", "scan", "store"]),
                              ("gui", ["state", "win32", "settings", "log_view",
                                       "search", "tray", "layout", "bootstrap"])):
            d = os.path.join(HOST, pkg)
            self.assertTrue(os.path.isdir(d), "%s/ 目录缺失" % pkg)
            for m in declared:
                self.assertTrue(os.path.isfile(os.path.join(d, m + ".py")),
                                "%s/%s.py 缺失" % (pkg, m))
        pdir = os.path.join(HOST, "plugins")
        self.assertTrue(os.path.isdir(pdir), "plugins/ 目录缺失")
        pys = sorted(f for f in os.listdir(pdir) if f.endswith(".py"))
        self.assertEqual(pys, ["01_renewal.py", "02_field_probe.py", "03_checkin.py",
                               "04_growth.py", "05_buddy_box.py"],
                         "plugins/*.py 与 M7 已知插件集合不一致: %s" % pys)

    def test_r12_zero_multi_source(self):
        """R12（v4.0.0）：零多源防复发——退役符号不得在代码层复活。"""
        self.assertFalse(os.path.exists(os.path.join(HOST, "config.json")),
                         "config.json 不得复活")
        import core.config as C
        import core.plugins as P
        import gui.settings as S
        for sym in ("CONFIG_FILE",):
            self.assertFalse(hasattr(C, sym), "%s 应退役" % sym)
        for sym in ("_config_path", "_runtime_path"):
            self.assertFalse(hasattr(S, sym), "%s 应退役（D2）" % sym)
        for sym in ("PLUGINS", "_VERIFY_FN", "_RETRY_FN"):
            self.assertFalse(hasattr(P, sym), "%s 应退役（D6/D8）" % sym)
        import core.orchestrator as O
        for sym in ("_GUARD_SWITCH", "_PRIMARY_SWITCH"):
            self.assertFalse(hasattr(O, sym), "%s 应退役（D7）" % sym)
        # 四插件不得再用 META
        for f in sorted(glob.glob(os.path.join(HOST, "plugins", "*.py"))):
            with open(f, encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("\nMETA =", src, "%s 不得用 META（D4）" % f)
            self.assertIn("\nSPEC = PluginSpec(", src, "%s 须用 SPEC" % f)

    def test_r15_app_title_single_source(self):
        """R15：产品标题单一真源——defaults 为真值，boot 为唯一字面例外。"""
        import defaults
        self.assertEqual(defaults.APP_TITLE,
                         defaults.APP_NAME + " " + defaults.APP_VERSION)
        # 除 defaults（真源）与 boot（引导层结构性例外）外，源码零硬编码产品名
        def _src(p):
            with open(p, encoding="utf-8") as fh:
                return fh.read()
        for f in sorted(glob.glob(os.path.join(HOST, "**", "*.py"),
                                  recursive=True)):
            base = os.path.basename(f)
            if base in ("defaults.py", "boot.py") or "__pycache__" in f:
                continue
            if os.path.basename(os.path.dirname(f)) == "tests":
                continue  # 机检自身断言里含该字面量，属扫描器盲区
            self.assertNotIn("WorkBuddy 自动签到", _src(f),
                             "%s 仍有产品名硬编码，须从 defaults 读" % f)
        # boot 例外字面量须与 APP_NAME 一致（改名防漂移）
        self.assertIn('"' + defaults.APP_NAME + '"', _src(os.path.join(HOST, "boot.py")))
        # 窗口标题栏 / 托盘提示 / 重复拉窗三处须用 APP_TITLE（带版本号）
        for f, sym in (("gui/bootstrap.py", "APP_TITLE"),
                       ("gui/win32.py", "APP_TITLE")):
            self.assertIn(sym, _src(os.path.join(HOST, f)),
                          "%s 须引用 %s" % (f, sym))

    def test_r16_version_sync(self):
        """R16：版本号两处同步——defaults.APP_VERSION 为真源，README/CHANGELOG 单向比对。

        项目记忆不纳入同步、不硬编版本号（阁主裁定），故断言范围仅 README/CHANGELOG。
        """
        import defaults
        repo = os.path.dirname(HOST)
        ver = defaults.APP_VERSION
        self.assertRegex(ver, r"^v\d+\.\d+\.\d+$", "APP_VERSION 须为 vX.Y.Z")

        with open(os.path.join(repo, "README.md"), encoding="utf-8") as f:
            readme = f.read()
        m = re.search(r"^- 版本 \*\*(v\d+\.\d+\.\d+)\*\*", readme, re.M)
        self.assertIsNotNone(m, "README 缺 '- 版本 **vX.Y.Z**' 锚点行")
        self.assertEqual(m.group(1), ver,
                         "README 版本 %s != APP_VERSION %s" % (m.group(1), ver))

        with open(os.path.join(repo, "CHANGELOG.md"), encoding="utf-8") as f:
            changelog = f.read()
        m = re.search(r"^## (v\d+\.\d+\.\d+)", changelog, re.M)
        self.assertIsNotNone(m, "CHANGELOG 缺最新 '## vX.Y.Z' 标题")
        self.assertEqual(m.group(1), ver,
                         "CHANGELOG 最新版本 %s != APP_VERSION %s" % (m.group(1), ver))

    def test_r14_entry_import_symbols_exist(self):
        """R14（v4.0.0 冒烟回归）：薄入口从 gui/core import 的符号须真实存在。

        防 B1 删 gui.settings._config_path 后 tray_host 孤儿 import 未同步、
        冻结态 exe 启动即 ImportError 的盲区（机检此前只扫 gui/core 内部）。
        """
        for entry in ("tray_host.py", "payload.py"):
            with open(os.path.join(HOST, entry), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if not isinstance(node, ast.ImportFrom) or not node.module:
                    continue
                mod = node.module
                target = None
                if mod.startswith("gui."):
                    target = os.path.join(HOST, "gui", mod.split(".")[-1] + ".py")
                elif mod.startswith("core.") or mod in ("core",):
                    target = os.path.join(HOST, "core",
                                          mod.split(".")[-1] + ".py") if "." in mod else None
                if not target or not os.path.isfile(target):
                    continue
                with open(target, encoding="utf-8") as tf:
                    ttree = ast.parse(tf.read())
                defined = set()
                for n in ast.walk(ttree):
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                      ast.ClassDef)):
                        defined.add(n.name)
                    elif isinstance(n, ast.Assign):
                        for t in n.targets:
                            if isinstance(t, ast.Name):
                                defined.add(t.id)
                    elif isinstance(n, ast.ImportFrom):
                        # 薄入口 re-export：from .schedule import SCHEDULE 等也是有效导出
                        for a in n.names:
                            defined.add(a.asname or a.name)
                for alias in node.names:
                    self.assertIn(alias.name, defined,
                                  "%s 从 %s import %s 但目标未定义"
                                  % (entry, mod, alias.name))

    def test_r13_state_machine_golden(self):
        """R13（v4.0.0）：phase 状态机行为 golden + 能力校验负向。"""
        import core.plugins as P
        import core.orchestrator as O
        from core.plugin_spec import PluginSpec
        P._init()
        # 能力校验负向：requires 无产出
        bad = PluginSpec(name="bad", role="normal", ticks=("t",),
                         switches=("s",), requires=frozenset({"NOBODY"}))
        node = {"name": "bad", "role": "normal", "phase": "normal",
                "spec": bad, "ticks": [], "module": "bad.py",
                "order": 1, "depends_on": [], "hook_fns": {}}
        with self.assertRaises(ValueError):
            P._topo_order([node])
        # 状态机收集：phase 序列与 hooks 来源正确
        phase_ticks, guard_ticks, primary_tick, hooks = O._collect(P.PLUGIN_GRAPH)
        self.assertEqual([p for p in O._PHASE_ORDER],
                         ["guard", "probe", "identity", "primary", "settle", "normal"])
        self.assertIsNotNone(primary_tick)
        # probe 阶段先于所有写插件，且先于 builtin identity 落点
        probe_names = [n["name"] for n in P.PLUGIN_GRAPH if n["phase"] == "probe"]
        write_names = [n["name"] for n in P.PLUGIN_GRAPH if n["phase"] in ("primary", "normal")]
        self.assertEqual(probe_names, ["field_probe"])
        self.assertNotIn("field_probe", write_names)
        self.assertLess(O._PHASE_ORDER.index("probe"), O._PHASE_ORDER.index("primary"))
        self.assertEqual(hooks["token_invalid"][1], "builtin")
        self.assertEqual(hooks["ok"][0], "verify_checkin")
        self.assertEqual(hooks["error"][0], "_retry_network")

    def test_r17_no_dead_config_keys(self):
        """R17(v5 重构)：DEFAULT_CONFIG 不得含 config.json 删除后的死键。

        entry_script/required_files 全仓零消费，启动清单唯一真源在 boot.py。
        """
        import defaults
        self.assertNotIn("entry_script", defaults.DEFAULT_CONFIG)
        self.assertNotIn("required_files", defaults.DEFAULT_CONFIG)

    def test_v5_symbol_contract_and_dynamic_proxy(self):
        """v5 重构：薄入口符号契约 + 可变全局动态代理 + 工厂独立实例。"""
        import credential_store as w
        static = {"token_expiry", "get_identity", "read_refresh_token",
                  "write_renewed_session", "AUTH_FILE"}
        self.assertTrue(static <= set(dir(w)), "薄入口静态导出缺失: %s" % (static - set(dir(w))))
        self.assertTrue(hasattr(w, "_LAST_IDENTITY_SOURCE"), "可变全局代理缺失")
        # 动态代理读最新值（打桩真源，不写真实状态）
        from credential import base
        old = base._LAST_IDENTITY_SOURCE
        try:
            base._LAST_IDENTITY_SOURCE = "memory-jwt"
            self.assertEqual(w._LAST_IDENTITY_SOURCE, "memory-jwt")
        finally:
            base._LAST_IDENTITY_SOURCE = old
        # 登录态双路径仲裁：真源函数与文件名常量单一可发现（客户端仲裁复刻）
        self.assertTrue(callable(getattr(base, "_resolve_auth_file", None)),
                        "登录态仲裁真源缺失")
        self.assertEqual(getattr(base, "AUTH_BASENAME", None), "workbuddy-desktop.info")
        # 工厂每次返回独立去重表
        from core.plugin_helpers import make_note
        self.assertIsNot(make_note(), make_note(), "make_note 须返回独立闭包")

    def test_v5_ctx_injection_and_schedule_derivation(self):
        """v5 重构：注入符号集 + SCHEDULE 派生单一真源。"""
        from core.plugin_spec import make_ctx
        c = make_ctx()
        keys = ("_token_expiry_info", "_schedule_from_cfg", "next_run_at",
                "_alert", "new_client_token", "make_note")
        for k in keys:
            self.assertTrue(hasattr(c, k), "make_ctx 缺注入符号 %s" % k)
        from core.schedule import SCHEDULE, _parse_hhmm
        from defaults import DEFAULT_CONFIG
        self.assertEqual(SCHEDULE, [_parse_hhmm(DEFAULT_CONFIG["checkin_time"])])


if __name__ == "__main__":
    unittest.main()
