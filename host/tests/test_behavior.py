# -*- coding: utf-8 -*-
"""行为回归测试：纯函数 + 子进程，零第三方依赖、零网络、零真实凭据写入。"""
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)


def _load_plugin(rel):
    """按路径 import 插件模块（C2），返回 (module_globals, ctx)。

    函数真实查找用模块 __globals__（模块级 helper/依赖仍在此打桩）；
    底座能力则经参数 ctx 取（打桩 ctx 属性）。
    """
    import importlib.util
    from core.plugin_spec import make_ctx
    p = os.path.join(HOST, rel)
    spec = importlib.util.spec_from_file_location("_wb_test_" + rel[:-3], p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return vars(mod), make_ctx()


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


class AuthFileResolveTests(unittest.TestCase):
    """登录态双路径仲裁：复刻客户端 resolveAuthFileForSyncRead，纯注入无真实文件。"""

    @classmethod
    def setUpClass(cls):
        from credential.base import _resolve_auth_file, AUTH_BASENAME, HOME
        cls.f = staticmethod(_resolve_auth_file)
        cls.base = AUTH_BASENAME
        cls.target = os.path.join(HOME, ".workbuddy", "auth", AUTH_BASENAME)
        cls.legacy = os.path.join(
            os.path.join(HOME, "AppData", "Local"), "CodeBuddyExtension",
            "Data", "Public", "auth", AUTH_BASENAME)

    def test_direct_override_highest(self):
        """WB_CHECKIN_AUTH_FILE 直接指定完整路径，压过其它所有覆盖。"""
        env = {"WB_CHECKIN_AUTH_FILE": "D:/custom/state.info",
               "WB_CHECKIN_LOCALAPPDATA": "Z:\\custom_local"}
        self.assertEqual(self.f(env=env, exists=lambda p: True), "D:/custom/state.info")

    def test_localappdata_override_forces_legacy(self):
        """显式 WB_CHECKIN_LOCALAPPDATA 强制旧路径，即使新路径有文件态。"""
        env = {"WB_CHECKIN_LOCALAPPDATA": "Z:\\custom_local",
               "LOCALAPPDATA": "C:\\ignored"}
        out = self.f(env=env, exists=lambda p: True)
        self.assertIn("Z:\\custom_local", out)
        self.assertIn(self.base, out)

    def test_config_dir_override_forces_target(self):
        """显式 WORKBUDDY_CONFIG_DIR 强制新路径基准（对齐客户端 runtime-context）。"""
        env = {"WORKBUDDY_CONFIG_DIR": "D:\\wbcfg", "LOCALAPPDATA": "C:\\some"}
        self.assertEqual(self.f(env=env, exists=lambda p: False),
                         os.path.join("D:\\wbcfg", "auth", self.base))

    def test_target_present_wins(self):
        """默认无覆盖：新路径 .info 存在 → 用新路径。"""
        out = self.f(env={}, exists=lambda p: p == self.target)
        self.assertEqual(out, self.target)

    def test_target_migrated_marker_wins(self):
        """新路径仅 .migrated 标记存在（文件已删）→ 仍用新路径。"""
        out = self.f(env={}, exists=lambda p: p == self.target + ".migrated")
        self.assertEqual(out, self.target)

    def test_target_logged_out_wins(self):
        """新路径仅 .logged-out 标记存在 → 用新路径（客户端同语义）。"""
        out = self.f(env={}, exists=lambda p: p == self.target + ".logged-out")
        self.assertEqual(out, self.target)

    def test_no_target_state_falls_back_legacy(self):
        """新路径无任何文件态、无覆盖 → 回退旧路径（旧路径基准取 LOCALAPPDATA）。"""
        out = self.f(env={"LOCALAPPDATA": "C:\\some"}, exists=lambda p: False)
        expected = os.path.join(
            "C:\\some", "CodeBuddyExtension", "Data", "Public", "auth", self.base)
        self.assertEqual(out, expected)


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


class ActivationModelTests(unittest.TestCase):
    """动态选模：选模规则 / 缓存幂等 / 接口重试 / 缓存兜底 / 上报解耦判据。"""

    def setUp(self):
        self.g, self.ctx = _load_plugin("plugins/04_growth.py")

    def _models(self):
        return [
            {"id": "hy4flash", "name": "Hy4 flash", "credits": "x0.03"},
            {"id": "hy4flash-free", "name": "Hy4 flash", "credits": "x0.00"},
            {"id": "zzmodel", "name": "Z", "credits": "x0.03 credits"},
            {"id": "aamodel", "name": "A", "credits": "x0.03"},
            {"id": "videogen", "name": "V", "credits": "x0.01"},  # 非 cli 白名单
        ]

    def _allowed(self):
        return {"hy4flash", "hy4flash-free", "zzmodel", "aamodel"}

    def test_rate_parse_tolerance(self):
        f = self.g["_model_rate"]
        self.assertEqual(f("x0.03"), 0.03)
        self.assertEqual(f("0.08 credits"), 0.08)
        self.assertIsNone(f("free"))

    def test_score_gain_criterion(self):
        """降级判据＝S1-S0>0；读不到/bool/负增量均不算达标。"""
        f = self.g["_score_gain_ok"]
        self.assertTrue(f(0, 2))       # 首次点亮 S0=0 → S1=2
        self.assertTrue(f(76, 78))     # 累计场景 S0=76 → S1=78
        self.assertFalse(f(0, 0))      # 未增长
        self.assertFalse(f(2, 0))      # 倒退
        self.assertFalse(f(0, None))   # 读不到分
        self.assertFalse(f(0, True))   # bool 非数值

    def test_pick_lowest_includes_zero(self):
        """主选全场最低含 x0.00，且排除非白名单更低倍率模型。"""
        self.assertEqual(self.g["_choose_lowest_model"](self._models(), self._allowed()),
                         ("hy4flash-free", "Hy4 flash"))

    def test_pick_lowest_id_desc_on_tie(self):
        """同倍率按 id 降序取首项（zzmodel > aamodel），主选仍含 x0.00。"""
        models = [m for m in self._models() if m["id"] != "hy4flash-free"]
        self.assertEqual(self.g["_choose_lowest_model"](models, self._allowed()),
                         ("zzmodel", "Z"))

    def test_pick_lowest_empty(self):
        self.assertIsNone(self.g["_choose_lowest_model"]([], self._allowed()))

    def test_cache_write_on_change_and_idempotent_skip(self):
        """models 变化才写并刷新 batch_updated_at；相同整对象跳过不写盘。"""
        g = self.g
        cfg = {"api_base": "https://copilot.tencent.com/v2"}
        saved = []
        def fake_save(u, *a, **k):
            saved.append(u)      # 记录调用次数与入参
            cfg.update(u)        # 模拟写回后下次读 cfg 能拿到新缓存
        with mock.patch.object(self.ctx, "_save_config", fake_save):
            self.assertTrue(g["_cache_models"](self.ctx, cfg, self._models()))
            self.assertEqual(len(saved), 1)
            self.assertIn("batch_updated_at", saved[0][g["_ACTIVATION_CACHE_KEY"]])
            # 相同内容再写 → 跳过
            self.assertFalse(g["_cache_models"](self.ctx, cfg, self._models()))
            self.assertEqual(len(saved), 1)

    def test_fetch_retries_then_cache_fallback(self):
        """接口全败（首试+3重试）→ 读缓存兜底返回缓存最低模型。"""
        g = self.g
        cached = {g["_ACTIVATION_CACHE_KEY"]: {"models": self._models(),
                                              "batch_updated_at": 1}}
        gcfg = {"api_base": "https://copilot.tencent.com/v2", **cached}
        body = json.dumps({"data": {"models": [], "agents": []}}).encode()
        mock_get = mock.Mock(return_value=(200, body))
        with mock.patch.object(self.ctx, "get", mock_get):
            with mock.patch.object(g["time"], "sleep") as msl:
                mid, name, from_cache = g["_pick_activation_model"](
                    self.ctx, gcfg, "t", "u", "d", {})
        self.assertEqual(mock_get.call_count, g["_ACTIVATION_FETCH_RETRIES"] + 1)
        self.assertEqual(msl.call_count, g["_ACTIVATION_FETCH_RETRIES"])
        self.assertEqual(mid, "hy4flash-free")
        self.assertTrue(from_cache)

    def test_fetch_all_fail_no_cache_returns_none(self):
        """接口全败且无缓存 → (None,...) 由调用方日志+弹窗。"""
        g = self.g
        mock_get = mock.Mock(return_value=(0, b"{}"))
        with mock.patch.object(self.ctx, "get", mock_get):
            with mock.patch.object(g["time"], "sleep"):
                result = g["_pick_activation_model"](
                    self.ctx, {"api_base": "https://x"}, "t", "u", "d", {})
        self.assertEqual(result, (None, None, False))


class ActivationScoreGateTests(unittest.TestCase):
    """S1-S0 判据链路：HTTP 不作判据 / 首报达标即止 / 未达标退避复用原 id 补发 / 仍败弹窗。"""

    def setUp(self):
        self.g, self.ctx = _load_plugin("plugins/04_growth.py")

    def _cfg(self):
        return {"api_base": "https://x/v2", "activity_paths": ["/activity/heatmap"],
                "auth_headers": {}, "activation_enabled": True}

    def _patch_env(self, scores, report_codes):
        """scores: _activity_fetch 依次返回（开头判据 + 每次读分）；report_codes: 每次上报 HTTP。"""
        g = self.g
        acts = iter(scores)
        def fake_fetch(ctx, cfg, token, uid, domain, paths, *a, **k):
            s = next(acts, 0)
            return "ok", {"score": s, "is_active": False}
        codes = iter(report_codes)
        report_bodies = []
        def fake_post(url, token, uid, domain, headers, body=None, *a, **k):
            if url.endswith("/v2/report"):
                report_bodies.append(json.loads(body))
                return next(codes, 200), "{}"
            # step1 建会话
            return 200, json.dumps({"data": {"conversationId": "conv-1"}})
        def fake_stream(url, token, uid, domain, headers, body, on_line, *a, **k):
            on_line('data: {"id":"m1","choices":[]}')
            on_line("data: [DONE]")
            return 200
        # 模块级 helper 仍打桩在模块 globals；底座能力打桩在参数 ctx
        patchers = [
            mock.patch.dict(g, {
                "_activity_fetch": fake_fetch,
                "_pick_activation_model": mock.Mock(return_value=("hy4flash-free", "Hy4 flash", False)),
            }),
            mock.patch.object(self.ctx, "post", fake_post),
            mock.patch.object(self.ctx, "post_stream", fake_stream),
            mock.patch.object(self.ctx, "_alert", mock.Mock()),
            mock.patch.object(self.ctx, "_tray_balloon", mock.Mock()),
            mock.patch.object(self.ctx, "new_client_token",
                              mock.Mock(side_effect=["a1", "b1", "c1", "d1", "e1", "f1"])),
            mock.patch.object(g["time"], "sleep"),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        return report_bodies

    def test_first_report_reaches_target_only_once(self):
        """首报后 S0=0→S1=2 达标：只上报一次、不弹窗、返回 True。"""
        bodies = self._patch_env(scores=[0, 2], report_codes=[200])
        ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertTrue(ok)
        self.assertEqual(len(bodies), 1)
        self.ctx._alert.assert_not_called()
        self.ctx._tray_balloon.assert_not_called()

    def test_unreached_resends_with_same_ids(self):
        """首报未达标（S1=0）→ 退避后用同一 rid/mid 补发，S2=2 达标：上报两次、id 不变。"""
        bodies = self._patch_env(scores=[0, 0, 2], report_codes=[200, 200])
        ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertTrue(ok)
        self.assertEqual(len(bodies), 2)
        # 复用同一事件 id（拟真：撞限流重试同一事件，不换 id 刷分）
        self.assertEqual(bodies[0][0]["requestId"], bodies[1][0]["requestId"])
        self.assertEqual(bodies[0][2]["messageId"], bodies[1][2]["messageId"])

    def test_http_429_but_scored_succeeds_once(self):
        """首报 HTTP=429 但计分已增长 → 达标即止：只上报一次、不补发。"""
        bodies = self._patch_env(scores=[0, 2], report_codes=[429])
        ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertTrue(ok)
        self.assertEqual(len(bodies), 1)  # 429 但加分 → 不再补发
        self.ctx._alert.assert_not_called()

    def test_all_unreached_alerts(self):
        """两次上报后 score 均未增 → 日志+弹窗提醒、返回 False、不静默吞失败。"""
        bodies = self._patch_env(scores=[0, 0, 0], report_codes=[200, 200])
        ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertFalse(ok)
        self.assertEqual(len(bodies), 2)
        self.ctx._alert.assert_called_once()
        self.ctx._tray_balloon.assert_called_once()

    def test_report_not_delivered_resends_then_alerts(self):
        """首报 HTTP 非200 → 仍重发一次；重发未达标则弹窗。"""
        bodies = self._patch_env(scores=[0, 0], report_codes=[0, 200])
        ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertFalse(ok)
        self.assertEqual(len(bodies), 2)  # 首报未送达也触发重发
        self.ctx._alert.assert_called_once()

    def test_score_gain_text_readable(self):
        """活跃分文案可读：有效分显示 X→Y(+Z)，读不到显示『未读到』，不暴露 S0/S1。"""
        f = self.g["_score_gain_text"]
        self.assertEqual(f(0, 2), "活跃分 0→2（+2）")
        self.assertEqual(f(76, 78), "活跃分 76→78（+2）")
        self.assertEqual(f(0, None), "活跃分 0→未读到")
        self.assertEqual(f(0, 1), "活跃分 0→1（+1）")
        self.assertEqual(f(0, 3), "活跃分 0→3（+3）")
        self.assertEqual(f(3, 1), "活跃分 3→1（-2）")  # 负增量不出「+-」
        self.assertNotIn("+-", f(3, 1))
        for text in (f(0, 2), f(0, None)):
            self.assertNotIn("S0", text)
            self.assertNotIn("S1", text)

    def test_success_log_shows_actual_score(self):
        """成功日志显示读回的实际分（0→2），不再打印 S0=0，全程无 S0/S1 黑话。"""
        self._patch_env(scores=[0, 2], report_codes=[200])
        logs = []

        def rec(msg, *a, **k):
            logs.append(msg)

        with mock.patch.object(self.ctx, "log", rec):
            ok = self.g["_activation_do"](self.ctx, self._cfg(), ("t", "u", "d"))
        self.assertTrue(ok)
        success = [x for x in logs if "活跃度激活成功" in x]
        self.assertEqual(len(success), 1)
        self.assertIn("0→2", success[0])
        self.assertIn("+2", success[0])
        joined = "\n".join(logs)
        self.assertNotIn("S0=", joined)
        self.assertNotIn("S1=", joined)
        # 校验日志只报诊断结论，不重复输出分数明细（分数只在成功日志出现）。
        checks = [x for x in logs if x.startswith("activation 首报")]
        self.assertEqual(len(checks), 1)
        self.assertIn("校验通过", checks[0])
        self.assertNotIn("→", checks[0])


class CheckinSkipLogTests(unittest.TestCase):
    """已签到跳过由签到模块自报：already 两码各一条 [checkin] skipped；ok 不追加。"""

    def setUp(self):
        self.g, self.ctx = _load_plugin("plugins/03_checkin.py")
        self.emitted = []

        def rec(msg, tag=None):
            self.emitted.append((tag, msg))

        self.patchers = [
            mock.patch.object(self.ctx, "log", rec),
            mock.patch.object(self.ctx, "_token_expiry_info", lambda cfg: (None, None)),
            mock.patch.dict(self.g, {
                "device_token": lambda ctx, cfg: "dt",
                "checkin_headers": lambda cfg, dt: {"X-Device-Token": dt},
            }),
            mock.patch.object(self.g["credential_store"],
                              "_LAST_IDENTITY_SOURCE", "test", create=True),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)
        self.cfg = {
            "api_base": "https://x/v2",
            "checkin_status_paths": ["/status"],
            "checkin_paths": ["/checkin"],
            "auth_headers": {},
        }

    def _skips(self):
        return [(t, m) for t, m in self.emitted
                if "skipped（今日已签到）" in m]

    def _run_with(self, responses):
        with mock.patch.object(self.ctx, "post", mock.Mock(side_effect=responses)):
            return self.g["run_once"](self.ctx, self.cfg, ("t", "u", "d"))

    def test_status_confirmed_already_emits_checkin_skip(self):
        """状态端点 today_checked_in=True → already，签到模块自报 [checkin] skipped。"""
        result = self._run_with([(200, '{"data":{"today_checked_in":true}}')])
        self.assertEqual(result, "already")
        self.assertEqual(self._skips(),
                         [("checkin", "skipped（今日已签到）")])

    def test_post_confirmed_already_emits_checkin_skip(self):
        """POST 400/10001 已签到 → server confirmed，同样由签到模块自报。"""
        result = self._run_with([
            (404, "{}"),
            (400, '{"code":10001,"msg":"已签到"}'),
        ])
        self.assertEqual(result, "already (server confirmed)")
        self.assertEqual(self._skips(),
                         [("checkin", "skipped（今日已签到）")])

    def test_ok_emits_no_skip(self):
        """签到成功不产生 skipped，避免误报。"""
        result = self._run_with([
            (404, "{}"),
            (200, '{"credit":1,"streak_days":2}'),
        ])
        self.assertEqual(result, "ok")
        self.assertEqual(self._skips(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
