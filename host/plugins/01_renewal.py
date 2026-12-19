# -*- coding: utf-8 -*-
"""令牌续期插件：前置守卫 + 401 force 触发（role=guard，先于签到执行）。

由 payload._load_plugins() 经 runpy.run_path(init_globals=...) 加载。
底座符号（log/_alert/get/post/_token_expiry_info 等）由 payload 注入；
底层模块 credential_store 直接 import（复用 read_refresh_token /
write_renewed_session / token_expiry / route_a）。

状态语义：success / skipped / failed，供编排层 C″ 与失败即弹（B2）消费。
"""
from core.plugin_spec import PluginSpec

SPEC = PluginSpec(
    name="renewal", role="guard",
    ticks=("_renewal_guard",), switches=("renewal_enabled",),
    depends_on=(),
    provides=frozenset({"token_fresh"}), requires=frozenset({"cfg"}),
    phase="guard",
    hooks={},  # 续签失败弹窗属编排层内置去重动作（D9），插件不自处理
    desc="令牌续期前置守卫：剩余不足或 401 时换发并写回",
)
import json
import time
import urllib.request

import credential_store


def _renewal_endpoint(cfg):
    """换发 URL 前缀：显式覆盖键优先，否则从 api_base 去掉 /v2 尾派生。

    实证 endpoint=https://copilot.tencent.com（速查表 §6.4），api_base=
    https://copilot.tencent.com/v2；禁把前者字面量写死进源码。
    """
    override = cfg.get("renewal_endpoint")
    if isinstance(override, str) and override.strip():
        return override.strip().rstrip("/")
    base = cfg["api_base"].rstrip("/")
    if base.endswith("/v2"):
        base = base[:-3]
    return base


def _expiry_days(cfg):
    """剩余天数（float）；无有效期返回 None。"""
    _, remain = _token_expiry_info(cfg)
    return remain


def _find_field(obj, names):
    """递归查找字段名，返回首个非空值；兼容 data / data.data 等任意包装层级。

    实测换发响应字段路径与速查表 §6.4 的 data.data 视图可能不一致（HTTP 原始
    响应或为单层 data），故不赌固定层级——按字段名深度优先搜索，命中即返回。
    """
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in names and v not in (None, "", 0, False):
                return v
        for v in obj.values():
            found = _find_field(v, names)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_field(v, names)
            if found is not None:
                return found
    return None


def _do_exchange(cfg, refresh_jwt, domain):
    """真实换发：POST {endpoint}/v2/plugin/auth/token/refresh，空体、头传递。

    返回 (new_access, new_refresh, expires_in, refresh_expires_in, session_state)；
    session_state 可为 None（旧服务端不返回时保留原值）。
    非 200 / code != 0 / 字段缺失抛异常，由 guard 转 failed。
    """
    endpoint = _renewal_endpoint(cfg)
    url = endpoint + "/v2/plugin/auth/token/refresh"
    req = urllib.request.Request(url, data=b"{}", method="POST")
    req.add_header("X-Refresh-Token", refresh_jwt)
    req.add_header("X-Auth-Refresh-Source", "plugin")
    req.add_header("X-Domain", domain or "www.workbuddy.cn")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=20) as r:
        code = r.getcode()
        text = r.read().decode("utf-8", "replace")
    if code != 200:
        raise RuntimeError("换发 HTTP %s" % code)
    obj = json.loads(text) or {}
    if obj.get("code") != 0:
        raise RuntimeError("换发 code=%s" % obj.get("code"))
    new_access = _find_field(obj, {"accessToken", "access_token"})
    new_refresh = _find_field(obj, {"refreshToken", "refresh_token"})
    if not new_access or not new_refresh:
        raise RuntimeError("换发响应缺令牌字段")
    exp_in = int(_find_field(obj, {"expiresIn", "expires_in"}) or 2419200)
    ref_exp_in = int(_find_field(obj, {"refreshExpiresIn", "refresh_expires_in"})
                     or 2591999)
    session_state = _find_field(obj, {"sessionState", "session_state"})
    return new_access, new_refresh, exp_in, ref_exp_in, session_state


def _renewal_guard(cfg, force=False):
    """续期守卫：常规剩余 <27 天或 force=True 才换发+写回。

    返回 'success' / 'skipped' / 'failed'。失败留下一触发点、无无限重试；
    force 遇 route_a 过期硬阻断按 failed（由编排层立即弹窗，B2）。
    """
    try:
        remain = _expiry_days(cfg)
        if not force and (remain is None or remain >= 27):
            if remain is None:
                log("renew 跳过：无令牌有效期", tag="renew")
            else:
                log("renew 跳过：剩余 %.2f 天 ≥ 27 天阈值" % remain, tag="renew")
            return "skipped"

        refresh_jwt, key_id = credential_store.read_refresh_token()
        # domain 取状态文件 auth.domain（缺省 www.workbuddy.cn）
        try:
            with open(credential_store.AUTH_FILE, "r", encoding="utf-8-sig") as f:
                st = json.load(f)
            domain = (st.get("auth") or {}).get("domain") or "www.workbuddy.cn"
        except Exception:
            domain = "www.workbuddy.cn"

        new_access, new_refresh, exp_in, ref_exp_in, session_state = _do_exchange(
            cfg, refresh_jwt, domain)

        # 校验权威字段：新令牌异于旧、uid 不变（简化：新 != 旧 refresh）
        if new_refresh == refresh_jwt:
            raise RuntimeError("换发返回令牌与旧令牌相同")
        now_ms = int(time.time() * 1000)
        expires_at = now_ms + exp_in * 1000
        refresh_expires_at = now_ms + ref_exp_in * 1000
        credential_store.write_renewed_session(
            new_access, new_refresh, expires_at, refresh_expires_at, key_id,
            session_state)

        log("renew 令牌续期成功：写回新令牌对，expires +%ds" % exp_in, tag="renew")
        return "success"
    except Exception as e:
        log("renew 令牌续期失败：%s: %s" % (type(e).__name__, e), tag="renew")
        return "failed"
