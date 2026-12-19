# -*- coding: utf-8 -*-
"""阶段预算看门狗回归：正常轮不告警 / 各检查点超时 / 补跑豁免 / 红线位置。

纯 mock，零网络、零落盘；沿用 test_alert_dedup.RunRouteTests 的 graph 打桩。
"""
import ast
import os
import sys
import unittest
from unittest import mock
from types import SimpleNamespace

_FAKE_CTX = SimpleNamespace()

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)

ORCH = os.path.join(HOST, "core", "orchestrator.py")


class WatchdogTests(unittest.TestCase):
    def _make(self, mono_values, *, primary="ok", verify=True,
              retry=None, normal_ticks=2):
        from core import orchestrator as O
        self.O = O

        class Spec(object):
            hooks = {"ok": "verify_checkin", "error": "_retry_network"}

        self.guard = mock.Mock(return_value="success")
        self.probe = mock.Mock(return_value=None)
        self.primary = mock.Mock(return_value=primary)
        self.verify = mock.Mock(return_value=verify)
        self.retry = mock.Mock(return_value=(retry if retry is not None else "ok",
                                             ("t", "u", "d")))
        self.normal = [mock.Mock(return_value=None) for _ in range(normal_ticks)]

        ticks = [("guard", self.guard), ("probe", self.probe)]
        graph_nodes = [{
            "spec": Spec(),
            "phase": "primary",
            "ticks": [(self.primary, "checkin_enabled")],
            "hook_fns": {"verify_checkin": self.verify,
                         "_retry_network": self.retry},
        }]
        # guard/probe 用独立节点；normal 作为一个节点的多 tick
        graph = [
            {"spec": type("S", (), {"hooks": {}})(), "phase": "guard",
             "ticks": [(self.guard, "checkin_enabled")], "hook_fns": {}},
            {"spec": type("S", (), {"hooks": {}})(), "phase": "probe",
             "ticks": [(self.probe, "checkin_enabled")], "hook_fns": {}},
        ] + graph_nodes + [
            {"spec": type("S", (), {"hooks": {}})(), "phase": "normal",
             "ticks": [(f, "checkin_enabled") for f in self.normal],
             "hook_fns": {}},
        ]

        self.mock_log = mock.patch.object(O, "log").start()
        self.addCleanup(self.mock_log.stop)
        self.mock_alert = mock.patch.object(O, "_alert").start()
        self.addCleanup(self.mock_alert.stop)
        self.mock_note = mock.patch.object(O, "_note_outcome").start()
        self.addCleanup(self.mock_note.stop)
        patchers = [
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O.credential_store, "get_identity",
                              return_value=("t", "u", "d")),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O, "_plugins", mock.Mock(PLUGIN_GRAPH=graph)),
            mock.patch.object(O.time, "monotonic", side_effect=mono_values),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _has_watchdog_log(self):
        return any("watchdog" in (c.args[0] if c.args else "")
                   for c in self.mock_log.call_args_list)

    def test_normal_round_no_watchdog(self):
        """充裕预算：所有阶段跑完，无 watchdog 日志、无告警。"""
        self._make([0, 1, 2, 3, 4, 5, 6, 7, 8])
        self.O._run(_FAKE_CTX, "test")
        self.assertFalse(self._has_watchdog_log())
        self.mock_alert.assert_not_called()
        self.assertEqual(self.normal[0].call_count, 1)
        self.assertEqual(self.normal[1].call_count, 1)

    def test_guard_timeout_returns_early(self):
        """guard 后检查点超时：提前 return，probe/primary 不跑，告警一次。"""
        # monotonic: _t0=0, _watchdog_check(guard后)=1000 -> 超限
        self._make([0, 1000, 1001])
        self.O._run(_FAKE_CTX, "test")
        self.assertTrue(self._has_watchdog_log())
        self.assertEqual(self.mock_alert.call_count, 1)
        self.assertEqual(self.mock_alert.call_args[0][2], "watchdog")
        self.assertEqual(self.primary.call_count, 0)

    def test_probe_timeout_returns_early(self):
        """probe 后检查点超时：primary 不跑。"""
        # _t0=0, guard后=1(ok), probe后=1000(超限)
        self._make([0, 1, 1000, 1001])
        self.O._run(_FAKE_CTX, "test")
        self.assertTrue(self._has_watchdog_log())
        self.assertEqual(self.primary.call_count, 0)

    def test_normal_timeout_skips_remaining_ticks(self):
        """normal 阶段第一个 tick 前超时：跳过两个 normal tick，但主链已登记。"""
        # ok 路径 monotonic 调用序：起点=0, guard后=1, probe后=2,
        # normal第1个tick前=1000（超限）→ 两个 normal tick 都跳过
        self._make([0, 1, 2, 1000, 1001])
        self.O._run(_FAKE_CTX, "test")
        self.assertTrue(self._has_watchdog_log())
        self.assertEqual(self.normal[0].call_count, 0)
        self.assertEqual(self.normal[1].call_count, 0)
        # 签到主链已完成登记（红线 1）
        codes = [c.args[0] for c in self.mock_note.call_args_list]
        self.assertIn("ok", codes)

    def test_retry_wait_exempt_from_budget(self):
        """补跑近一天等待后重置起点：normal 不被误杀。"""
        # monotonic 调用序：起点=0, guard后=1, probe后=2, 补跑后重置=100000,
        # normal前=100001（相对重置起点仅 1s，不超限）
        self._make([0, 1, 2, 100000, 100001, 100002, 100003],
                   primary="error", retry="ok", verify=True)
        self.O._run(_FAKE_CTX, "test")
        self.assertFalse(self._has_watchdog_log())
        self.mock_alert.assert_not_called()
        self.assertEqual(self.normal[0].call_count, 1)

    def test_retry_error_registered_even_if_normal_times_out(self):
        """红线1回归：补跑返回 error 后即便 normal 超时，error 也已登记。

        审查发现 hook 前置检查点会在结果登记前提前 return 导致漏登，
        已移除该检查点；本测试守『任何路径不漏登记』。
        """
        # 起点=0, guard后=1, probe后=2, 补跑后重置=0, normal前=1000(超限)
        self._make([0, 1, 2, 0, 1000, 1001],
                   primary="error", retry="error", normal_ticks=1)
        self.O._run(_FAKE_CTX, "test")
        self.assertTrue(self._has_watchdog_log())
        codes = [c.args[0] for c in self.mock_note.call_args_list]
        self.assertIn("error", codes)
        self.assertEqual(self.normal[0].call_count, 0)

    def test_timeout_budget_is_single_constant(self):
        from core import orchestrator as O
        self.assertTrue(hasattr(O, "ROUND_BUDGET_S"))
        self.assertIsInstance(O.ROUND_BUDGET_S, int)


class WatchdogPlacementTests(unittest.TestCase):
    """AST 守红线：检查点位置 / 补跑重置 / 主链无检查点。"""

    def test_checkpoints_and_no_watchdog_in_main_chain(self):
        with open(ORCH, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        run = [n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "_run"][0]
        wc = sorted(n.lineno for n in ast.walk(run)
                    if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name)
                    and n.func.id == "_watchdog_check")
        # guard 后 / probe 后 / normal 内 = 3 处
        # 红线1：primary 结果分派与登记之间无检查点——hook 前置检查点已移除
        self.assertEqual(len(wc), 3)
        with open(ORCH, encoding="utf-8") as f:
            lines = f.read().splitlines()
        note_line = next(i + 1 for i, l in enumerate(lines)
                         if "if not verified_missing:" in l)
        # 前两个（guard/probe）在登记之前，最后一个（normal）在登记之后
        self.assertTrue(all(l < note_line for l in wc[:-1]))
        # normal 检查点须在结果登记之后（主链不被跳过）
        self.assertGreater(max(wc), note_line)

    def test_watchdog_is_module_level(self):
        with open(ORCH, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        defs = [n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == "_watchdog_check"]
        self.assertEqual(len(defs), 1)


if __name__ == "__main__":
    unittest.main()
