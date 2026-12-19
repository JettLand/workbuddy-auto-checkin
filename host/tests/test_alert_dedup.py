# -*- coding: utf-8 -*-
"""告警连续失败收敛回归：进程内计数状态机 + verify 盲区 + 续签语义隔离。

全程打桩 _alert/log，不写真进程、不写盘、不触网；令牌不落盘。
"""
import os
import sys
import unittest
from unittest import mock
from types import SimpleNamespace

_FAKE_CTX = SimpleNamespace()

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


class ConsecFailStateTests(unittest.TestCase):
    """_note_outcome 状态机：阈值 3、成功清零记恢复、中性忽略、error 只计数。"""

    def setUp(self):
        from core import orchestrator as O
        self.O = O
        self._orig = (O._CONSEC_FAILS, O._FAIL_ALERTED)
        O._CONSEC_FAILS = 0
        O._FAIL_ALERTED = False
        p_alert = mock.patch.object(O, "_alert")
        p_log = mock.patch.object(O, "log")
        self.m_alert = p_alert.start()
        self.m_log = p_log.start()
        self.addCleanup(p_alert.stop)
        self.addCleanup(p_log.stop)

        def restore():
            O._CONSEC_FAILS, O._FAIL_ALERTED = self._orig
        self.addCleanup(restore)

    def _fail(self, code, text="失败"):
        return self.O._note_outcome(code, text, "consec test")

    def test_threshold_is_three(self):
        self.assertEqual(self.O._FAIL_ALERT_THRESHOLD, 3)

    def test_no_alert_on_first_failure(self):
        self._fail("token_invalid")
        self.m_alert.assert_not_called()

    def test_no_alert_on_second_failure(self):
        self._fail("token_invalid")
        self._fail("token_invalid")
        self.m_alert.assert_not_called()

    def test_alert_on_third_failure(self):
        for _ in range(2):
            self._fail("token_invalid")
        self._fail("token_invalid")
        self.m_alert.assert_called_once()
        self.assertEqual(self.m_alert.call_args[0][2], "consec test")

    def test_no_repeat_alert_on_fourth_failure(self):
        for _ in range(4):
            self._fail("token_invalid")
        self.m_alert.assert_called_once()

    def test_success_resets_and_logs_recovery(self):
        for _ in range(3):
            self._fail("token_invalid")
        self.m_alert.assert_called_once()
        self.O._note_outcome("ok")
        self.assertEqual(self.O._CONSEC_FAILS, 0)
        self.assertFalse(self.O._FAIL_ALERTED)
        self.assertTrue(any("recovered" in str(c) for c in self.m_log.call_args_list))

    def test_recount_after_reset(self):
        for _ in range(3):
            self._fail("token_invalid")
        self.O._note_outcome("ok")
        self.m_alert.reset_mock()
        for _ in range(3):
            self._fail("token_invalid")
        self.m_alert.assert_called_once()

    def test_neutral_not_counted(self):
        for code in ("inactive", None):
            self.O._note_outcome(code)
            self.assertEqual(self.O._CONSEC_FAILS, 0)
            self.m_alert.assert_not_called()

    def test_verify_missing_counted(self):
        for _ in range(2):
            self._fail("verify_missing")
        self.m_alert.assert_not_called()
        self._fail("verify_missing")
        self.m_alert.assert_called_once()

    def test_error_counted_without_alert(self):
        # error 无文案：network 弹窗由插件负责，编排层只计数（红线4）
        for _ in range(3):
            self.O._note_outcome("error")
        self.assertEqual(self.O._CONSEC_FAILS, 3)
        self.m_alert.assert_not_called()


