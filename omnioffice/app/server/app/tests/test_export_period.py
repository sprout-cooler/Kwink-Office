"""导出周期按任务实际日期校正（v1.0.47 用户实报严重 bug）。

现象：今天是 11-30（周一），用户补写 11-23~11-29 那周周报，
导出的文件名和表格日期都变成 11-30~12-06（今天所在周）。

根因：report.period_start 由 get_or_create_current_report() 按"今天所在周"创建，
导出文件名（report_display_name）与表格日期（fill_weekly_report）都直接用它。

口径（用户拍板 2026-11-30「导出时按任务日期自动校正」）：
  - 扫描线下工作任务实际日期，取众数周（周一）作实际周期；
  - 平局取最早周；无有效日期回落 report.period_start；
  - 只影响导出产物，不改 DB report.period_start。
"""
from __future__ import annotations

import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.identity import Identity
from app.db.models import Base, Report, Setting
from app.modules.weekly_report.export_service import (
    _period_from_artifact_name,
    report_display_name,
    resolve_effective_period,
)
from app.modules.weekly_report.fill import FillItem


class TestResolveEffectivePeriod(unittest.TestCase):
    def setUp(self):
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        self.me = Identity(uid="u1", username="tester", is_admin=False)
        # 批次是"今天所在周" 11-30，但内容是上一周
        self.report = Report(owner_uid="u1", period_start="2026-11-30", status="draft")
        self.db.add(self.report)
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _items(self, *dates: str) -> list[FillItem]:
        return [FillItem(weekday=1, title=f"任务{i}", start_at=d) for i, d in enumerate(dates)]

    # --- 核心场景 --------------------------------------------------------
    def test_crossweek_correction(self):
        """核心回归：11-30 批次 + 11-23~11-27 任务 → 实际周期 11-23。"""
        items = self._items("2026-11-23T10:00", "2026-11-24T10:00", "2026-11-27T10:00")
        got = resolve_effective_period(self.db, self.me, self.report, items)
        self.assertEqual(got, "2026-11-23")

    def test_name_and_table_use_effective_period(self):
        """产物文件名也用校正后的周期，不是批次周期。"""
        items = self._items("2026-11-23T10:00", "2026-11-25T10:00")
        period = resolve_effective_period(self.db, self.me, self.report, items)
        name = report_display_name("墨晓", period)
        self.assertEqual(name, "周报_墨晓_2026-11-23_2026-11-29")
        self.assertNotIn("2026-11-30", name)

    # --- 边界 ------------------------------------------------------------
    def test_majority_wins(self):
        """多数任务所在周为准（3:1）。"""
        items = self._items(
            "2026-11-23T10:00", "2026-11-24T10:00", "2026-11-25T10:00",  # 11-23 周 x3
            "2026-11-30T10:00",  # 11-30 周 x1
        )
        self.assertEqual(
            resolve_effective_period(self.db, self.me, self.report, items), "2026-11-23"
        )

    def test_tie_picks_earliest(self):
        """平局取最早周（保守：宁可归到内容实际所在周）。"""
        items = self._items("2026-11-23T10:00", "2026-11-30T10:00")
        self.assertEqual(
            resolve_effective_period(self.db, self.me, self.report, items), "2026-11-23"
        )

    def test_no_dates_falls_back(self):
        """无有效任务日期 → 回落 report.period_start（不臆测）。"""
        items = self._items("", "not-a-date")
        self.assertEqual(
            resolve_effective_period(self.db, self.me, self.report, items), "2026-11-30"
        )
        self.assertEqual(resolve_effective_period(self.db, self.me, self.report, []), "2026-11-30")

    def test_sunday_belongs_to_its_week(self):
        """周日任务归一到所在周周一（11-29 → 11-23）。"""
        items = self._items("2026-11-29T10:00")
        self.assertEqual(
            resolve_effective_period(self.db, self.me, self.report, items), "2026-11-23"
        )

    def test_does_not_mutate_report(self):
        """只影响导出，不改数据库 report.period_start。"""
        items = self._items("2026-11-23T10:00")
        resolve_effective_period(self.db, self.me, self.report, items)
        self.assertEqual(self.report.period_start, "2026-11-30")


class TestPeriodFromArtifactName(unittest.TestCase):
    def test_parse_correct_name(self):
        self.assertEqual(
            _period_from_artifact_name("周报_墨晓_2026-11-23_2026-11-29"), "2026-11-23"
        )

    def test_parse_bad_range_rejected(self):
        """不是周一→周日的不认（避免把别的日期格式误当周期）。"""
        self.assertEqual(_period_from_artifact_name("周报_墨晓_2026-11-24_2026-11-30"), "")
        self.assertEqual(_period_from_artifact_name("周报_墨晓_2026-11-23_2026-11-25"), "")

    def test_parse_no_match(self):
        self.assertEqual(_period_from_artifact_name("随便一个名字"), "")
        self.assertEqual(_period_from_artifact_name(""), "")


if __name__ == "__main__":
    unittest.main()
