# -*- coding: utf-8 -*-
"""行为回归测试：纯函数 + 子进程，零第三方依赖、零网络、零真实凭据写入。"""
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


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
        code = ("import sys; sys.path.insert(0, %r); import credential_store as w; "
                "print(w.AUTH_FILE)" % HOST)
        env = dict(os.environ, WB_CHECKIN_LOCALAPPDATA="Z:\\custom_local")
        p = subprocess.run([sys.executable, "-c", code],
                           capture_output=True, text=True, encoding="utf-8",
                           env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Z:\\custom_local", p.stdout)


class PluginHelperByteEquivTests(unittest.TestCase):
    """v5 重构：helper 归一后 token 字节等价、note 去重行为等价。"""

    def test_token_bytes_equal_old_04_and_05(self):
        import core.plugin_helpers as ph
        fake = bytes(range(16))

        def old_token(prefix):
            b = bytearray(fake)
            b[6] = (b[6] & 0x0F) | 0x40
            b[8] = (b[8] & 0x3F) | 0x80
            h = b.hex()
            return prefix + "%s-%s-%s-%s-%s" % (
                h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])

        with mock.patch.object(ph.os, "urandom", return_value=fake):
            new = ph.new_client_token()
        self.assertEqual(new, old_token(""))          # 04 原：无前缀
        self.assertEqual("u-" + new, old_token("u-"))  # 05 原：自带 u-

    def test_note_dedup_and_independence(self):
        import core.plugin_helpers as ph

        class FixedDate:
            @staticmethod
            def isoformat():
                return "2026-12-16"

        emitted = []
        with mock.patch.object(ph.datetime, "date") as d:
            d.today.return_value = FixedDate()
            with mock.patch.object(ph, "log",
                                   side_effect=lambda m, tag=None: emitted.append((tag, m))):
                n1 = ph.make_note()
                n2 = ph.make_note()
                n1("buddy", "s", "d", True)
                n1("buddy", "s", "d", True)   # 重复去重
                n2("buddy", "s", "d", True)   # 独立表再记
                n1("makeup", "s", "x", False)
                n1("makeup", "s", "y", False)  # by_detail=False 按 (tag,state) 去重
        self.assertEqual(emitted, [
            ("buddy", "s (d)"), ("buddy", "s (d)"),
            ("makeup", "s (x)"),
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
