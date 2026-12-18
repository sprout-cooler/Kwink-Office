"""检查更新接口的负向用例（标准库 unittest，不引入 pytest）。

契约（``GET /api/update-check`` 永远 HTTP 200）：
  成功  { ok:true,  current, latest, hasUpdate, releaseUrl, notes, publishedAt }
  失败  { ok:false, current, reason, message, releaseUrl }
  reason ∈ network | no-release | empty

也就是说上游 404 / 超时 / 断网 / 返回空数据这几种情况下，``check_update()``
必须返回降级对象，**绝不能把异常抛到框架层变成 500**（前端靠 ok:false 降级成
「请到飞牛应用中心更新」）。

打桩只停在网络层：patch ``urllib.request.urlopen``，不改被测函数的签名与结构。
"""
from __future__ import annotations

import io
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# 本文件在 app/server/tests/ 下，确保 app/server 在 sys.path 以便 import app.*
# （与 run_tests.py 的做法一致，避免依赖调用方所在目录）
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import update_check  # noqa: E402


class FakeResponse:
    """``urlopen`` 返回值的替身：只实现 _fetch_latest 用到的 read + 上下文管理器。"""

    def __init__(self, payload: bytes, status: int = 200):
        self._buf = io.BytesIO(payload)
        self.status = status

    def read(self, *args):
        return self._buf.read(*args)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def call_check(**urlopen_kwargs) -> dict:
    """跑一次 check_update，期间把 urlopen 打桩成指定行为。"""
    with mock.patch("urllib.request.urlopen", **urlopen_kwargs) as patched:
        data = update_check.check_update()
    assert patched.called, "被测代码应实际发起一次请求（否则打桩没生效）"
    return data


class CheckUpdateDegradeTest(unittest.TestCase):
    """上游不可用时必须降级返回，而不是抛异常。"""

    def assert_degraded(self, data: dict, reason: str) -> None:
        self.assertIsInstance(data, dict, "降级也要返回契约对象，不能返回 None")
        self.assertFalse(data["ok"], f"应降级为 ok:false，实际 {data}")
        self.assertEqual(data["reason"], reason, f"reason 不符，实际 {data}")
        self.assertTrue(data.get("releaseUrl"), f"降级结果必须带 releaseUrl，实际 {data}")
        self.assertEqual(data["releaseUrl"], update_check.RELEASE_URL)
        self.assertTrue(data.get("message"), f"降级结果必须带可读 message，实际 {data}")

    # ---- 负向用例 1：上游 404 ----
    def test_upstream_404_degrades_to_no_release(self):
        err = urllib.error.HTTPError(update_check.API_URL, 404, "Not Found", None, None)
        data = call_check(side_effect=err)
        self.assert_degraded(data, "no-release")

    # ---- 负向用例 2：上游超时 / 网络错误 ----
    def test_upstream_timeout_degrades_to_network(self):
        data = call_check(side_effect=socket.timeout("timed out"))
        self.assert_degraded(data, "network")

    def test_upstream_connection_error_degrades_to_network(self):
        err = urllib.error.URLError(ConnectionRefusedError(10061, "connection refused"))
        data = call_check(side_effect=err)
        self.assert_degraded(data, "network")

    def test_upstream_500_degrades_to_network(self):
        err = urllib.error.HTTPError(update_check.API_URL, 500, "Internal Server Error", None, None)
        data = call_check(side_effect=err)
        self.assert_degraded(data, "network")

    # ---- 负向用例 3：200 但没有版本号 ----
    def test_upstream_200_empty_object_degrades_to_empty(self):
        data = call_check(return_value=FakeResponse(b"{}"))
        self.assert_degraded(data, "empty")
        self.assertNotIn("latest", data, "降级分支不应带 latest")

    def test_upstream_invalid_json_degrades_to_network(self):
        """响应不是合法 JSON 属于「取不到更新源」，按网络类降级，不能 500。"""
        data = call_check(return_value=FakeResponse(b"<html>502 Bad Gateway</html>"))
        self.assert_degraded(data, "network")

    # ---- 正向对照 ----
    def test_tag_name_computes_has_update(self):
        payload = b'{"tag_name":"v1.0.50","body":"a","created_at":"2026-12-01T00:00:00Z"}'
        with mock.patch.object(update_check, "settings", SimpleNamespace(app_version="1.0.49")):
            data = call_check(return_value=FakeResponse(payload))

        self.assertTrue(data["ok"], f"合法响应应 ok:true，实际 {data}")
        self.assertEqual(data["latest"], "1.0.50", "latest 应去掉 v 前缀")
        self.assertEqual(data["current"], "1.0.49")
        self.assertTrue(data["hasUpdate"], f"1.0.50 > 1.0.49 应判定有更新，实际 {data}")
        self.assertEqual(data["releaseUrl"], update_check.RELEASE_URL)


class ResponseBodyGuardTest(unittest.TestCase):
    """响应体异常：超上限必须快速降级，不做无上限读取。"""

    def test_oversized_body_degrades_to_network(self):
        payload = b"x" * (update_check.BODY_LIMIT + 1)
        data = call_check(return_value=FakeResponse(payload))
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "network")
        self.assertIn("响应过大", data["message"])


class CompareVersionBoundaryTest(unittest.TestCase):
    """版本比较边界：按数字段比较，不是字符串比较。"""

    def test_patch_segment_is_numeric(self):
        self.assertEqual(update_check.compare_version("1.0.10", "1.0.9"), 1)
        self.assertEqual(update_check.compare_version("1.0.9", "1.0.10"), -1)

    def test_missing_segment_defaults_to_zero(self):
        self.assertEqual(update_check.compare_version("0.2", "0.2.0"), 0)

    def test_prefix_and_whitespace_are_ignored(self):
        self.assertEqual(update_check.compare_version(" v1.2.3 ", "1.2.3"), 0)
        self.assertEqual(update_check.compare_version("V2.0.0", "1.9.9"), 1)

    def test_non_ascii_digit_does_not_raise(self):
        """``'²'.isdigit()`` 为 True 但 ``int('²')`` 抛 ValueError（已实测），
        段解析必须只认 ASCII 数字，不能因为上游给了奇怪 tag 就变成解析异常。"""
        self.assertEqual(update_check._segment("²"), 0)
        self.assertEqual(update_check.compare_version("1.0.²", "1.0.1"), -1)


if __name__ == "__main__":
    unittest.main()
