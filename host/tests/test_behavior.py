# -*- coding: utf-8 -*-
"""行为回归测试：纯函数 + 子进程，零第三方依赖、零网络、零真实凭据写入。"""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


class DoctorTests(unittest.TestCase):
    """doctor 自检：插件化发现/串行调度/契约 fail-soft/增删零改动。"""

    def test_01_doctor_runs_all_checks(self):
        p = subprocess.run([sys.executable, os.path.join(HOST, "doctor.py")],
                           capture_output=True, text=True, encoding="utf-8")
        out = p.stdout
        self.assertEqual(p.returncode, 0, out + p.stderr)
        self.assertIn("[doctor]", out)
        import defaults
        self.assertIn(defaults.APP_VERSION, out)
        self.assertGreaterEqual(out.count("[doctor]"), 6)

    def test_02_discover_sorted_and_add_remove(self):
        import doctor
        with tempfile.TemporaryDirectory() as d:
            def put(name, body):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(body)
            put("20_b.py", "def check(): return 'OK', 'b'\n")
            put("10_a.py", "def check(): return 'OK', 'a'\n")
            names = [n for n, _ in doctor.discover(d)]
            self.assertEqual(names, ["a", "b"])  # 数字前缀排序
            put("99_tmp.py", "def check(): return 'OK', 'tmp'\n")
            self.assertEqual(len(doctor.discover(d)), 3)
            os.remove(os.path.join(d, "99_tmp.py"))
            self.assertEqual(len(doctor.discover(d)), 2)

    def test_03_contract_fail_soft(self):
        import doctor
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "01_ok.py")
            bad = os.path.join(d, "02_bad.py")
            with open(good, "w", encoding="utf-8") as f:
                f.write("def check(): return 'OK', 'ok'\n")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("def check(): return 'NOPE', 'bad status'\n")
            self.assertEqual(doctor.run_check(good)[0], "OK")
            self.assertEqual(doctor.run_check(bad)[0], "ERROR")
            # 缺 check() 符号
            with open(bad, "w", encoding="utf-8") as f:
                f.write("x = 1\n")
            self.assertEqual(doctor.run_check(bad)[0], "ERROR")


class RespDataTests(unittest.TestCase):
    """_resp_data：JSON 解析容错。"""

    def setUp(self):
        from core.http import _resp_data
        self.f = _resp_data

    def test_json_valid(self):
        self.assertEqual(self.f('{"data":{"a":1}}'), {"a": 1})

    def test_missing_data(self):
        self.assertEqual(self.f('{"code":0}'), {})

    def test_invalid_json(self):
        self.assertEqual(self.f('not json'), {})

    def test_empty_body(self):
        self.assertEqual(self.f(''), {})


class HttpGetRetryTests(unittest.TestCase):
    """get 退避：仅网络错(code==0)重试；HTTP 错码与 200 立即返回。"""

    def setUp(self):
        import core.http as http
        self.http = http
        self.headers = {}
        self.kw = dict(url="http://x", token="t", uid="u", domain="d",
                       headers=self.headers)

    @staticmethod
    def _resp(code=200, body=b'{"data":{}}'):
        m = mock.MagicMock()
        m.__enter__ = mock.Mock(return_value=m)
        m.__exit__ = mock.Mock(return_value=False)
        m.getcode.return_value = code
        m.read.return_value = body
        return m

    def test_network_error_then_success(self):
        seq = [OSError("net"), OSError("net"), self._resp()]
        with mock.patch.object(self.http.urllib.request, "urlopen",
                               side_effect=seq) as u:
            with mock.patch.object(self.http.time, "sleep") as s:
                code, _ = self.http.get(retries=2, backoff=0.5, **self.kw)
        self.assertEqual(code, 200)
        self.assertEqual(u.call_count, 3)
        self.assertEqual(s.call_count, 2)

    def test_200_no_retry(self):
        with mock.patch.object(self.http.urllib.request, "urlopen",
                               return_value=self._resp()) as u:
            code, _ = self.http.get(retries=2, backoff=0.5, **self.kw)
        self.assertEqual(code, 200)
        self.assertEqual(u.call_count, 1)

    def test_401_no_retry(self):
        he = self.http.urllib.error.HTTPError(
            "http://x", 401, "Unauthorized", {}, io.BytesIO(b'{"e":1}'))
        with mock.patch.object(self.http.urllib.request, "urlopen",
                               side_effect=he) as u:
            code, _ = self.http.get(retries=2, backoff=0.5, **self.kw)
        self.assertEqual(code, 401)
        self.assertEqual(u.call_count, 1)

    def test_default_retries_zero(self):
        """默认 retries=0：网络错一次即返回 0（向后兼容）。"""
        with mock.patch.object(self.http.urllib.request, "urlopen",
                               side_effect=OSError("net")) as u:
            code, text = self.http.get(**self.kw)
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("ERR:"))
        self.assertEqual(u.call_count, 1)


class EnvOverrideTests(unittest.TestCase):
    """项目级 env 覆盖：子进程隔离验证 LOCALAPPDATA 覆盖派生 AUTH_FILE。"""

    def test_localappdata_override(self):
        code = ("import sys; sys.path.insert(0, %r); import wbcredential as w; "
                "print(w.AUTH_FILE)" % HOST)
        env = dict(os.environ, WB_CHECKIN_LOCALAPPDATA="Z:\\custom_local")
        p = subprocess.run([sys.executable, "-c", code],
                           capture_output=True, text=True, encoding="utf-8",
                           env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Z:\\custom_local", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
