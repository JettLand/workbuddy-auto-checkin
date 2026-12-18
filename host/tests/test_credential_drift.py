# -*- coding: utf-8 -*-
"""降级链回归：协议漂移判据 / InvalidTag 包装 / 内存 JWT 降级分支。

全程打桩，零真实凭据、零进程扫描、零网络、令牌不落盘。
"""
import base64
import json
import os
import sys
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


class DriftJudgeTests(unittest.TestCase):
    """_is_protocol_drift：既有文案判据命中/不命中。"""

    def setUp(self):
        from credential import scan
        from credential import base
        self.scan = scan
        self.base = base

    def test_drift_marker_suite_hit(self):
        exc = RuntimeError('加密套件或密钥标识不匹配')
        self.assertTrue(self.scan._is_protocol_drift(exc))

    def test_drift_marker_envelope_hit(self):
        exc = RuntimeError('登录态字段不是 $wbEncrypted 加密信封')
        self.assertTrue(self.scan._is_protocol_drift(exc))

    def test_non_drift_not_hit(self):
        for text in ('主登录态已过期', '未能取得 at-rest 密钥', '网络超时'):
            self.assertFalse(self.scan._is_protocol_drift(RuntimeError(text)), text)


class InvalidTagWrapTests(unittest.TestCase):
    """_decrypt 捕获 InvalidTag → 包装成既有 drift 文案。"""

    def setUp(self):
        from credential import crypto
        from cryptography.exceptions import InvalidTag
        self.crypto = crypto
        self.InvalidTag = InvalidTag

    def _field(self, key, nonce, body):
        env = {'suite': 1, 'keyId': self.crypto._key_id(key),
               'nonce': base64.b64encode(nonce).decode('ascii'),
               'ciphertext': base64.b64encode(body[:3]).decode('ascii'),
               'authTag': base64.b64encode(body[3:]).decode('ascii')}
        return {'$wbEncrypted': 1, 'envelope': json.dumps(env)}

    def test_invalid_tag_wrapped_as_drift(self):
        from credential import scan
        key = os.urandom(32)
        field = self._field(key, os.urandom(12), os.urandom(19))  # tag 必错
        with mock.patch.object(self.crypto, '_aad', return_value=b'x'), \
             mock.patch.object(self.crypto.AESGCM, 'decrypt',
                               side_effect=self.InvalidTag('auth fail')):
            with self.assertRaises(RuntimeError) as ctx:
                self.crypto._decrypt(field, key)
        self.assertIn('加密套件或密钥标识不匹配', str(ctx.exception))
        self.assertTrue(scan._is_protocol_drift(ctx.exception),
                        '包装后必须命中 drift 判据以触发降级')

    def test_suite_mismatch_unchanged(self):
        # 非 InvalidTag 的既有漂移路径原样保留，不被本次改动影响
        key = os.urandom(32)
        field = self._field(key, os.urandom(12), os.urandom(19))
        field = json.loads(field['envelope'])
        field['suite'] = 2
        wrapped = {'$wbEncrypted': 1, 'envelope': json.dumps(field)}
        with self.assertRaises(RuntimeError) as ctx:
            self.crypto._decrypt(wrapped, key)
        self.assertIn('加密套件或密钥标识不匹配', str(ctx.exception))


class GetIdentityFallbackTests(unittest.TestCase):
    """get_identity：仅协议漂移降级、其它错误原样抛、来源标记正确。"""

    def setUp(self):
        from credential import store
        self.store = store

    def test_main_route_ok_no_downgrade(self):
        with mock.patch.object(self.store, 'route_a',
                               return_value=('token-main', 'uid1', 'd1')), \
             mock.patch.object(self.store.scan, '_extract_memory_jwt') as ext:
            token, uid, domain = self.store.get_identity()
        self.assertEqual((token, uid, domain), ('token-main', 'uid1', 'd1'))
        ext.assert_not_called()
        self.assertEqual(self.store._state._LAST_IDENTITY_SOURCE, 'dpapi')

    def test_drift_downgrade_success_source_marker(self):
        drift = RuntimeError('加密套件或密钥标识不匹配')
        with mock.patch.object(self.store, 'route_a', side_effect=drift), \
             mock.patch.object(self.store.scan, '_extract_memory_jwt',
                               return_value='token-memory'):
            token, uid, domain = self.store.get_identity()
        self.assertEqual(token, 'token-memory')
        self.assertEqual(self.store._state._LAST_IDENTITY_SOURCE, 'memory-jwt')

    def test_drift_downgrade_failure_raises(self):
        drift = RuntimeError('登录态字段不是 $wbEncrypted 加密信封')
        with mock.patch.object(self.store, 'route_a', side_effect=drift), \
             mock.patch.object(self.store.scan, '_extract_memory_jwt', return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                self.store.get_identity()
        self.assertIn('降级亦失败', str(ctx.exception))

    def test_non_drift_not_downgraded(self):
        with mock.patch.object(self.store, 'route_a',
                               side_effect=RuntimeError('主登录态已过期')), \
             mock.patch.object(self.store.scan, '_extract_memory_jwt') as ext:
            with self.assertRaises(RuntimeError) as ctx:
                self.store.get_identity()
        self.assertIn('取登录态失败', str(ctx.exception))
        ext.assert_not_called()
        self.assertEqual(self.store._state._LAST_IDENTITY_SOURCE, 'dpapi')


class ParseJwtCandidateTests(unittest.TestCase):
    """_parse_jwt_candidate：结构/exp 容错，降级的令牌有效性判据。"""

    def setUp(self):
        from credential import scan
        self.scan = scan

    def _jwt(self, exp):
        def b64obj(obj):
            return base64.urlsafe_b64encode(
                json.dumps(obj).encode()).decode().rstrip('=')
        sig = base64.urlsafe_b64encode(b'\x00' * 256).decode().rstrip('=')
        return ('%s.%s.%s' % (b64obj({'alg': 'RS256', 'typ': 'JWT'}),
                              b64obj({'exp': exp}), sig)).encode('ascii')

    def test_valid_future_exp(self):
        import time
        tok = self._jwt(time.time() + 3600)
        self.assertIsNotNone(self.scan._parse_jwt_candidate(tok))

    def test_expired_rejected(self):
        import time
        tok = self._jwt(time.time() - 3600)
        self.assertIsNone(self.scan._parse_jwt_candidate(tok))

    def test_bad_structure_rejected(self):
        self.assertIsNone(self.scan._parse_jwt_candidate(b'not-a-jwt'))


if __name__ == '__main__':
    unittest.main()
