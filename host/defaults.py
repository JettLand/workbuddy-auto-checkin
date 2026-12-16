# -*- coding: utf-8 -*-
"""静态配置唯一真源：core.config._read_cfg 以此起步，再叠加 state/runtime.json 覆盖层。

config.json 已删除，本表是全工程唯一的静态配置种子（代码内、不可派生）；
改静态默认值只改本表，运行时用户设置仍写 state/runtime.json、绝不改本表。
仅含静态种子键；运行时派生键（turing_addon_dir / turing_product_version /
autostart_background）不入此表，其内联兜底在各调用点原样保留。

APP_NAME / APP_VERSION / APP_TITLE 是产品标识的唯一真源（模块级常量，非配置
种子、不入 DEFAULT_CONFIG、不受 runtime 覆盖）：窗口标题栏、托盘提示、重复
启动拉窗均从 APP_TITLE 读；告警弹窗从 APP_NAME 读。boot.py 引导层因自检时序
（检查 defaults.py 是否存在）与冻结态零新增 import 纪律，保留字面量标题，
由机检断言其与 APP_NAME 一致防漂移。
"""

# 产品标识唯一真源：改版本号只改 APP_VERSION 一处。
APP_NAME = "WorkBuddy 自动签到"
APP_VERSION = "v4.0.5"
APP_TITLE = APP_NAME + " " + APP_VERSION

DEFAULT_CONFIG = {
    "entry_script": "tray_host.py",
    "required_files": [
        "payload.py",
        "wbcredential.py",
        "logutil.py",
        "defaults.py",
    ],
    "api_base": "https://copilot.tencent.com/v2",
    "turing_channel_id": 109144,
    "turing_product_name": "WorkBuddy",
    "checkin_paths": [
        "/billing/meter/daily-checkin",
    ],
    "checkin_status_paths": [
        "/billing/meter/checkin-activity-status",
        "/billing/meter/checkin-status",
    ],
    "auth_headers": {
        "X-Domain": "www.workbuddy.cn",
        "Content-Type": "application/json",
    },
    "checkin_time": "00:05",
    "renewal_enabled": True,
    "checkin_enabled": True,
    "activation_enabled": True,
    "settle_enabled": True,
    "buddy_box_enabled": True,
    "host_verbose": False,
    "activity_paths": [
        "/activity/growth/heatmap",
    ],
}
