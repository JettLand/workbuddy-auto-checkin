# -*- coding: utf-8 -*-
"""首启自检机检：用户三项分支、条件化输出、清单分组、单一真源、动态拉取、时序。

不污染生产 daemon.log：模块头置 STDOUT_ONLY，且 run_once 的 log/alert 全 mock。
"""
import ast
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOST)
sys.path.insert(0, HOST)

from core import selftest

USER_NAMES = ["credential", "token", "plugins"]
DEV_NAMES = ["version", "config", "log", "env"]
ALL_NAMES = USER_NAMES + DEV_NAMES


def _fake(results):
    """把 [(name, status, detail)] 变成 CHECKS 可注入的零参函数列表。"""
    return [(name, (lambda s=status, d=detail: (s, d))) for name, status, detail in results]


class OutputStrategyTests(unittest.TestCase):
    """条件化输出：全 OK 仅汇总、仅 WARN 不展开、有 FAIL 才列 FAIL 项细则。"""

    def _run_with(self, results):
        checks = _fake(results)
        with mock.patch.object(selftest, "USER_CHECKS", checks), \
             mock.patch.object(selftest, "log") as mlog, \
             mock.patch.object(selftest, "_alert") as malert:
            got = selftest.run_once()
        return got, mlog, malert

    def test_all_ok_single_summary_no_alert(self):
        got, mlog, malert = self._run_with([(n, "OK", "d") for n in USER_NAMES])
        self.assertEqual(len(mlog.call_args_list), 1)
        self.assertIn("done: 3 项自检通过", mlog.call_args_list[0].args[0])
        malert.assert_not_called()
        self.assertEqual(len(got), 3)

    def test_warn_only_no_detail_no_alert(self):
        results = [(n, "OK", "d") for n in USER_NAMES]
        results[1] = ("token", "WARN", "登录已过期")
        got, mlog, malert = self._run_with(results)
        self.assertEqual(len(mlog.call_args_list), 1)
        msg = mlog.call_args_list[0].args[0]
        self.assertIn("WARN 1", msg)
        self.assertNotIn("登录已过期", msg)  # WARN 不展开细则
        malert.assert_not_called()

    def test_fail_expands_only_failed_details_plus_summary(self):
        results = [(n, "OK", "d") for n in USER_NAMES]
        results[0] = ("credential", "FAIL", "登录信息异常")
        results[1] = ("token", "FAIL", "令牌异常")
        results[2] = ("plugins", "WARN", "模块未就绪")
        got, mlog, malert = self._run_with(results)
        msgs = [c.args[0] for c in mlog.call_args_list]
        self.assertEqual(len(msgs), 3)  # 2 FAIL 细则 + 1 汇总
        self.assertTrue(any("FAIL credential: 登录信息异常" in m for m in msgs))
        self.assertTrue(any("FAIL token: 令牌异常" in m for m in msgs))
        self.assertFalse(any("WARN plugins" in m for m in msgs))  # WARN 不展开
        self.assertTrue(any("FAIL 2" in m and "WARN 1" in m for m in msgs))
        malert.assert_called_once()
        self.assertIn("FAIL 2", malert.call_args.args[1])

    def test_tag_prefix_not_duplicated_in_msg(self):
        results = [(n, "FAIL" if i == 0 else "OK", "d") for i, n in enumerate(USER_NAMES)]
        _, mlog, _ = self._run_with(results)
        for c in mlog.call_args_list:
            self.assertFalse(c.args[0].startswith("[selftest]"),
                             "msg 不得自带 [selftest]，tag 由 log() 加")
            self.assertEqual(c.kwargs.get("tag"), "selftest")

    def test_exception_becomes_fail_not_raised(self):
        def boom():
            raise RuntimeError("kaboom")
        checks = [("credential", boom)] + _fake([(n, "OK", "d") for n in USER_NAMES[1:]])
        with mock.patch.object(selftest, "USER_CHECKS", checks), \
             mock.patch.object(selftest, "log") as mlog, \
             mock.patch.object(selftest, "_alert"):
            got = selftest.run_once()  # 不抛
        self.assertEqual(got[0][1], "FAIL")
        self.assertIn("kaboom", got[0][2])
        self.assertTrue(any("FAIL credential" in c.args[0] for c in mlog.call_args_list))


