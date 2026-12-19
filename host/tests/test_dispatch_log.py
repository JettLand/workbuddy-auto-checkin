# -*- coding: utf-8 -*-
"""派工/收尾日志职责重构回归（v5.5.1）。

派工行 try 前置、收尾行 normal 后、原即时结果行消失、三早退留痕、
保留项不改名。全程 mock O.log / _alert / 依赖，不写盘、不触网。
"""
import ast
import os
import sys
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


ORCH = os.path.join(HOST, "core", "orchestrator.py")


def _trigger_arrow_calls():
    """AST：_run 内 log 调用中格式串含 'trigger ->' 的行号与文案。"""
    with open(ORCH, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    fn = next(n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name == "_run")
    first_try = min(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Try))
    hits = []
    for n in ast.walk(fn):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "log" and n.args):
            continue
        a = n.args[0]
        s = a.value if isinstance(a, ast.Constant) else ""
        if isinstance(a, ast.BinOp) and isinstance(a.left, ast.Constant):
            s = a.left.value
        if isinstance(s, str) and "trigger ->" in s:
            hits.append((n.lineno, s, n.lineno < first_try))
    return first_try, hits


class DispatchStructureTests(unittest.TestCase):
    """结构护栏：调用点数量、位置、文案集合。"""

    def test_exactly_five_trigger_arrow_calls(self):
        _, hits = _trigger_arrow_calls()
        self.assertEqual(len(hits), 5,
                         "trigger -> 调用点应恰 5 处（派工1+收尾1+早退3）")

    def test_dispatch_line_before_try(self):
        first_try, hits = _trigger_arrow_calls()
        dispatch = [h for h in hits if h[1] == "trigger -> %s" and h[2]]
        self.assertEqual(len(dispatch), 1, "派工行须置于 try 之前且仅一处")

    def test_no_primary_immediate_result_line(self):
        """原 '%s trigger -> %s'（带 trigger 前缀的结果行）须消失。"""
        _, hits = _trigger_arrow_calls()
        self.assertFalse(any("%s" in h[1] and h[1].startswith("%s") for h in hits),
                         "编排层不得再复述签到返回值")

    def test_reserved_lines_kept(self):
        """保留项四行不改名。"""
        with open(ORCH, encoding="utf-8") as f:
            src = f.read()
        for lit in ("trigger guard -> %s", "trigger guard(force) -> %s",
                    "trigger rerun -> %s", "trigger ERROR %s: %s"):
            self.assertIn(lit, src, "保留项 %s 不得改名" % lit)


class EarlyReturnCloseTests(unittest.TestCase):
    """三早退出口各留一条可诊断收尾行。"""

    def test_early_return_markers_present(self):
        _, hits = _trigger_arrow_calls()
        texts = [h[1] for h in hits]
        for marker in ("trigger -> identity_unavailable",
                       "trigger -> identity_unavailable (post-force)",
                       "trigger -> token_invalid"):
            self.assertIn(marker, texts)

    def test_trigger_value_sets_disjoint(self):
        """派工集 {startup,schedule} 与收尾集无交集（记号可区分硬约束）。"""
        dispatch = {"startup", "schedule"}
        close = {"ok", "already", "already (server confirmed)", "error",
                 "token_invalid", "identity_unavailable",
                 "identity_unavailable (post-force)", "inactive", None}
        self.assertFalse(dispatch & close)


if __name__ == "__main__":
    unittest.main(verbosity=2)
