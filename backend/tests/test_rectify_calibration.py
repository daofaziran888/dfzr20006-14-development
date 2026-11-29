"""整改期限核定的场景测试。

复现题目场景：
- 隐患原限 2026-11-29 18:00；
- 矿长批准 15:00~17:00 停工；
- 17:50 验收员开始验收；
- 19:00 到达的更正要求核入一个“起点重叠”的停工时段；
- 验收与更正同时提交时只能按一份核定计算截止与逾期；
- 补批时段可影响尚未办完的核验，已签收的验收保留当时依据。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "backend"))

from app import business_rules as br
from app.services import rectify_layout as layout
from app.services import SERVICES
from app.services.hazard_rectify import HazardRectifyService
from app.services.rectify_verify import RectifyVerifyService
from app.store import store


def _fresh():
    import importlib

    import app.seed

    importlib.reload(app.seed)
    store._tables = {name: [dict(row) for row in rows] for name, rows in app.seed.SEED_ROWS.items()}
    return store


def _make_hazard(**overrides):
    rows = store.rows("hazard_rectify")
    hazard = {
        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "隐患描述": "测试隐患",
        "风险等级": "高风险",
        "整改措施": "停止作业整改",
        "整改期限": "2026-11-29T18:00",
        "登记编号": f"HAZA-T{len(rows) + 1}",
        "负责人": "李安监",
        "mine_id": 1,
    }
    hazard.update(overrides)
    rows.append(hazard)
    return hazard


def _make_verify(hazard, **overrides):
    rows = store.rows("rectify_verify")
    entry = {
        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "对应隐患": hazard["登记编号"],
        "hazard_id": hazard["id"],
        "验收日期": "2026-11-29",
        "验收开始": "2026-11-29T17:50",
        "验收结论": "待复查",
        "复查意见": "",
        "登记编号": f"RECT-H{hazard['id']}",
        "负责人": "李安监",
    }
    entry.update(overrides)
    rows.append(entry)
    return entry


# ---------------------------------------------------------------------------
# 重叠合并 / 扣时
# ---------------------------------------------------------------------------

class TestStoppageDeduction:
    def test_overlapping_break_counted_once(self):
        _fresh()
        hazard = _make_hazard()
        store.rows("hazard_stoppage").extend([
            {"id": 901, "hazard_id": hazard["id"], "停工开始": "2026-11-29T15:00",
             "停工结束": "2026-11-29T17:00", "批准人": "王矿长", "版本": 1,
             "登记编号": "STOP-A", "状态": "获批"},
            # 起点重叠：16:00~18:30，与上一段 16:00~17:00 重叠
            {"id": 902, "hazard_id": hazard["id"], "停工开始": "2026-11-29T16:00",
             "停工结束": "2026-11-29T18:30", "批准人": "王矿长", "版本": 1,
             "登记编号": "STOP-B", "状态": "获批"},
        ])
        result = layout.stoppage_deduction(hazard["id"])
        # 合并后 15:00~18:30 共 210 分钟，而非 120+150=270
        assert result["deduction_minutes"] == 210
        assert result["overlap_minutes"] == 60
        assert result["merged"] == [
            (layout.parse_moment("2026-11-29T15:00"), layout.parse_moment("2026-11-29T18:30"))
        ]

    def test_other_hazard_or_unapproved_not_deducted(self):
        _fresh()
        hazard = _make_hazard()
        store.rows("hazard_stoppage").extend([
            {"id": 903, "hazard_id": hazard["id"], "停工开始": "2026-11-29T15:00",
             "停工结束": "2026-11-29T17:00", "版本": 1, "登记编号": "PENDING", "状态": "待批"},
            {"id": 904, "hazard_id": 9999, "停工开始": "2026-11-29T15:00",
             "停工结束": "2026-11-29T17:00", "版本": 1, "登记编号": "OTHER", "状态": "获批"},
        ])
        result = layout.stoppage_deduction(hazard["id"])
        assert result["deduction_minutes"] == 0


# ---------------------------------------------------------------------------
# 回执内容
# ---------------------------------------------------------------------------

class TestReceipt:
    def test_receipt_writes_overlap_and_threshold(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        # 矿长批准 15:00~17:00
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        receipt = br.calibrate_verify_receipt(verify["id"])["receipt"]
        assert receipt["原整改期限"] == "2026-11-29T18:00"
        assert receipt["扣除分钟"] == 120
        assert receipt["核定截止"] == "2026-11-29T20:00"
        assert receipt["逾期阈值"] == "2026-11-29T20:00"
        # 17:50 开始验收 < 20:00，未超期
        assert receipt["是否超期"] is False
        assert receipt["逾期分钟"] == 0

    def test_uncovered_break_does_not_deduct(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        # 时段起点在验收开始之后，验收开始时尚未获批/未覆盖
        receipt = layout.build_receipt(
            hazard,
            verify_start=layout.parse_moment("2026-11-29T17:50"),
            until=layout.parse_moment("2026-11-29T17:50"),
        )
        # 尚无任何时段，按原期限判定
        assert receipt["扣除分钟"] == 0
        assert receipt["核定截止"] == "2026-11-29T18:00"


def _calibrate(hazard, start, end, **extra):
    """用隐患单上的动作登记批准停工，模拟矿长批文回流。"""
    hazard.update({
        "停工开始": start,
        "停工结束": end,
        "批准时间": extra.get("批准时间", "2026-11-29T12:00"),
        "批准人": "王矿长",
        "批准来源": "矿长签批",
    })
    _, message = HazardRectifyService().run_action(hazard["id"], "核定停工扣时")
    return message


# ---------------------------------------------------------------------------
# 验收签收 / 核销 / 台账
# ---------------------------------------------------------------------------

class TestVerifyCalibrationFlow:
    def test_sign_freezes_receipt(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        entry, message = RectifyVerifyService().run_action(verify["id"], "提交确认")
        assert entry is not None
        assert entry["status"] == "待确认"
        assert entry["核定回执编号"] == f"CAL-H{hazard['id']}-V{verify['id']}"
        assert entry["核定截止"] == "2026-11-29T20:00"

    def test_confirm_write_ledger_and_mark_overdue(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        result = br.confirm_rectify_verify(verify["id"], conclusion="整改合格")
        assert result["ok"] is True
        ledger = result["overdue_ledger"]
        assert ledger["是否超期"] is False
        assert result["receipt"]["状态"] == "已核销"
        assert verify["status"] == "已确认"
        assert verify["逾期台账编号"] == ledger["id"]

    def test_confirm_before_approval_marks_overdue(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard, 验收开始="2026-11-29T19:00")
        result = br.confirm_rectify_verify(verify["id"])
        assert result["receipt"]["是否超期"] is True
        assert result["receipt"]["逾期分钟"] == 60
        assert result["overdue_ledger"]["超期说明状态"] == "待提交"
        # 原责任人据此办理超期说明
        explained = br.submit_overdue_explanation(
            result["overdue_ledger"]["id"], explanation="停工批文迟到", owner="李安监"
        )
        assert explained["ok"] is True
        assert explained["ledger"]["超期说明状态"] == "已提交"


# ---------------------------------------------------------------------------
# 补批时段：影响未办完的核验，不影响已签收
# ---------------------------------------------------------------------------

class TestLateApproval:
    def test_late_approval_updates_unsigned_verify(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        RectifyVerifyService().run_action(verify["id"], "提交确认")  # 签收
        # 19:00 到达起点重叠的更正
        _calibrate(hazard, "2026-11-29T16:00", "2026-11-29T19:30")
        # 未签字前再查看：按最新时段重算，重叠只扣一次
        preview = br.calibrate_verify_receipt(verify["id"])
        assert preview["can_continue"] is True
        receipt = preview["receipt"]
        # 15:00~19:30 共 270 分钟
        assert receipt["扣除分钟"] == 270
        assert receipt["核定截止"] == "2026-11-29T22:30"

    def test_signed_verify_keeps_original_basis(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        br.confirm_rectify_verify(verify["id"])
        # 签收后再到一条很长的更正
        _calibrate(hazard, "2026-11-29T16:00", "2026-11-29T23:00")
        replay = br.calibrate_verify_receipt(verify["id"])
        assert replay["replay"] is True
        assert replay["can_continue"] is False
        # 回执固定为签收时的 20:00，不随补批变动
        assert replay["receipt"]["核定截止"] == "2026-11-29T20:00"

    def test_simultaneous_correction_and_sign_use_one_receipt(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        RectifyVerifyService().run_action(verify["id"], "提交确认")
        # 更正与签字同时办理：先登记更正，再签字
        _calibrate(hazard, "2026-11-29T16:00", "2026-11-29T19:30")
        result = br.confirm_rectify_verify(verify["id"])
        receipt = result["receipt"]
        # 只有一份已核销回执
        active = [
            r for r in store.rows("rectify_calibration")
            if r.get("verify_id") == verify["id"] and r.get("状态") == "已核销"
        ]
        assert len(active) == 1
        assert receipt["扣除分钟"] == 270
        assert receipt["核定截止"] == "2026-11-29T22:30"
        assert receipt["是否超期"] is False

    def test_pending_verify_can_continue_after_late_approval(self):
        _fresh()
        hazard = _make_hazard()
        verify = _make_verify(hazard)
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        _calibrate(hazard, "2026-11-29T16:00", "2026-11-29T19:30")
        # 尚未签字的验收仍可继续处理
        preview = br.calibrate_verify_receipt(verify["id"])
        assert preview["can_continue"] is True
        entry, _ = RectifyVerifyService().run_action(verify["id"], "提交确认")
        assert entry is not None and entry["status"] == "待确认"


# ---------------------------------------------------------------------------
# 逾期列表采用核定截止
# ---------------------------------------------------------------------------

class TestOverdueUsesReceiptThreshold:
    def test_signed_receipt_shifts_threshold(self):
        _fresh()
        hazard = _make_hazard(整改期限="2026-11-28")  # 原期限已过
        verify = _make_verify(hazard, 验收开始="2026-11-29T17:50")
        _calibrate(hazard, "2026-11-29T15:00", "2026-11-29T17:00")
        RectifyVerifyService().run_action(verify["id"], "提交确认")
        overdue_ids = [row["id"] for row in br.check_rectify_overdue()]
        # 签收后阈值延到 2026-11-29 02:00，次日才逾期；当天零点不算逾期
        assert hazard["id"] not in overdue_ids
