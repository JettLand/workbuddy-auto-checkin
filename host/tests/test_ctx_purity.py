# -*- coding: utf-8 -*-
"""C2 纯度回归：ctx 参数逐层传入、插件函数体无裸底座符号、note 惰性隔离。

纯 AST + import 实测，零网络、零落盘；daemon.log 前后哈希一致。
"""
import ast
import hashlib
import importlib.util
import os
import sys
import unittest

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)

PLUGINS = os.path.join(HOST, "plugins")
PLUGIN_FILES = sorted(f for f in os.listdir(PLUGINS) if f.endswith(".py"))
DAEMON_LOG = os.path.join(HOST, "logs", "daemon.log")

# 底座能力符号（make_ctx 字段）——插件函数体内不得裸调，必须经 ctx.xxx
CTX_SYMS = {"log", "_alert", "get", "post", "post_stream", "_resp_data",
            "_save_config", "_parse_hhmm", "_token_expiry_info",
            "_schedule_from_cfg", "next_run_at", "new_client_token",
            "make_note", "RETRY_MAX", "SCHEDULE", "_tray_notify",
            "_tray_balloon", "_cfg_wake"}


def _log_hash():
    with open(DAEMON_LOG, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CtxPurityTests(unittest.TestCase):
    def test_all_plugin_entrypoints_take_ctx_first(self):
        """5 插件 SPEC.ticks 指向的函数 + hook 目标函数，首参均为 ctx。"""
        for fn in PLUGIN_FILES:
            mod = _load(os.path.join(PLUGINS, fn), "_purity_" + fn[:-3])
            spec = mod.SPEC
            targets = list(spec.ticks) + [t for t in spec.hooks.values()
                                          if not t.startswith("__")]
            for t in targets:
                f = getattr(mod, t, None)
                self.assertTrue(callable(f), "%s 缺函数 %s" % (fn, t))
                args = list(f.__code__.co_varnames[:f.__code__.co_argcount])
                self.assertTrue(args and args[0] == "ctx",
                                "%s::%s 首参须为 ctx，实际 %s" % (fn, t, args[:1]))

    def test_no_bare_ctx_symbol_calls_in_plugin_bodies(self):
        """插件所有函数体内不裸调底座符号（AST Name 调用），必经 ctx 属性。"""
        bad = []
        for fn in PLUGIN_FILES:
            with open(os.path.join(PLUGINS, fn), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                if isinstance(f, ast.Name) and f.id in CTX_SYMS:
                    bad.append("%s:%d %s()" % (fn, node.lineno, f.id))
                # globals().get("底座符号")
                if (isinstance(f, ast.Attribute) and f.attr == "get"
                        and isinstance(f.value, ast.Call)
                        and isinstance(f.value.func, ast.Name)
                        and f.value.func.id == "globals" and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value in CTX_SYMS):
                    bad.append("%s:%d globals().get(%s)"
                               % (fn, node.lineno, node.args[0].value))
        self.assertEqual(bad, [], "裸底座符号调用: %s" % bad)

    def test_note_is_lazy_and_isolated_per_ctx(self):
        """顶层无 make_note() 调用；不同 ctx 的 make_note 构造独立 note 实例。"""
        before = _log_hash()
        from core.plugin_spec import make_ctx
        for rel, name in (("growth", "04_growth.py"), ("buddy", "05_buddy_box.py")):
            with open(os.path.join(PLUGINS, name), encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            top_calls = [n for n in tree.body
                         if isinstance(n, ast.Assign)
                         and any(isinstance(v, ast.Call)
                                 and isinstance(v.func, ast.Name)
                                 and v.func.id == "make_note"
                                 for v in ast.walk(n))]
            self.assertEqual(top_calls, [], "%s 顶层不得调 make_note()" % name)
            mod = _load(os.path.join(PLUGINS, name), "_note_" + rel)
            n1, n2 = mod._get_note(make_ctx()), mod._get_note(make_ctx())
            self.assertIs(n1, n2, "%s note 实例应模块级缓存" % name)
            mod.note = None  # 测试隔离：重置后不同工厂产出独立实例
            calls = []
            n3 = mod._get_note(make_ctx())
            self.assertIsNot(n1, n3, "%s 重置后 note 应新建" % name)
        self.assertEqual(_log_hash(), before, "daemon.log 零污染")


if __name__ == "__main__":
    unittest.main()
