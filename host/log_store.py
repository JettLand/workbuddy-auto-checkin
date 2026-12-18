# -*- coding: utf-8 -*-
"""日志写入单一底座：路径 / 时间戳 / 追加 / 30 自然日裁剪。

冻结安全：仅 import os / datetime / time（三者均在 build.py HIDDEN
或 boot.py 直接导入集合内），新增本模块无需重打包 exe。
"""
import datetime
import os
import time

# 本模块恒为外置脚本（随 exe 同目录），__file__ 即真实路径：
# 冻结态 runpy 加载外置脚本时其 __file__ 亦指向磁盘文件，无需 sys。
BASE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE, "logs")

# 跨天裁剪单一触发点：仅 daemon 通道（payload 线程）写日志时检测日期变化，
# host 通道（tray_host 主线程）只写不裁，避免两线程共用 .tmp 互相覆盖。
_LAST_TRIM_DATE = None


def log_path(name):
    """daemon/host -> BASE/logs/<name>.log"""
    return os.path.join(LOG_DIR, name + ".log")


def stamp():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _line_date(line):
    """行首前 10 位严格解析为日期；失败返回 None（视为续行）。"""
    if len(line) < 10:
        return None
    try:
        return datetime.date.fromisoformat(line[:10])
    except ValueError:
        return None


def trim_logs():
    """两份日志按自然日裁剪至最近 30 天，T 分隔归一为空格。

    逐行判：有效日期行按其日期 >= cutoff 取舍；续行跟随上一有效行的取舍；
    文件开头即续行则保守丢弃。写 <path>.tmp 后 os.replace 原子替换，
    占用重试至多 3 次（0.2s 间隔）；失败跳过本次裁剪，不中断写入。
    """
    cutoff = datetime.date.today() - datetime.timedelta(days=30)
    for name in ("daemon", "host"):
        path = log_path(name)
        tmp = path + ".tmp"
        try:
            with open(path, "r", encoding="utf-8", errors="replace",
                      newline="") as f:
                lines = f.readlines()
        except OSError:
            continue

        out = []
        keep_prev = False
        for line in lines:
            d = _line_date(line)
            if d is None:
                keep = keep_prev  # 续行跟随上一有效行
            else:
                keep = d >= cutoff
                keep_prev = keep
                if keep and len(line) > 10 and line[10] == "T":
                    line = line[:10] + " " + line[11:]
            if keep:
                out.append(line)

        if out == lines:  # 无裁剪且无格式改写：幂等，不动文件
            continue
        try:
            with open(tmp, "w", encoding="utf-8", newline="") as f:
                f.writelines(out)
            for attempt in range(3):
                try:
                    os.replace(tmp, path)
                    break
                except OSError:
                    if attempt == 2:
                        raise
                    time.sleep(0.2)
        except OSError:
            # 占用/权限失败：清理残 tmp，跳过本次裁剪，不中断写入
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(stamp() + " log_store trim skipped (busy)\n")
            except OSError:
                pass


def append(name, msg):
    """写入一行并 print(flush=True)；daemon 通道在当天首次写入前先裁剪。

    WB_CHECKIN_LOG_STDOUT_ONLY=1 时只打印不落盘（测试态专用，避免测试桩数据
    污染生产 daemon.log）；默认不设，生产行为逐字不变。
    """
    global _LAST_TRIM_DATE
    if os.environ.get("WB_CHECKIN_LOG_STDOUT_ONLY", "").strip():
        print(stamp() + " " + msg, flush=True)
        return
    if name == "daemon":
        try:
            today = datetime.date.today()
            if _LAST_TRIM_DATE != today:
                _LAST_TRIM_DATE = today
                trim_logs()
        except Exception:
            pass  # 裁剪失败降级：不中断当日写入
    line = stamp() + " " + msg
    path = log_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)
