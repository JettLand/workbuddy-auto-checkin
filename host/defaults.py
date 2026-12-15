# -*- coding: utf-8 -*-
"""静态默认配置源：config.json 误删/损坏时的唯一不可派生兜底。

DEFAULT_CONFIG 与 config.json 逐键值一致（双向相等）；两者任一改动须同步另一处。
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
    "host_verbose": False,
    "activity_paths": [
        "/activity/growth/heatmap",
    ],
}
