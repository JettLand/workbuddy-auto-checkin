# -*- coding: utf-8 -*-
"""静态配置唯一真源：core.config._read_cfg 以此起步，再叠加 state/runtime.json 覆盖层。

config.json 已删除，本表是全工程唯一的静态配置种子（代码内、不可派生）；
改静态默认值只改本表，运行时用户设置仍写 state/runtime.json、绝不改本表。
仅含静态种子键；运行时派生键（turing_addon_dir / turing_product_version /
autostart_background）不入此表，其内联兜底在各调用点原样保留。
"""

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
