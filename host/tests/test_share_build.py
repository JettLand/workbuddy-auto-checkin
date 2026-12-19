# -*- coding: utf-8 -*-
"""分享版构筑器机检：白名单精确性 / 锚点命中 / 静态化 fail-closed / runpy 清零。

不污染真实产物目录：sync+patch 验证在临时目录内做（把构筑器模块复制到临时
share-build/，构造临时 repo/host 真源），或直接对真源做纯只读断言。
"""
import importlib.util
import os
import shutil
import tempfile
import unittest

os.environ["WB_CHECKIN_LOG_STDOUT_ONLY"] = "1"  # 测试日志只打印不落盘

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # host/
REPO = os.path.dirname(HOST)                                          # 源码库根
BUILD_PY = os.path.join(REPO, "share-build", "build.py")


def _load_builder():
    """从 share-build/build.py 载入模块（不执行 main）。"""
    spec = importlib.util.spec_from_file_location("share_build_builder", BUILD_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestShareBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = _load_builder()

    def test_T1_白名单精确性(self):
        """独立 golden-master：5 顶层 + core 13 + gui 9 + credential 5 + plugins 4 = 36。

        期望集刻意硬编码、不引用 build.PY_FILES——否则与被测对象同源、变自证假绿。
        """
        py = set(self.b.PY_FILES)
        expect = {
            "tray_host.py", "payload.py", "log_store.py", "credential_store.py", "defaults.py",
            *("core/" + n for n in ("__init__.py", "config.py", "http.py", "logging.py",
                                    "notify.py", "schedule.py", "token.py", "plugin_helpers.py",
                                    "daemon.py", "orchestrator.py", "plugins.py", "plugin_spec.py",
                                    "selftest.py")),
            *("gui/" + n for n in ("__init__.py", "state.py", "win32.py", "settings.py",
                                   "log_view.py", "search.py", "tray.py", "layout.py", "bootstrap.py")),
            *("credential/" + n for n in ("__init__.py", "base.py", "crypto.py", "scan.py", "store.py")),
            "plugins/01_renewal.py", "plugins/03_checkin.py",
            "plugins/04_growth.py", "plugins/05_buddy_box.py",
        }
        self.assertEqual(py, expect, "白名单与期望不符（多/少文件？）")
        self.assertEqual(len(py), 36, "白名单总数应为 36")

    def test_T1b_插件动态发现(self):
        """_discover_plugins 排除 field_probe、纳入 buddy_box、按序号升序。"""
        self.assertEqual(
            [(o, m, src) for o, m, src in self.b._PLUGINS],
            [(1, "renewal", "plugins/01_renewal.py"),
             (3, "checkin", "plugins/03_checkin.py"),
             (4, "growth", "plugins/04_growth.py"),
             (5, "buddy_box", "plugins/05_buddy_box.py")])
        # 静态化 new 串派生自发现结果，不含任何写死的插件名/序号
        join_new = [new for _, old, new, _ in self.b.PATCH_RULES
                    if "import plugins." in new and old.startswith("from .plugin_spec")]
        self.assertEqual(len(join_new), 1)
        self.assertIn("plugins.buddy_box", join_new[0])
        self.assertNotIn("plugins.field_probe", join_new[0])

    def test_T2_排除开发测试脚本(self):
        """boot/build/field_probe/tests 不得进入白名单。"""
        py = set(self.b.PY_FILES)
        for banned in ("boot.py", "build.py", "plugins/02_field_probe.py",
                       "tests/test_modularity.py", "config.json"):
            self.assertNotIn(banned, py, "%s 不应进入分享版编译白名单" % banned)

    def test_T3_包标记处理正确(self):
        """core/gui/credential 的 __init__.py 须随真源复制（非空），plugins 的生成。"""
        py = set(self.b.PY_FILES)
        self.assertIn("core/__init__.py", py)
        self.assertIn("gui/__init__.py", py)
        self.assertIn("credential/__init__.py", py)
        # 真源 core/gui/credential 的 __init__.py 含内容（非空），是复制而非生成
        for p in ("core/__init__.py", "gui/__init__.py", "credential/__init__.py"):
            self.assertGreater(os.path.getsize(os.path.join(HOST, p)), 0,
                               "%s 真源应非空（含 __all__）" % p)
        self.assertNotIn("plugins/__init__.py", py)  # 由 sync 生成

    def test_T4_锚点在真源精确命中(self):
        """PATCH_RULES 每条 old 在对应真源文件命中 expect 次。"""
        for name, old, new, expect in self.b.PATCH_RULES:
            src = os.path.join(HOST, name)
            self.assertTrue(os.path.isfile(src), "锚点目标缺失：" + name)
            with open(src, "r", encoding="utf-8") as f:
                found = f.read().count(old)
            self.assertEqual(found, expect,
                             "锚点命中异常 %s：期望 %d，实际 %d" % (name, expect, found))

    def test_T5_新入口无config依赖(self):
        """SECURE_BOOT_SRC 与构筑器无 config.json / _seed_config 残留。"""
        self.assertNotIn("config", self.b.SECURE_BOOT_SRC.lower().replace("configuration", ""))
        with open(BUILD_PY, "r", encoding="utf-8") as f:
            text = f.read()
        for banned in ("_seed_config", "WB_CHECKIN_CONFIG", 'DATA_FILES = ("config.json",)'):
            self.assertNotIn(banned, text, "构筑器残留 %s" % banned)

    def test_T5b_onefile运行时基准护栏(self):
        """治本护栏：代码行裸用 sys.executable/sys.frozen 必命中，注释提及不误伤。

        Nuitka onefile 下 sys.executable 指临时解释器、不设 sys.frozen，
        二者用于推导路径/命令必然失效。护栏 fail-closed 防未来回归。
        """
        self.assertEqual(self.b._scan_runtime_base('x = sys.executable\n'),
                         ['x = sys.executable'])
        self.assertEqual(
            self.b._scan_runtime_base('if getattr(sys, "frozen", False):\n'),
            ['if getattr(sys, "frozen", False):'])
        # 注释中的说明文字（patch 规则自身也含）不得误伤
        self.assertEqual(
            self.b._scan_runtime_base('# Nuitka 不设 sys.frozen，sys.executable 是临时的\n'),
            [])
        # 多命中按行返回
        self.assertEqual(
            len(self.b._scan_runtime_base('a = sys.executable\nb = sys.frozen\n')), 2)

    def test_T5c_settings自启动锚点属白名单(self):
        """_autostart_cmd 所在 gui/settings.py 必须在编译白名单内（防 patch 打空）。"""
        self.assertIn("gui/settings.py", self.b.PY_FILES)
        rules = [old for name, old, new, _ in self.b.PATCH_RULES
                 if name == "gui/settings.py"]
        self.assertEqual(len(rules), 1, "settings 应有且仅有一条 patch 规则")
        self.assertIn("getattr(sys, \"frozen\"", rules[0])
        self.assertIn("sys.executable", rules[0])

    def test_T7_分享版剔除host_log(self):
        """分享版 _host_log 须 patch 成 no-op（无消费者），源码版写入不受影响。"""
        rules = [(old, new) for name, old, new, _ in self.b.PATCH_RULES
                 if name == "gui/win32.py" and 'append("host"' in old]
        self.assertEqual(len(rules), 1, "应有且仅有一条 host 日志剔除规则")
        old, new = rules[0]
        self.assertNotIn('append("host"', new, "patch 后不得再写 host.log")
        self.assertIn("def _host_log(msg):", new, "须保留符号（调用点依赖导入）")
        self.assertIn("pass", new, "替换体应为 no-op")
        # 源码真源不受影响（T4 已验锚点命中，此处补语义：仍有实际写入）
        with open(os.path.join(HOST, "gui", "win32.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('log_store.append("host", msg)', src, "源码版应保留 GUI 诊断日志")

    def test_T6_伪装的静态化链(self):
        """在临时目录构造最小 repo，跑 sync+patch，验证 runpy 清零与入口生成。"""
        tmp = tempfile.mkdtemp(prefix="share_build_probe_")
        try:
            sb = os.path.join(tmp, "share-build")
            repo = os.path.join(tmp, "repo")
            os.makedirs(sb)
            os.makedirs(repo)
            # 复制构筑器到 sb，复制真源 host 到 repo/host（覆盖构建器期望的相对布局）
            shutil.copyfile(BUILD_PY, os.path.join(sb, "build.py"))
            shutil.copytree(HOST, os.path.join(repo, "host"),
                            ignore=shutil.ignore_patterns("__pycache__", "logs", "state", "*.exe"))
            # 直接调用构筑器的 sync+patch，但重定向其路径常量到临时布局
            self.b.ROOT = sb
            self.b.REPO = repo
            self.b.OUT = os.path.dirname(repo)  # tmp
            self.b.MAIN_HOST = os.path.join(repo, "host")
            self.b.PRODUCT = os.path.join(os.path.dirname(repo), "checkin-secure-build")
            self.b.WORK = os.path.join(self.b.PRODUCT, ".work")
            self.b.MANIFEST = os.path.join(self.b.PRODUCT, "manifest.sha256")
            self.b.stage_sync()
            self.b.stage_patch()
            # 判据：所有静态模块无 runpy.run_path 调用
            for name in self.b.STATIC_MODULES:
                p = os.path.join(self.b.WORK, name)
                with open(p, "r", encoding="utf-8") as f:
                    live = [ln for ln in f.read().splitlines()
                            if ln.strip().startswith("runpy.run_path")]
                self.assertFalse(live, "静态化后 %s 仍残留 runpy.run_path" % name)
            self.assertTrue(os.path.isfile(os.path.join(self.b.WORK, "secure_boot.py")))
            self.assertTrue(os.path.isfile(os.path.join(self.b.WORK, "plugins", "__init__.py")))
            self.assertFalse(os.path.exists(os.path.join(self.b.WORK, "field_probe.py")))
            # 动态发现纳入 buddy_box：落盘应有剥离前缀的 buddy_box.py
            self.assertTrue(os.path.isfile(os.path.join(self.b.WORK, "plugins", "buddy_box.py")),
                            "buddy_box 应被动态发现并纳入分享版")
            # v5 新增分层模块须随白名单落盘（凭据链 + core 拆分）
            for newmod in ("credential/store.py", "credential/crypto.py",
                           "core/notify.py", "core/schedule.py",
                           "core/token.py", "core/plugin_helpers.py",
                           "log_store.py", "credential_store.py"):
                self.assertTrue(os.path.isfile(os.path.join(self.b.WORK, newmod)),
                                "v5 新增模块应落盘：" + newmod)
            # 自启动命令静态化后不含 onefile 非法基准，verify 护栏全绿
            with open(os.path.join(self.b.WORK, "gui", "settings.py"),
                      "r", encoding="utf-8") as f:
                settings_text = f.read()
            self.assertEqual(self.b._scan_runtime_base(settings_text), [],
                             "patch 后 settings.py 仍含裸用运行时基准")
            self.assertIn("os.path.abspath(sys.argv[0])", settings_text,
                          "自启动命令未改为以原 exe 为准")
            self.assertTrue(self.b.stage_verify(), "护栏 verify 应 PASS")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