class RunRouteTests(unittest.TestCase):
    """_run 出口：verify 失败登记 verify_missing、成功登记 ok；无直接弹窗。"""

    def setUp(self):
        from core import orchestrator as O
        self.O = O

        class Spec(object):
            hooks = {"ok": "verify_checkin"}

        self.pfn = mock.Mock(return_value="ok")
        self.verify = mock.Mock(return_value=False)
        graph = [{
            "spec": Spec(),
            "phase": "primary",
            "ticks": [(self.pfn, "checkin_enabled")],
            "hook_fns": {"verify_checkin": self.verify},
        }]
        self.patchers = [
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O.credential_store, "get_identity",
                              return_value=("t", "u", "d")),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O, "_plugins", mock.Mock(PLUGIN_GRAPH=graph)),
            mock.patch.object(O, "log"),
            mock.patch.object(O, "_alert"),
            mock.patch.object(O, "_note_outcome"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        for p in self.patchers:
            self.addCleanup(p.stop)
        self.m_note = self.mocks[-1]
        self.m_alert = self.mocks[-2]

    def _codes(self):
        return [c.args[0] for c in self.m_note.call_args_list]

    def test_run_verify_failure_routes_to_verify_missing(self):
        self.O._run(_FAKE_CTX, "test")
        self.assertIn("verify_missing", self._codes())
        self.assertNotIn("ok", self._codes())
        self.m_alert.assert_not_called()  # 无直接弹窗，全部经 _note_outcome

    def test_run_success_routes_to_ok(self):
        self.verify.return_value = True
        self.O._run(_FAKE_CTX, "test")
        self.assertIn("ok", self._codes())
        self.assertNotIn("verify_missing", self._codes())

    def test_verify_failure_logs_uncertain_trigger(self):
        """verify 缺卡：收尾行 trigger -> uncertain，不得 trigger -> ok。"""
        self.O._run(_FAKE_CTX, "test")
        msgs = [c.args[0] for c in self.mocks[4].call_args_list]
        self.assertIn("trigger -> uncertain", msgs)
        self.assertNotIn("trigger -> ok", msgs)

    def test_uncertain_not_in_success_codes(self):
        self.assertNotIn(self.O._UNCERTAIN, self.O._SUCCESS_CODES)
        self.assertNotIn(self.O._UNCERTAIN, self.O._NEUTRAL_CODES)


class RetryRouteTests(unittest.TestCase):
    """补跑成功必复核：hook 一次性分派不得绕过 verify_checkin。"""

    def _make(self, retry_result, verify_result):
        from core import orchestrator as O
        self.O = O

        class Spec(object):
            hooks = {"error": "_retry_network",
                     "ok": "verify_checkin",
                     "already (server confirmed)": "verify_checkin"}

        self.verify = mock.Mock(return_value=verify_result)
        # _retry_network 返回 (result, identity) 二元组；tuple 入参原样传，单值包装
        self.retry = mock.Mock(return_value=retry_result if isinstance(retry_result, tuple)
                               else (retry_result, ("t", "u", "d")))
        primary = mock.Mock(return_value="error")
        graph = [{
            "spec": Spec(),
            "phase": "primary",
            "ticks": [(primary, "checkin_enabled")],
            "hook_fns": {"_retry_network": self.retry,
                         "verify_checkin": self.verify},
        }]
        self.mock_log = mock.patch.object(O, "log").start()
        self.addCleanup(self.mock_log.stop)
        patchers = [
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O.credential_store, "get_identity",
                              return_value=("t", "u", "d")),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O, "_plugins", mock.Mock(PLUGIN_GRAPH=graph)),
            mock.patch.object(O, "_alert"),
            mock.patch.object(O, "_note_outcome"),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _triggers(self):
        return [c.args[0] for c in self.mock_log.call_args_list
                if c.args and "trigger ->" in c.args[0]]

    def test_retry_ok_verify_missing_marks_uncertain(self):
        """补跑返回 ok 但活动日历缺卡 → trigger -> uncertain，且已复核。"""
        self._make("ok", False)
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(self.verify.call_count, 1)
        self.assertIn("trigger -> uncertain", self._triggers())
        self.assertNotIn("trigger -> ok", self._triggers())

    def test_retry_ok_verify_ok_marks_ok(self):
        """补跑返回 ok 且复核通过 → trigger -> ok。"""
        self._make("ok", True)
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(self.verify.call_count, 1)
        self.assertIn("trigger -> ok", self._triggers())

    def test_retry_already_also_verifies(self):
        """补跑返回 already（裸码）也走复核（回退 ok hook 的 verify）。"""
        self._make("already", True)
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(self.verify.call_count, 1)
        self.assertIn("trigger -> already", self._triggers())

    def test_retry_error_no_verify(self):
        """补跑全失败返回 error → 不复核，收尾 trigger -> error。"""
        self._make("error", True)
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(self.verify.call_count, 0)
        self.assertIn("trigger -> error", self._triggers())


