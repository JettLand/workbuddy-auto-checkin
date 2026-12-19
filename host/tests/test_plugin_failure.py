# -*- coding: utf-8 -*-
"""插件损坏实测护栏（v5.5.1 追加诉求）。

把 §4-补 探针实测的三类"随机插件损坏 → 调度层/监控层反应"固化为常驻测试：
1. 加载期 runpy 失败 → 记 plugin load ERROR、跳过坏节点、保留好节点；
2. 运行期 primary tick 抛异常 → 派工行前置留痕 + trigger ERROR、无收尾行；
3. 运行期 normal tick 抛异常 → 无即时结果行、派工行 → trigger ERROR。

全程 mock log / _alert，临时插件目录隔离，daemon.log 前后哈希一致。
不固化 _PLUGIN_CONFIG_ALERTED 的 NameError 缺陷（另案，见计划书 §10）。
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOST not in sys.path:
    sys.path.insert(0, HOST)

DAEMON_LOG = os.path.join(HOST, "logs", "daemon.log")


def _log_hash():
    with open(DAEMON_LOG, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _spec(hooks=None):
    return type("Spec", (), {"hooks": hooks or {}})()


def _node(phase, ticks, hooks=None):
    return {"spec": _spec(hooks), "phase": phase, "ticks": ticks, "hook_fns": {}}


def _messages(mock_log):
    return [str(c.args[0]) for c in mock_log.call_args_list if c.args]


class LoadFailureTests(unittest.TestCase):
    """加载期损坏：跳过坏节点、保留好节点、记 plugin load ERROR。"""

    def test_runpy_failure_skipped_and_good_kept(self):
        import core.plugins as P
        d = tempfile.mkdtemp(prefix="wb_pf_")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "01_bad.py"), "w", encoding="utf-8") as f:
            f.write("def broken(:\n  syntax error\n")
        # core 作为包入 sys.path（真实加载条件：from core.plugin_spec import PluginSpec）
        if HOST not in sys.path:
            sys.path.insert(0, HOST)
        with open(os.path.join(d, "02_good.py"), "w", encoding="utf-8") as f:
            f.write(
                "from core.plugin_spec import PluginSpec\n"
                "SPEC = PluginSpec(name='good', role='normal', "
                "ticks=('t',), switches=('s',))\n"
                "def t(cfg): pass\n")
        before = _log_hash()
        with mock.patch.object(P, "log") as mlog, \
                mock.patch.object(P, "_alert"):
            nodes = P._discover_plugins(d, {})
        msgs = _messages(mlog)
        self.assertTrue(any("plugin load ERROR" in m and "01_bad.py" in m
                            for m in msgs), "坏插件须记 plugin load ERROR")
        self.assertEqual([n["name"] for n in nodes], ["good"],
                         "坏节点跳过、好节点保留")
        self.assertEqual(_log_hash(), before, "daemon.log 零污染")


class RuntimeFailureTests(unittest.TestCase):
    """运行期损坏：派工行前置 + trigger ERROR、无收尾/即时结果行。"""

    def _run_with(self, graph):
        from core import orchestrator as O
        patchers = [
            mock.patch.object(O, "_read_cfg", return_value={}),
            mock.patch.object(O.credential_store, "get_identity",
                              return_value=("t", "u", "d")),
            mock.patch.object(O, "_switch_on", return_value=True),
            mock.patch.object(O._plugins, "PLUGIN_GRAPH", graph, create=True),
            mock.patch.object(O, "log"),
            mock.patch.object(O, "_alert"),
            mock.patch.object(O, "_note_outcome"),
        ]
        ms = [p.start() for p in patchers]
        for p in patchers:
            self.addCleanup(p.stop)
        before = _log_hash()
        O._run("startup")
        self.assertEqual(_log_hash(), before, "daemon.log 零污染")
        return _messages(ms[4])

    def test_primary_tick_exception_dispatch_then_error(self):
        def bad(cfg, identity):
            raise RuntimeError("primary-boom")
        msgs = self._run_with([_node("primary", [(bad, "sw")])])
        self.assertIn("trigger -> startup", msgs, "派工行前置须留痕")
        self.assertTrue(any("trigger ERROR" in m and "primary-boom" in m
                            for m in msgs), "须记 trigger ERROR 诊断")
        self.assertFalse(any(m.startswith("trigger -> ok")
                             or m.startswith("trigger -> already")
                             for m in msgs), "整轮中断不应有收尾行")

    def test_normal_tick_exception_no_immediate_result_line(self):
        def bad(cfg):
            raise RuntimeError("normal-boom")
        msgs = self._run_with([_node("normal", [(bad, "sw")])])
        self.assertIn("trigger -> startup", msgs, "派工行前置须留痕")
        self.assertFalse(any("trigger ->" in m and not m.startswith("trigger ->")
                             for m in msgs), "原即时结果行（带 trigger 前缀）已删除")
        self.assertTrue(any("trigger ERROR" in m and "normal-boom" in m
                            for m in msgs), "须记 trigger ERROR 诊断")


if __name__ == "__main__":
    unittest.main(verbosity=2)
