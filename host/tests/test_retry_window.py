# -*- coding: utf-8 -*-
"""补跑窗口回归：间隔序列 / 跨日终止 / 通知分级 / 让位判断退役。

纯 mock，零网络、零落盘；沿用 test_behavior 的 runpy + __globals__ 打桩范式。
"""
import ast
import datetime as _dt
import os
import runpy
import sys
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)

PLUGIN = os.path.join(HOST, "plugins", "03_checkin.py")


def _load_plugin():
    import importlib.util
    from core.plugin_spec import make_ctx
    spec = importlib.util.spec_from_file_location("_wb_test_03", PLUGIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return vars(mod), make_ctx()



class _FakeDateTime:
    """可控 now()：按给定时刻序列返回，耗尽则停在最后一刻。"""
    seq = []
    _i = 0

    @classmethod
    def now(cls):
        if cls._i < len(cls.seq):
            v = cls.seq[cls._i]
        else:
            v = cls.seq[-1] if cls.seq else _dt.datetime(2026, 1, 1)
        cls._i += 1
        return v


class RetryWindowTests(unittest.TestCase):
    def setUp(self):
        self.g, self.ctx = _load_plugin()
        self.emitted = []
        self.alerts = []
        self.balloons = []
        self.sleeps = []

        def rec(msg, tag=None):
            self.emitted.append((tag, msg))

        def alert(title, msg, tag):
            self.alerts.append((title, msg, tag))

        def balloon(title, msg):
            self.balloons.append((title, msg))

        def sleeper(sec):
            self.sleeps.append(sec)

        _FakeDateTime.seq = []
        _FakeDateTime._i = 0
        self.patchers = [
            mock.patch.object(self.ctx, "log", rec),
            mock.patch.object(self.ctx, "_alert", alert),
            mock.patch.object(self.ctx, "_tray_balloon", balloon),
            mock.patch.dict(self.g, {
                "time": mock.Mock(sleep=sleeper),
                "datetime": mock.Mock(datetime=_FakeDateTime,
                                      timedelta=_dt.timedelta),
                "credential_store": mock.Mock(
                    get_identity=mock.Mock(return_value=("t", "u", "d"))),
                "run_once": mock.Mock(return_value="error"),
            }),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    def _set_clock(self, *times):
        _FakeDateTime.seq = list(times)
        _FakeDateTime._i = 0

    def _fn(self):
        return self.g["_retry_network"]

    def test_interval_sequence_first_six_then_hourly(self):
        """前 6 次 10×attempt，第 7 次起固定 3600s；均不跨日故持续重试。"""
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(*[base] * 10)  # 每次 now 都在同一天，永不跨日
        # 第 8 次后返回 ok 收尾
        self.g["run_once"] = mock.Mock(side_effect=["error"] * 8 + ["ok"])
        result, _identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "ok")
        self.assertEqual(self.sleeps[:8],
                         [600, 1200, 1800, 2400, 3000, 3600, 3600, 3600])

    def test_cross_day_terminates_with_alert_once(self):
        """下一次等待跨过自然日 00:00 → 日志 + _alert 一次、不再 sleep。"""
        # attempt 1，wait 600s；now=23:55 → 23:55+600=次日 00:05 跨日
        self._set_clock(_dt.datetime(2026, 1, 1, 23, 55))
        result, identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "error")
        self.assertIsNone(identity)  # 跨日终止无有效凭证
        self.assertEqual(len(self.alerts), 1)
        self.assertEqual(self.alerts[0][2], "network")
        self.assertEqual(self.sleeps, [])
        self.assertTrue(any("crosses day boundary" in m for _, m in self.emitted))

    def test_mid_retry_balloon_not_alert(self):
        """中间重试：每次 log + _tray_balloon，_alert 全程零调用。"""
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(*[base] * 3)
        self.g["run_once"] = mock.Mock(side_effect=["error", "error", "ok"])
        result, _identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "ok")
        self.assertEqual(len(self.balloons), 3)
        self.assertEqual(self.alerts, [])
        self.assertTrue(all(t == "网络重试" for t, _ in self.balloons))

    def test_success_returns_immediately(self):
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(base)
        self.g["run_once"] = mock.Mock(return_value="ok")
        result, identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "ok")
        self.assertEqual(identity, ("t", "u", "d"))  # 返回本次实际用凭证
        self.assertEqual(len(self.sleeps), 1)
        self.assertEqual(self.g["run_once"].call_count, 1)

    def test_already_returns_immediately(self):
        """重试中 run_once 报 already → 补跑 return already（签到已到账）。"""
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(base)
        self.g["run_once"] = mock.Mock(return_value="already")
        result, identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "already")
        self.assertEqual(identity, ("t", "u", "d"))

    def test_token_invalid_passes_through_with_identity(self):
        """补跑中 run_once 报 token_invalid → 原样透传并带凭证（插件不吞码，交编排二次分派）。"""
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(base)
        self.g["run_once"] = mock.Mock(return_value="token_invalid")
        result, identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "token_invalid")
        self.assertEqual(identity, ("t", "u", "d"))

    def test_exception_continues_and_increments(self):
        """异常分支仍继续重试，且 attempt 自增（否则无界循环卡死）。"""
        base = _dt.datetime(2026, 1, 1, 0, 5)
        self._set_clock(*[base] * 4)
        self.g["run_once"] = mock.Mock(side_effect=[
            RuntimeError("boom"), RuntimeError("boom"), "ok"])
        result, _identity = self._fn()(self.ctx, {})
        self.assertEqual(result, "ok")
        # 前两次异常各等一次（600/1200）后第三次成功
        self.assertEqual(len(self.sleeps), 3)
        self.assertTrue(any("ERROR" in m for _, m in self.emitted))

    def test_no_next_run_at_yield(self):
        """让位判断已退役：即使 next_run_at 存在也不得被调用（AST 双证）。"""
        with open(PLUGIN, encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src)
        fn = [n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_retry_network"][0]
        calls = [n for n in ast.walk(fn)
                 if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "next_run_at"]
        self.assertEqual(calls, [])
        # 行为侧：_alert 恰 1 处（仅跨日终止）
        alerts = [n for n in ast.walk(fn)
                  if isinstance(n, ast.Call)
                  and isinstance(n.func, ast.Attribute)
                  and isinstance(n.func.value, ast.Name)
                  and n.func.value.id == "ctx" and n.func.attr == "_alert"]
        self.assertEqual(len(alerts), 1)

    def test_alert_text_has_no_hardcoded_count(self):
        """跨日文案不写死 6 次（原 % RETRY_MAX 会与新次数不符）。"""
        self._set_clock(_dt.datetime(2026, 1, 1, 23, 55))
        self._fn()(self.ctx, {})
        self.assertNotIn("6 次", self.alerts[0][1])


if __name__ == "__main__":
    unittest.main()