class RetrySecondDispatchTests(unittest.TestCase):
    """F1/F2：补跑结果码二次分派、401 force 单一复用、凭证随结果走。"""

    def _setup(self, retry_result, *, with_force=False, rerun="ok"):
        from core import orchestrator as O
        self.O = O
        main_id = ("m", "a", "in")
        retry_id = ("r", "e", "try")
        self.main_id, self.retry_id = main_id, retry_id

        hooks = {"error": "_retry_network", "ok": "verify_checkin",
                 "already": "verify_checkin"}
        guard_nodes = []
        if with_force:
            hooks["token_invalid"] = "__force_renew_and_rerun__"
            self.guard = mock.Mock(return_value="success")
            guard_nodes.append({
                "spec": type("S", (), {"hooks": {
                    "token_invalid": "__force_renew_and_rerun__"}})(),
                "phase": "guard", "ticks": [(self.guard, "renewal_enabled")],
                "hook_fns": {}})
        if with_force:
            self.primary = mock.Mock(side_effect=["error", rerun])
        else:
            self.primary = mock.Mock(return_value="error")
        self.verify = mock.Mock(return_value=True)
        self.retry = mock.Mock(return_value=(retry_result, retry_id))
        primary_node = {
            "spec": type("S", (), {"hooks": hooks})(),
            "phase": "primary", "ticks": [(self.primary, "checkin_enabled")],
            "hook_fns": {"_retry_network": self.retry,
                         "verify_checkin": self.verify}}

        patchers = [
            mock.patch.object(O, "log"),
            mock.patch.object(O, "_alert"),
            mock.patch.object(O, "_note_outcome"),
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O.credential_store, "get_identity",
                              side_effect=[main_id] + [retry_id] * 5),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O, "_plugins",
                              mock.Mock(PLUGIN_GRAPH=guard_nodes + [primary_node])),
        ]
        mocks = [p.start() for p in patchers]
        for p in patchers:
            self.addCleanup(p.stop)
        self.mock_log, _, self.mock_note = mocks[0], mocks[1], mocks[2]

    def _triggers(self):
        return [c.args[0] for c in self.mock_log.call_args_list
                if c.args and "trigger ->" in c.args[0]]

    def _force_calls(self):
        return [c for c in self.guard.call_args_list
                if c.kwargs.get("force") is True]

    def test_retry_token_invalid_reuses_force_and_reruns(self):
        """补跑带回 token_invalid → 走主链同一 force 换发重跑，只一次。"""
        self._setup("token_invalid", with_force=True, rerun="ok")
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(len(self._force_calls()), 1)   # force 仅一次
        self.assertTrue(any("trigger rerun" in (c.args[0] if c.args else "")
                            for c in self.mock_log.call_args_list))
        self.assertEqual(self.verify.call_count, 1)     # 重跑成功也复核
        self.assertIn("trigger -> ok", self._triggers())

    def test_retry_token_invalid_no_second_force(self):
        """force 重跑仍是 token_invalid 时不再 force（防互相递归）。"""
        self._setup("token_invalid", with_force=True, rerun="token_invalid")
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(len(self._force_calls()), 1)
        codes = [c.args[0] for c in self.mock_note.call_args_list]
        self.assertIn("token_invalid", codes)

    def test_retry_auth_failed_has_alert_text_and_count(self):
        """补跑带回 auth_failed → 同口径文案 + 计数（文案单一源）。"""
        self._setup("auth_failed")
        self.O._run(_FAKE_CTX, "test")
        codes = [c.args for c in self.mock_note.call_args_list]
        self.assertIn("auth_failed", [c[0] for c in codes])
        auth = next(c for c in codes if c[0] == "auth_failed")
        self.assertTrue(auth[1], "auth_failed 须带告警文案")  # 文案同源
        self.assertEqual(auth[2], "consec auth")
        self.assertEqual(self.verify.call_count, 0)

    def test_retry_ok_verify_uses_retry_identity(self):
        """F2：补跑成功复核用补跑那次的凭证，而非主链旧凭证。"""
        self._setup("ok")
        self.O._run(_FAKE_CTX, "test")
        self.assertEqual(self.verify.call_count, 1)
        self.assertEqual(self.verify.call_args[0][2], self.retry_id)


class RenewAlertUnchangedTests(unittest.TestCase):
    """续签告警去重语义原样保留，不纳入连续计数。"""

    def setUp(self):
        from core import orchestrator as O
        self.O = O
        self._orig = O._RENEW_FAILED_ALERTED
        O._RENEW_FAILED_ALERTED = False
        p = mock.patch.object(O, "_alert")
        self.m_alert = p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: setattr(O, "_RENEW_FAILED_ALERTED", self._orig))

    def test_renew_alert_dedup_per_process(self):
        self.O._renew_failed_alert()
        self.O._renew_failed_alert()
        self.m_alert.assert_called_once()

    def test_renew_flag_is_independent_bool(self):
        # 两个状态变量名字独立：改动续签 bool 不得连带连续失败态
        self.assertIsInstance(self.O._RENEW_FAILED_ALERTED, bool)
        before = (self.O._CONSEC_FAILS, self.O._FAIL_ALERTED)
        self.O._RENEW_FAILED_ALERTED = True
        self.assertEqual((self.O._CONSEC_FAILS, self.O._FAIL_ALERTED), before)


