"""跨周编写周报不再被 OUT_OF_PERIOD 阻断（v1.0.46，用户实报 bug）。

场景：用户在第二周（如 11-09 那周）编写实际属于第一周（11-02~11-08）的周报。
系统周期由 current_period_start() 自动取当前自然周，用户没有"选目标周"入口，
所以上一周任务必然被判 out_of_period=True，导致导出被拦。

口径（用户拍板 2026-11-30）：
  ① 去掉 OUT_OF_PERIOD 阻断，降级为非阻断提示；校对页高亮保留；
  ② 下周计划未填日期的任务保持原样不推断。
"""
from __future__ import annotations

import unittest
from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.identity import Identity
from app.db.models import Base, Report, Screenshot, TaskItem
from app.modules.weekly_report import review_service as RS


class _DBCase(unittest.TestCase):
    """独立内存库，避开全局测试库的状态污染。"""

    def setUp(self):
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.me = Identity(uid="u1", username="tester", is_admin=False)

    def tearDown(self):
        self.db.close()

    def _report(self, period_start: str) -> Report:
        r = Report(owner_uid="u1", period_start=period_start, status="draft")
        self.db.add(r)
        self.db.commit()
        self.db.refresh(r)
        return r

    def _task(self, report: Report, day: int, title: str = "任务",
              confidence: float = 1.0, out_of_period: bool = True,
              warnings: list[str] | None = None, extra: dict | None = None):
        ph = self.db.query(Screenshot).filter_by(
            report_id=report.id, filename="__manual__"
        ).one_or_none()
        if ph is None:
            ph = Screenshot(
                report_id=report.id, owner_uid="u1", partition="offline_done",
                filename="__manual__", stored_path="", md5="x" * 32, size=0,
                content_type="image/png",
            )
            self.db.add(ph)
            self.db.commit()
            self.db.refresh(ph)
        e = {
            "out_of_period": out_of_period,
            "warnings": (["OUT_OF_PERIOD"] if warnings is None else warnings),
        }
        if extra:
            e.update(extra)
        t = TaskItem(
            owner_uid="u1", screenshot_id=ph.id, partition="offline_done",
            title=title, start_at=f"2026-11-{day:02d}T10:00",
            end_at=f"2026-11-{day:02d}T11:00", weekday=day,
            confidence=confidence, extra=e,
        )
        self.db.add(t)
        self.db.commit()
        return t


class TestCrossWeekExport(_DBCase):
    def test_second_week_writing_first_week_report_not_blocked(self):
        """核心回归：第二周写第一周周报，导出不再被 OUT_OF_PERIOD 拦住。"""
        rep = self._report("2026-11-09")  # 当前自然周（第二周）
        self._task(rep, 2, "任务A-11月2日")  # 实际属于第一周
        self._task(rep, 3, "任务B-11月3日")

        r = RS.export_readiness(self.db, self.me, rep)
        self.assertTrue(r["ready"], f"跨周编写不应阻断导出，实际卡点：{r['reasons']}")
        self.assertNotIn(
            "OUT_OF_PERIOD", [x["code"] for x in r["reasons"]],
            "OUT_OF_PERIOD 不得再作为阻断原因",
        )

    def test_out_of_period_downgraded_to_notice(self):
        """越界任务降级为非阻断提示，文案说明按实际日期导出。"""
        rep = self._report("2026-11-09")
        self._task(rep, 2)
        self._task(rep, 3)

        r = RS.export_readiness(self.db, self.me, rep)
        notices = {n["code"]: n for n in r["notices"]}
        self.assertIn("OUT_OF_PERIOD", notices, "越界应以非阻断提示告知")
        self.assertEqual(notices["OUT_OF_PERIOD"]["count"], 2)
        self.assertIn("不阻断", notices["OUT_OF_PERIOD"]["hint"])

    def test_reviewed_out_of_period_not_noticed(self):
        """已人工确认的越界任务连提示都不再出现（沿用原 reviewed 口径）。"""
        rep = self._report("2026-11-09")
        self._task(rep, 2, extra={"reviewed": True})
        r = RS.export_readiness(self.db, self.me, rep)
        self.assertNotIn("OUT_OF_PERIOD", [n["code"] for n in r["notices"]])

    def test_other_blockers_still_work(self):
        """去掉越界阻断不能削弱其他卡点：低置信度/空标题仍阻断。"""
        rep = self._report("2026-11-09")
        self._task(rep, 2, title="", confidence=0.5, extra={"reviewed": False})
        r = RS.export_readiness(self.db, self.me, rep)
        self.assertFalse(r["ready"])
        codes = [x["code"] for x in r["reasons"]]
        self.assertIn("EMPTY_TITLE", codes)
        self.assertIn("LOW_CONFIDENCE", codes)
        self.assertNotIn("OUT_OF_PERIOD", codes)

    def test_in_period_task_no_notice(self):
        """周期内任务不产生越界提示（避免误报）。"""
        rep = self._report("2026-11-02")  # 周期与任务日期一致
        self._task(rep, 2, out_of_period=False, warnings=[])
        r = RS.export_readiness(self.db, self.me, rep)
        self.assertTrue(r["ready"])
        self.assertNotIn("OUT_OF_PERIOD", [n["code"] for n in r["notices"]])

    def test_logic_error_still_blocks(self):
        """时间解析失败（必填分区）仍阻断 —— 证明只放开了越界这一项。"""
        rep = self._report("2026-11-09")
        self._task(rep, 2, warnings=["DATE_PARSE_FAILED"], out_of_period=False)
        r = RS.export_readiness(self.db, self.me, rep)
        self.assertFalse(r["ready"])
        self.assertIn("TIME_PARSE_FAILED", [x["code"] for x in r["reasons"]])


if __name__ == "__main__":
    unittest.main()
