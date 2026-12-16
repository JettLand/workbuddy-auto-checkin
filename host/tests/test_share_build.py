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
        """PY_FILES 含且仅含第5章白名单：5 顶层 + core 8 + gui 9 + plugins 3 = 25。"""
        py = set(self.b.PY_FILES)
        expect = {
            "tray_host.py", "payload.py", "logutil.py", "wbcredential.py", "defaults.py",
            *("core/" + n for n in ("__init__.py", "config.py", "http.py", "logging.py",
                                    "daemon.py", "orchestrator.py", "plugins.py", "plugin_spec.py")),
            *("gui/" + n for n in ("__init__.py", "state.py", "win32.py", "settings.py",
                                   "logview.py", "search.py", "tray.py", "layout.py", "bootstrap.py")),
            "plugins/10_renewal.py", "plugins/20_checkin.py", "plugins/30_growth.py",
        }
        self.assertEqual(py, expect, "白名单与期望不符（多/少文件？）")
        self.assertEqual(len(py), 25, "白名单总数应为 25")

    def test_T2_排除开发测试脚本(self):
        """boot/build/field_probe/tests 不得进入白名单。"""
        py = set(self.b.PY_FILES)
        for banned in ("boot.py", "build.py", "plugins/15_field_probe.py",
                       "tests/test_modularity.py", "config.json"):
            self.assertNotIn(banned, py, "%s 不应进入分享版编译白名单" % banned)

    def test_T3_包标记处理正确(self):
        """core/gui 的 __init__.py 须随真源复制（非空），plugins 的生成。"""
        py = set(self.b.PY_FILES)
        self.assertIn("core/__init__.py", py)
        self.assertIn("gui/__init__.py", py)
        # 真源 core/gui 的 __init__.py 含内容（非空），是复制而非生成
        for p in ("core/__init__.py", "gui/__init__.py"):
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
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
