# -*- coding: utf-8 -*-
"""告警连续失败收敛回归：进程内计数状态机 + verify 盲区 + 续签语义隔离。

全程打桩 _alert/log，不写真进程、不写盘、不触网；令牌不落盘。
"""
import os
import sys
import unittest
from unittest import mock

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
        self.O._run("test")
        self.assertIn("verify_missing", self._codes())
        self.assertNotIn("ok", self._codes())
        self.m_alert.assert_not_called()  # 无直接弹窗，全部经 _note_outcome

    def test_run_success_routes_to_ok(self):
        self.verify.return_value = True
        self.O._run("test")
        self.assertIn("ok", self._codes())
        self.assertNotIn("verify_missing", self._codes())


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


if __name__ == "__main__":
    unittest.main()
