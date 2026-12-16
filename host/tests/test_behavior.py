# -*- coding: utf-8 -*-
"""行为回归测试：纯函数 + 子进程，零第三方依赖、零网络、零真实凭据写入。"""
import os
import subprocess
import sys
import tempfile
import unittest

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
