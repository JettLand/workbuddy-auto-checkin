# -*- coding: utf-8 -*-
"""主窗口尺寸护栏（v5.5.4）：锁定 16:10 比例与放大后的目标尺寸。

直接读 win32 模块常量，不创建窗口、不依赖 GUI 环境（纯常量断言）。
16:10 判据用交叉相乘 GUI_W*10 == GUI_H*16，避免浮点误差。
"""
import os
import sys
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)


class GuiSizeTests(unittest.TestCase):
    def test_window_is_16_by_10(self):
        from gui.win32 import GUI_W, GUI_H
        self.assertEqual(GUI_W * 10, GUI_H * 16,
                         "主窗口须为 16:10，实为 %dx%d" % (GUI_W, GUI_H))

    def test_window_size_is_approved(self):
        from gui.win32 import GUI_W, GUI_H
        self.assertEqual((GUI_W, GUI_H), (1024, 640),
                         "放大档位应为阁主裁定的 1024x640")

    def test_size_consumed_by_bootstrap(self):
        """bootstrap 须用两常量创建主窗口，防尺寸常量与窗口脱钩。"""
        with open(os.path.join(HOST, "gui", "bootstrap.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("GUI_W, GUI_H", src,
                      "bootstrap 未消费 GUI_W/GUI_H")


if __name__ == "__main__":
    unittest.main(verbosity=2)