class IdentityFailureAlertTests(unittest.TestCase):
    """令牌读取失败：主路径/force 重取两处均弹窗、记日志、不碰结果收敛态。"""

    def setUp(self):
        from core import orchestrator as O
        self.O = O
        self._orig = (O._CONSEC_FAILS, O._FAIL_ALERTED)
        O._CONSEC_FAILS = 0
        O._FAIL_ALERTED = False
        O._RENEW_FAILED_ALERTED = False

        class Spec(object):
            hooks = {}

        self.spec = Spec
        # 主路径 identity 失败：graph 简单，guard/probe 为空
        self.graph_ok = []
        self.patchers = [
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O, "log"),
            mock.patch.object(O, "_alert"),
            mock.patch.object(O, "_note_outcome"),
        ]
        self.mocks = [p.start() for p in self.patchers]
        for p in self.patchers:
            self.addCleanup(p.stop)
        self.m_log, self.m_alert, self.m_note = self.mocks[2], self.mocks[3], self.mocks[4]

        def restore():
            O._CONSEC_FAILS, O._FAIL_ALERTED = self._orig
        self.addCleanup(restore)

    def _install_graph(self, graph, identity_side_effects):
        """identity_side_effects: 依次抛出的异常列表（主路径失败则只一次）。"""
        gm = mock.patch.object(self.O._plugins, "PLUGIN_GRAPH", graph, create=True)
        gm.start()
        self.addCleanup(gm.stop)
        im = mock.patch.object(
            self.O.credential_store, "get_identity", side_effect=identity_side_effects)
        im.start()
        self.addCleanup(im.stop)

    def test_primary_identity_failure_alerts_and_returns(self):
        self._install_graph([], [RuntimeError("取登录态失败")])
        self.O._run(_FAKE_CTX, "startup")
        self.m_alert.assert_called_once()
        self.assertEqual(self.m_alert.call_args[0][2], "identity failed")
        self.m_note.assert_not_called()  # 不走结果收敛
        self.assertEqual((self.O._CONSEC_FAILS, self.O._FAIL_ALERTED), (0, False))
        self.assertTrue(any("identity 读取失败" in str(c)
                            and c.kwargs.get("tag") == "cred"
                            for c in self.m_log.call_args_list))

    def test_identity_failure_does_not_touch_renew_flag(self):
        self._install_graph([], [RuntimeError("取登录态失败")])
        self.O._run(_FAKE_CTX, "startup")
        self.assertFalse(self.O._RENEW_FAILED_ALERTED)

    def test_force_reread_failure_alerts_too(self):
        """401 force 换发成功后重取令牌失败：同样弹窗并终止本轮。"""
        guard = mock.Mock(side_effect=lambda ctx, cfg, force=False: "success" if force else "skipped")
        pfn = mock.Mock(return_value="token_invalid")
        spec401 = type("Spec", (), {"hooks": {"token_invalid": "__force_renew_and_rerun__"}})
        graph = [
            {"spec": spec401(), "phase": "guard",
             "ticks": [(guard, "renewal_enabled")], "hook_fns": {}},
            {"spec": type("Spec", (), {"hooks": {}})(), "phase": "primary",
             "ticks": [(pfn, "checkin_enabled")], "hook_fns": {}},
        ]
        gm = mock.patch.object(self.O._plugins, "PLUGIN_GRAPH", graph, create=True)
        gm.start()
        self.addCleanup(gm.stop)
        im = mock.patch.object(
            self.O.credential_store, "get_identity",
            side_effect=[("t", "u", "d"), RuntimeError("重取失败")])
        im.start()
        self.addCleanup(im.stop)

        self.O._run(_FAKE_CTX, "startup")
        self.m_alert.assert_called_once()
        self.assertEqual(self.m_alert.call_args[0][2], "identity failed")
        self.assertTrue(any("identity 重取失败" in str(c)
                            and c.kwargs.get("tag") == "cred"
                            for c in self.m_log.call_args_list))
        self.assertEqual((self.O._CONSEC_FAILS, self.O._FAIL_ALERTED), (0, False))


if __name__ == "__main__":
    unittest.main()
