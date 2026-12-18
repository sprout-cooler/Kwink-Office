"""检查更新：服务端代理 Gitee releases/latest（零依赖，只用标准库）。

为什么必须走后端：
  1. 前端只连自己（相对路径），避免 CORS 与 CSP connect-src 放宽；
  2. 局域网 IP 是非安全上下文，浏览器对混合内容/跨域的限制更严；
  3. Gitee 接口偶发超时/限流时，由后端统一转成「友好降级」而不是前端报错白屏。

更新源（已实测公开仓库免 token 返回 200）：
  GET https://gitee.com/api/v5/repos/{owner}/{repo}/releases/latest
  → { tag_name, body, created_at, ... }

契约（GET /api/update-check，浏览器拿到的扁平对象）：
  成功  { ok:true,  current, latest, hasUpdate, releaseUrl, notes, publishedAt }
  失败  { ok:false, current, reason, message, releaseUrl }
失败同样返回 HTTP 200：前端据此降级为「请到飞牛应用中心更新」，不是报错。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .config import settings

# owner/repo 与发行版页地址是常量，不依赖上游返回字段（上游改字段也不影响引导地址）
GITEE_OWNER = "cool_fashion_palace_2514978304"
GITEE_REPO = "Kwink-Office"
REPO_URL = f"https://gitee.com/{GITEE_OWNER}/{GITEE_REPO}"
RELEASE_URL = f"{REPO_URL}/releases"
API_URL = f"https://gitee.com/api/v5/repos/{GITEE_OWNER}/{GITEE_REPO}/releases/latest"

TIMEOUT_SEC = 6
NOTES_LIMIT = 1500
# 响应体上限：发行版元数据只有几 KB（实测现网 2820 字节），上游异常返回大页面时据此快速失败
BODY_LIMIT = 512 * 1024


def normalize(version: Any) -> str:
    """去掉前缀 v / 首尾空白（上游 tag 常写作 v1.0.49）。"""
    return str(version if version is not None else "").strip().lstrip("vV").strip()


def compare_version(a: Any, b: Any) -> int:
    """只比数字段（逐段比大小），预发布后缀不参与判断。

    返回 1 / 0 / -1，语义同 (a > b) - (a < b)。
    """
    pa = normalize(a).split(".")
    pb = normalize(b).split(".")
    for i in range(max(len(pa), len(pb))):
        x = _segment(pa[i] if i < len(pa) else "")
        y = _segment(pb[i] if i < len(pb) else "")
        if x != y:
            return 1 if x > y else -1
    return 0


def _segment(part: str) -> int:
    """取段内前导 ASCII 数字：'49-rc1' → 49，'x' → 0。

    只认 ASCII 0-9：str.isdigit() 对 '²' 这类字符同样返回 True，
    而 int('²') 会抛 ValueError（已实测），用 isdigit 判断会让「上游给了奇怪 tag」
    变成解析异常而不是一次正常的版本比较。
    """
    digits = ""
    for ch in part:
        if ch < "0" or ch > "9":
            break
        digits += ch
    return int(digits) if digits else 0


def truncate(text: Any) -> str:
    s = str(text if text is not None else "").strip()
    return s[: NOTES_LIMIT - 1] + "…" if len(s) > NOTES_LIMIT else s


def _fetch_latest() -> dict:
    """请求 Gitee 最新发行版；失败抛异常，由 check_update 统一转成降级返回。"""
    req = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "omnioffice-update-check",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:  # noqa: S310 —— 常量 https 地址
        raw = resp.read(BODY_LIMIT + 1)
    if len(raw) > BODY_LIMIT:
        raise ValueError("更新源响应过大")
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise ValueError("更新源返回的不是 JSON 对象")
    return data


def check_update() -> dict:
    """检查更新；**任何异常都转成 ok:false 的正常返回，绝不抛到框架层变 500**。"""
    current = normalize(settings.app_version)
    try:
        data = _fetch_latest()
        latest = normalize(data.get("tag_name") or data.get("name"))
        if not latest:
            return {
                "ok": False,
                "current": current,
                "reason": "empty",
                "message": "更新源没有返回版本号。",
                "releaseUrl": RELEASE_URL,
            }
        return {
            "ok": True,
            "current": current,
            "latest": latest,
            "hasUpdate": compare_version(latest, current) > 0,
            "releaseUrl": RELEASE_URL,
            "notes": truncate(data.get("body")),
            "publishedAt": str(data.get("created_at") or data.get("released_at") or ""),
        }
    except urllib.error.HTTPError as e:
        if e.code == 404:
            reason, message = "no-release", "更新源上还没有正式发布记录。"
        else:
            reason, message = "network", f"无法连接更新服务（HTTP {e.code}）。"
        return {
            "ok": False,
            "current": current,
            "reason": reason,
            "message": message,
            "releaseUrl": RELEASE_URL,
        }
    except Exception as e:  # noqa: BLE001 —— 超时/断网/解析失败一律降级
        return {
            "ok": False,
            "current": current,
            "reason": "network",
            "message": f"无法连接更新服务（{type(e).__name__}: {e}）。",
            "releaseUrl": RELEASE_URL,
        }
