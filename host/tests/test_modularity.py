# -*- coding: utf-8 -*-
"""模块化标准机检套件（对应施工计划书 §9.1 M1–M8 + 行为三场景）。
stdlib unittest + ast，零第三方依赖。运行：python -m unittest discover -s host/tests -v
"""
import ast
import glob
import importlib
import json
import os
import sys
import threading
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

CORE_MODULES = ["logging", "http", "config", "plugins", "orchestrator", "daemon"]
GUI_MODULES = ["state", "win32", "settings", "logview", "search", "tray", "layout", "bootstrap"]
ALL_MODULES = ["core." + m for m in CORE_MODULES] + ["gui." + m for m in GUI_MODULES]
COMPOSITION_ROOTS = {"core.daemon", "core.orchestrator", "gui.bootstrap", "gui.layout"}


def _path(mod):
    parts = mod.split(".")
    return os.path.join(HOST, parts[0], parts[1] + ".py")


def _tree(mod):
    return ast.parse(open(_path(mod), encoding="utf-8").read())


def _local_deps(mod):
    deps = set()
    for n in ast.walk(_tree(mod)):
        if isinstance(n, ast.ImportFrom):
            if n.level >= 1 and n.module:
                deps.add(mod.rsplit(".", 1)[0] + "." + n.module)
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
        函数数不作单一职责的硬指标（logview 的 EDIT 操作族内聚但函数多），
        职责边界以各模块 docstring + 计划书 §3 声明为准。"""
        for mod in ALL_MODULES:
            t = _tree(mod)
            self.assertIsNotNone(ast.get_docstring(t), "%s 缺职责 docstring" % mod)
            nfunc = sum(1 for n in t.body if isinstance(n, ast.FunctionDef))
            self.assertLessEqual(nfunc, 20, "%s 顶层函数 %d > 20" % (mod, nfunc))

    def test_m2_size(self):
        """M2: 模块 ≤ 400 行；单函数 ≤ 180 行。"""
        for mod in ALL_MODULES:
            lines = len(open(_path(mod), encoding="utf-8").read().splitlines())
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
        # 路径派生
        self.assertEqual(C.BASE, HOST)
        self.assertEqual(C.CONFIG_FILE, os.path.join(HOST, "config.json"))
        self.assertEqual(C.RUNTIME_FILE, os.path.join(HOST, "state", "runtime.json"))
        # 配置解析：验证「DEFAULT → config.json → runtime.json」三层覆盖语义，
        # 不断言具体时点值（用户可改的运行时数据）。
        import json
        from defaults import DEFAULT_CONFIG
        disk = json.load(open(C.CONFIG_FILE, encoding="utf-8-sig"))
        self.assertEqual(disk, DEFAULT_CONFIG)  # 静态双源一致
        runtime = {}
        if os.path.isfile(C.RUNTIME_FILE):
            runtime = json.load(open(C.RUNTIME_FILE, encoding="utf-8-sig"))
        expected = dict(DEFAULT_CONFIG)
        expected.update(disk)
        expected.update(runtime)  # 运行时覆盖层最终优先
        cfg = C._read_cfg()
        self.assertEqual(cfg.get("checkin_time"), expected.get("checkin_time"))
        self.assertEqual(cfg.get("api_base"), expected.get("api_base"))
        # 时点无 1 秒漂移（显式传入固定时点，与用户配置无关）
        t = C.next_run_at({"checkin_time": "01:23"})
        self.assertEqual((t.hour, t.minute, t.second, t.microsecond), (1, 23, 0, 0))
        # 拓扑：5 tick / 4 插件
        P._init()
        roles = [r for _, _, r, _ in P.PLUGINS]
        self.assertEqual(roles, ["guard", "primary", "normal", "normal", "normal"])
        mods = []
        for _, _, _, m in P.PLUGINS:
            if m not in mods:
                mods.append(m)
        self.assertEqual(mods, ["renewal.py", "checkin.py", "growth.py", "field_probe.py"])
        self.assertTrue(P._VERIFY_FN and P._RETRY_FN)

    def test_m8_thin_entry(self):
        """M8: payload.py ≤ 40 行、tray_host.py ≤ 60 行（薄入口含 re-export 清单）。"""
        for name, cap in (("payload.py", 40), ("tray_host.py", 60)):
            n = len(open(os.path.join(HOST, name), encoding="utf-8").read().splitlines())
            self.assertLessEqual(n, cap, "%s %d 行 > %d" % (name, n, cap))

    def test_r5_settings_text_and_wake(self):
        """R5: 设置文案逐字 + cfg_wake 置位保留。"""
        src = open(os.path.join(HOST, "gui", "settings.py"), encoding="utf-8").read()
        self.assertIn('_state["cfg_wake"].set()', src)
        self.assertIn("设置已保存，即时生效", src)

    def test_r1_ticon_regex(self):
        """R1: TICON_B64 正则命中恰好 1 处。"""
        import re
        s = open(os.path.join(HOST, "tray_host.py"), encoding="utf-8").read()
        self.assertEqual(len(re.findall(r'TICON_B64\s*=\s*\(\s*"([^"]+)"', s)), 1)

    def test_r2_wndproc_four(self):
        """R2: 四个 @WNDPROC 回调分布在 gui 包。"""
        n = sum(open(_path("gui." + m), encoding="utf-8").read().count("@WNDPROC")
                for m in GUI_MODULES)
        self.assertEqual(n, 4, "@WNDPROC 总数 %d != 4" % n)


if __name__ == "__main__":
    unittest.main()
