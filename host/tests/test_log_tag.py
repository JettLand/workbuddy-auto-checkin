# -*- coding: utf-8 -*-
"""日志标签结构护栏（常驻）：只守范式，不守具体归类值。

断言三件事：
1. 全部生产 log() 调用带显式 tag（防回退到推断式）；
2. _infer_tag / _TAG_RULES / _TAG_CONTAINS 符号不存在（防词表复活）；
3. logging.__all__ 非空且只含 log（守 M3 模块化机检）。

不绑定 §4 C4 的具体 tag 值——归类调整属调用点自治，不应触发快照改版。
"""
import ast
import os
import sys
import unittest

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)


def _production_py_files():
    for dp, ds, fs in os.walk(HOST):
        ds[:] = [d for d in ds if d not in ("tests", "__pycache__")]
        for fn in sorted(fs):
            if fn.endswith(".py"):
                yield os.path.join(dp, fn)


class LogTagStructureTests(unittest.TestCase):
    def test_all_log_calls_have_explicit_tag(self):
        missing = []
        for path in _production_py_files():
            rel = os.path.relpath(path, HOST).replace("\\", "/")
            if rel == "core/logging.py":
                continue  # log 定义本身不计
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for n in ast.walk(tree):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                        and n.func.id == "log"):
                    if not any(k.arg == "tag" for k in n.keywords):
                        missing.append("%s:%s" % (rel, n.lineno))
        self.assertEqual(missing, [], "缺显式 tag 的 log() 调用: %s" % missing)

    def test_no_duplicate_tag_binding(self):
        """tag 只能由关键字显式声明；位置+关键字双重绑定在必填签名下抛 TypeError。"""
        dup = []
        for path in _production_py_files():
            rel = os.path.relpath(path, HOST).replace("\\", "/")
            if rel == "core/logging.py":
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for n in ast.walk(tree):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                        and n.func.id == "log"):
                    if len(n.args) >= 2 and any(k.arg == "tag" for k in n.keywords):
                        dup.append("%s:%s" % (rel, n.lineno))
        self.assertEqual(dup, [], "tag 双重绑定的 log() 调用: %s" % dup)

    def test_retired_symbols_absent(self):
        for sym in ("_infer_tag", "_TAG_RULES", "_TAG_CONTAINS"):
            hits = []
            for path in _production_py_files():
                with open(path, encoding="utf-8") as f:
                    src = f.read()
                if sym in src:
                    hits.append(os.path.relpath(path, HOST))
            self.assertEqual(hits, [], "%s 残留于: %s" % (sym, hits))

    def test_logging_all_exports_only_log(self):
        path = os.path.join(HOST, "core", "logging.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        exported = None
        for n in tree.body:
            if isinstance(n, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets):
                exported = ast.literal_eval(n.value)
        self.assertEqual(exported, ["log"], "logging.__all__ 应为 ['log']，实为 %r" % exported)


if __name__ == "__main__":
    unittest.main()
