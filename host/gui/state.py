# -*- coding: utf-8 -*-
"""从 tray_host.py 拆分：GUI 共享状态。"""

import threading

_state = {"nid": None, "gui": None, "tab": None,
          "edit_cur": None, "edit_hist": None,
          "edit_checkin": None, "btn_save": None,
          "lbl_checkin": None, "chk_verbose": None,
          "chk_autostart": None, "chk_autostart_bg": None,
          "search": None, "btn_next": None, "btn_prev": None,
          "btn_close": None, "hint": None, "hint_popup": None,
          "hfont_tab": None, "search_prev": None,
          "search_open": False, "miss_at": 0.0,
          "dirty_cur": False, "dirty_hist": False,
          "log_pos": None, "log_carry": b"",
          "poll_fast": False, "poll_idle": 0,
          "cur_text": "", "hist_text": "",
          "stop": threading.Event(), "last_menu": 0.0, "mutex": None,
          "cfg_wake": threading.Event()}
__all__ = ["_state"]
