# -*- coding: utf-8 -*-
"""从 payload.py 拆分：HTTP 客户端。"""

import json
import time
import urllib.error
import urllib.request

def post(url, token, uid, domain, headers, body=None):
    """body 缺省 b"{}"（签到调用语义不变），兑换传 JSON 字节。"""
    req = urllib.request.Request(url,
                                 data=body if body is not None else b"{}",
                                 method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.getcode(), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, "ERR:" + str(e)

def post_stream(url, token, uid, domain, headers, body, on_line):
    """流式 POST：逐行回调 on_line(line)，用于 SSE 读到 [DONE] 收尾。

    仅 chat/completions 激活链路使用；复用已冻结的 urllib，零新增 import。
    on_line 返回 True 表示提前停止（如读到 [DONE]）。返回 HTTP 码。
    """
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            code = r.getcode()
            for raw in r:
                if on_line(raw.decode("utf-8", "replace").rstrip("\r\n")):
                    break
            return code
    except urllib.error.HTTPError as e:
        e.read()
        return e.code
    except Exception:
        return 0

def _resp_data(text):
    """从响应体取 data 对象；解析失败或缺失一律视为空对象（收敛预检/复核两处）。"""
    try:
        return (json.loads(text) or {}).get("data") or {}
    except Exception:
        return {}

def get(url, token, uid, domain, headers, timeout=15, retries=0, backoff=0.0):
    """GET 变体（活跃度取数）：与 post() 同鉴权头，无 body。

    code 语义与 post() 一致——200 正常、HTTP 错码原样、网络错 0。
    retries/backoff 仅对网络错（except Exception，code==0）生效：失败后等
    backoff 秒重试至多 retries 次；HTTPError（含 4xx/5xx）与成功立即返回，
    不重试。默认 retries=0 与改前行为逐字一致。仅用于只读探测，写操作禁用。
    """
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("X-User-Id", uid)
    req.add_header("X-Domain", domain)
    req.add_header("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        if name.lower() not in ("content-type", "x-domain"):
            req.add_header(name, value)
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.getcode(), r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except Exception as e:
            if attempt >= retries:
                return 0, "ERR:" + str(e)
            time.sleep(backoff)

__all__ = ["post", "get", "post_stream", "_resp_data"]