class CheckFunctionTests(unittest.TestCase):
    """检查项各自 OK/WARN/FAIL 分支 + 动态拉取（mock 真源后结果随之变化）。"""

    def test_version_ok_and_fail(self):
        with mock.patch.object(selftest, "APP_TITLE", "WorkBuddy 自动签到 v5.5.5"), \
             mock.patch.object(selftest, "APP_NAME", "WorkBuddy 自动签到"), \
             mock.patch.object(selftest, "APP_VERSION", "v5.5.5"):
            self.assertEqual(selftest._check_version()[0], "OK")
        with mock.patch.object(selftest, "APP_TITLE", "错标题"):
            self.assertEqual(selftest._check_version()[0], "FAIL")

    def test_config_dynamic_pull(self):
        with mock.patch("core.config.RUNTIME_FILE", os.path.join(HOST, "state", "runtime.json")):
            self.assertEqual(selftest._check_config()[0], "OK")
        with mock.patch("core.config.RUNTIME_FILE", os.path.join(tempfile.gettempdir(), "no_such_runtime.json")):
            self.assertEqual(selftest._check_config()[0], "WARN")

    def test_log_ok_and_warn(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch("log_store.LOG_DIR", d):
            self.assertEqual(selftest._check_log()[0], "OK")
        with mock.patch("log_store.LOG_DIR", os.path.join(tempfile.gettempdir(), "no_such_logs_xyz")):
            self.assertEqual(selftest._check_log()[0], "WARN")

    def test_token_branches(self):
        with mock.patch("core.config._read_cfg", return_value={}), \
             mock.patch("core.config._token_expiry_info", return_value=(None, None)):
            self.assertEqual(selftest._check_token()[0], "WARN")
        with mock.patch("core.config._read_cfg", return_value={}), \
             mock.patch("core.config._token_expiry_info", return_value=("2026-01-01", -1)):
            self.assertEqual(selftest._check_token()[0], "WARN")
        with mock.patch("core.config._read_cfg", return_value={}), \
             mock.patch("core.config._token_expiry_info", return_value=("2027-01-01", 30)):
            self.assertEqual(selftest._check_token()[0], "OK")

    def test_plugins_empty_and_filled(self):
        with mock.patch("core.plugins.PLUGIN_GRAPH", []):
            self.assertEqual(selftest._check_plugins()[0], "WARN")
        with mock.patch("core.plugins.PLUGIN_GRAPH", [1, 2]):
            self.assertEqual(selftest._check_plugins()[0], "OK")

    def test_credential_branches(self):
        tmp = tempfile.mkdtemp(prefix="wb_selftest_cred_")
        path = os.path.join(tmp, "auth.json")
        with mock.patch("credential_store.AUTH_FILE", path):
            self.assertEqual(selftest._check_credential()[0], "WARN")
            open(path, "w").close()
            self.assertEqual(selftest._check_credential()[0], "FAIL")
            with open(path, "w") as f:
                f.write("x")
            self.assertEqual(selftest._check_credential()[0], "OK")

    def test_env_branches(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(selftest._check_env()[0], "OK")
        with mock.patch.dict(os.environ, {"WB_CHECKIN_API_BASE": "http://x"}):
            s, d = selftest._check_env()
            self.assertEqual(s, "OK")
            self.assertIn("WB_CHECKIN_API_BASE", d)


class ContractTests(unittest.TestCase):
    """单一真源 / 清单分组 / 不阻断 / 首启时序 / 托盘通道。"""

    def test_user_checks_are_login_token_plugins_only(self):
        """用户侧只三项：身份 / 授权 / 功能组件，回答「能不能正常签到」。"""
        self.assertEqual([n for n, _ in selftest.USER_CHECKS], USER_NAMES)

    def test_dev_checks_not_in_user_output(self):
        """开发诊断四项不得进入 run_once 的用户输出集。"""
        self.assertEqual([n for n, _ in selftest.DEV_CHECKS], DEV_NAMES)
        self.assertFalse(set(DEV_NAMES) & {n for n, _ in selftest.USER_CHECKS})

    def test_checks_single_source_with_doctor(self):
        import doctor
        self.assertIs(doctor.CHECKS, selftest.CHECKS)
        self.assertEqual([n for n, _ in selftest.CHECKS], ALL_NAMES)
        self.assertEqual(selftest.CHECKS, selftest.USER_CHECKS + selftest.DEV_CHECKS)

    def test_daemon_order(self):
        with open(os.path.join(HOST, "core", "daemon.py"), encoding="utf-8") as f:
            t = ast.parse(f.read())
        fn = [n for n in t.body if isinstance(n, ast.FunctionDef) and n.name == "main"][0]
        src = ast.unparse(fn)
        self.assertLess(src.index("run_once()"), src.index("_run(ctx, 'startup')"))

    def test_tray_channel_before_payload_thread(self):
        with open(os.path.join(HOST, "gui", "bootstrap.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertLess(src.index("_tray_register()"), src.index("target=_payload"))

    def test_no_blocking_exit(self):
        """AST 判定：代码行不得调用 sys.exit；注释/文档提及不误伤。"""
        with open(os.path.join(HOST, "core", "selftest.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        calls = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)]
        self.assertFalse([c for c in calls if c.startswith("sys.exit")],
                         "selftest 不得阻断进程")


if __name__ == "__main__":
    unittest.main()
