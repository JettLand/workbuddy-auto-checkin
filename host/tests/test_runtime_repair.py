# -*- coding: utf-8 -*-
"""runtime.json 损坏自愈重建回归（v5.5.2）。

六类判据：缺失静默 / 损坏备份+重建+告警 / 非 dict 结构损坏 / 重建失败降级 /
哨兵去重（进程内仅告警一次）/ 备份留存损坏现场。全程 mock，daemon.log 零污染。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)


class RuntimeRepairTests(unittest.TestCase):
    def setUp(self):
        from core import config
        self.config = config
        self.tmp = tempfile.mkdtemp(prefix="wb_repair_test_")
        self.runtime = os.path.join(self.tmp, "runtime.json")
        self.corrupt = self.runtime + ".corrupt"
        self._runtime_patch = mock.patch.object(config, "RUNTIME_FILE", self.runtime)
        self._runtime_patch.start()
        self._log_patch = mock.patch.object(config, "log")
        self.mock_log = self._log_patch.start()
        # config 顶层 from .notify import _alert 持有直接引用，须 patch config 模块的符号
        self._alert_patch = mock.patch.object(config, "_alert")
        self.mock_alert = self._alert_patch.start()
        # 每个用例独立：哨兵归零
        config._RUNTIME_CORRUPT_ALERTED = False

    def tearDown(self):
        self._alert_patch.stop()
        self._log_patch.stop()
        self._runtime_patch.stop()
        self.config._RUNTIME_CORRUPT_ALERTED = False
        for path in (self.runtime, self.corrupt):
            try:
                os.remove(path)
            except OSError:
                pass
        os.rmdir(self.tmp)

    def _put(self, text):
        with open(self.runtime, "w", encoding="utf-8") as f:
            f.write(text)

    def _read(self):
        env = dict(os.environ)
        env.pop("WB_CHECKIN_API_BASE", None)
        with mock.patch.dict(os.environ, env, clear=True):
            return self.config._read_cfg()

    def test_missing_is_silent_no_backup_no_alert(self):
        self.assertFalse(os.path.exists(self.runtime))
        cfg = self._read()
        self.assertIn("api_base", cfg)  # 种子兜底
        self.assertFalse(os.path.exists(self.corrupt))
        self.mock_alert.assert_not_called()
        self.mock_log.assert_not_called()

    def test_corrupt_triggers_backup_rebuild_and_alert(self):
        self._put("{ this is not valid json")
        cfg = self._read()
        self.assertIn("api_base", cfg)
        # 备份留存损坏现场（原文本逐字）
        with open(self.corrupt, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{ this is not valid json")
        # 重建为空 {}（种子在内存兜底）
        with open(self.runtime, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {})
        # 日志 + 弹窗各一次，tag=config
        self.mock_log.assert_called_once()
        self.assertEqual(self.mock_log.call_args[1]["tag"], "config")
        self.mock_alert.assert_called_once()
        self.assertEqual(self.mock_alert.call_args[0][2], "config")

    def test_non_dict_corrupt_also_heals(self):
        self._put("[1, 2, 3]")
        cfg = self._read()
        self.assertIn("api_base", cfg)
        self.assertTrue(os.path.exists(self.corrupt))
        with open(self.runtime, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {})
        self.mock_alert.assert_called_once()

    def test_rebuild_failure_falls_back_to_seed(self):
        self._put("{ bad")
        with mock.patch.object(self.config, "_save_config", return_value=False):
            cfg = self._read()
        self.assertIn("api_base", cfg)  # 种子兜底不抛异常
        self.assertTrue(os.path.exists(self.corrupt))  # 备份仍完成
        self.assertFalse(os.path.exists(self.runtime))  # 重建失败，runtime 未生成
        self.mock_log.assert_called_once()
        self.assertIn("种子", self.mock_log.call_args[0][0])
        self.mock_alert.assert_called_once()

    def test_sentinel_dedups_alert_across_repeated_reads(self):
        self.mock_alert.side_effect = lambda *a, **k: None
        for _ in range(3):
            self._put("{ bad")
            self._read()
        self.assertEqual(self.mock_alert.call_count, 1)

    def test_backup_missing_case_no_os_error_leak(self):
        """备份源已被移走（如并发读）时 os.replace 失败，仍不抛异常、照常告警。"""
        self._put("{ bad")
        with mock.patch.object(self.config.os, "replace", side_effect=OSError("gone")):
            cfg = self._read()
        self.assertIn("api_base", cfg)
        self.mock_log.assert_called_once()
        self.assertIn("备份失败", self.mock_log.call_args[0][0])
        self.mock_alert.assert_called_once()

    def test_valid_runtime_untouched(self):
        self._put('{"checkin_time": "07:30"}')
        cfg = self._read()
        self.assertEqual(cfg["checkin_time"], "07:30")
        self.assertFalse(os.path.exists(self.corrupt))
        self.mock_log.assert_not_called()
        self.mock_alert.assert_not_called()

    def test_rebuilt_empty_dict_not_treated_as_corrupt_again(self):
        """自愈幂等：重建的空 {} 是合法 dict，二次读取不得再次触发自愈循环。

        复位哨兵排除去重干扰——若 {} 被误判损坏，备份会被 os.replace 重写、告警重现。
        """
        self._put("{ bad")
        self.config._RUNTIME_CORRUPT_ALERTED = False
        self._read()
        with open(self.corrupt, encoding="utf-8") as f:
            backup_after_heal = f.read()
        self.mock_log.reset_mock()
        self.mock_alert.reset_mock()
        self.config._RUNTIME_CORRUPT_ALERTED = False  # 关键：排除一次性哨兵
        cfg = self._read()
        self.assertIn("api_base", cfg)
        self.mock_log.assert_not_called()
        self.mock_alert.assert_not_called()
        with open(self.runtime, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {})
        with open(self.corrupt, encoding="utf-8") as f:
            self.assertEqual(f.read(), backup_after_heal)  # 备份未被重写


if __name__ == "__main__":
    unittest.main(verbosity=2)
