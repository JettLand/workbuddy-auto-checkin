# -*- coding: utf-8 -*-
"""端点覆盖逃生口回归：WB_CHECKIN_API_BASE 优先级链 / 种子只读 / 消费点零改。

全程临时文件 + mock 打桩，零网络、零真实凭据、不污染真机 runtime/logs。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


class ApiBaseOverrideTests(unittest.TestCase):
    """_read_cfg：环境变量 > runtime > 静态种子；种子恒只读。"""

    def setUp(self):
        from core import config
        from defaults import DEFAULT_CONFIG
        self.config = config
        self.seed_base = DEFAULT_CONFIG["api_base"]
        self.tmp = tempfile.mkdtemp(prefix="wb_ep_test_")
        self.runtime = os.path.join(self.tmp, "runtime.json")
        self._runtime_patch = mock.patch.object(config, "RUNTIME_FILE", self.runtime)
        self._runtime_patch.start()
        self._log_patch = mock.patch.object(config, "log")
        self.mock_log = self._log_patch.start()

    def tearDown(self):
        self._log_patch.stop()
        self._runtime_patch.stop()
        try:
            os.remove(self.runtime)
        except OSError:
            pass
        os.rmdir(self.tmp)

    def _write_runtime(self, data):
        with open(self.runtime, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def _read(self, env_base):
        env = dict(os.environ)
        env.pop("WB_CHECKIN_API_BASE", None)
        if env_base is not None:
            env["WB_CHECKIN_API_BASE"] = env_base
        with mock.patch.dict(os.environ, env, clear=True):
            return self.config._read_cfg()

    def test_env_only(self):
        cfg = self._read("https://newhost.example/v2")
        self.assertEqual(cfg["api_base"], "https://newhost.example/v2")

    def test_env_priority_over_runtime(self):
        self._write_runtime({"api_base": "https://runtime.example/v2"})
        cfg = self._read("https://env.example/v2")
        self.assertEqual(cfg["api_base"], "https://env.example/v2")

    def test_empty_env_falls_back_runtime(self):
        self._write_runtime({"api_base": "https://runtime.example/v2"})
        cfg = self._read("")
        self.assertEqual(cfg["api_base"], "https://runtime.example/v2")

    def test_no_env_falls_back_runtime(self):
        self._write_runtime({"api_base": "https://runtime.example/v2"})
        cfg = self._read(None)
        self.assertEqual(cfg["api_base"], "https://runtime.example/v2")

    def test_no_env_no_runtime_uses_seed(self):
        cfg = self._read(None)
        self.assertEqual(cfg["api_base"], self.seed_base)

    def test_seed_never_mutated(self):
        from defaults import DEFAULT_CONFIG
        self._read("https://env.example/v2")
        self.assertEqual(DEFAULT_CONFIG["api_base"], self.seed_base,
                         "静态种子不得被环境变量覆盖写回")

    def test_log_only_host_not_full_path(self):
        self._read("https://secret-host.example/v2/some/path")
        self.assertTrue(self.mock_log.called)
        msg = self.mock_log.call_args[0][0]
        self.assertEqual(msg, "api base -> secret-host.example")
        self.assertNotIn("/v2", msg)
        self.assertNotIn("some/path", msg)

    def test_no_log_when_env_absent(self):
        self._read(None)
        self.mock_log.assert_not_called()


class ConsumerZeroChangeTests(unittest.TestCase):
    """消费点零改：10 处 api_base 读法保持 cfg 派生，不硬编码。"""

    def test_consumer_count_is_ten(self):
        # 精确 10 处消费点（R5 取证真值），全部 cfg 派生，无 client 硬编码
        import glob
        consumers = []
        for path in glob.glob(os.path.join(HOST, "plugins", "*.py")):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    code = line.split("#", 1)[0]  # 剔除整行/行尾注释
                    if 'cfg["api_base"]' in code or 'cfg.get("api_base")' in code:
                        consumers.append(os.path.basename(path))
        self.assertEqual(len(consumers), 10,
                         "消费点应为 10 处（R5），实际 %d：%s" % (len(consumers), consumers))

    def test_no_hardcoded_api_base_assignment(self):
        import glob
        for path in glob.glob(os.path.join(HOST, "plugins", "*.py")):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    stripped = line.strip()
                    # 硬编码形态：api_base = "http..." 直接赋值，无 cfg 来源
                    if 'api_base = "http' in stripped or "api_base = 'http" in stripped:
                        self.fail("消费点硬编码端点：%s %s" % (os.path.basename(path), stripped))


if __name__ == '__main__':
    unittest.main()
