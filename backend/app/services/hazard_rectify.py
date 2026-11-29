"""隐患整改领域服务：下达整改时核定加班停工，并维护获准停工计时。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services import rectify_layout as layout
from app.services.base import BaseModuleService
from app.store import store


class HazardRectifyService(BaseModuleService):
    MODULE = "hazard_rectify"
    ENTITY = "隐患单"
    OPERATION_TERM = "下达整改"
    LIST_FIELDS = ["隐患描述", "风险等级", "整改措施", "整改期限", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["隐患描述", "风险等级", "整改措施"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"下达整改": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    # ---------------------------------------------------------------- helpers
    def approved_break(self, hazard_id: int) -> dict[str, Any]:
        """该隐患当前累计的获准停工净时长（重叠只算一次）。"""
        deduction = layout.stoppage_deduction(hazard_id)
        return {
            "hazard_id": hazard_id,
            "扣除分钟": deduction["deduction_minutes"],
            "重叠分钟": deduction["overlap_minutes"],
            "时段数": len(deduction["stoppages"]),
            "采用时段版本": deduction["versions"],
            "时段": [
                {
                    "id": row.get("id"),
                    "登记编号": row.get("登记编号"),
                    "版本": row.get("版本", 1),
                    "停工开始": row.get("停工开始"),
                    "停工结束": row.get("停工结束"),
                    "批准人": row.get("批准人"),
                    "状态": row.get("状态"),
                }
                for row in deduction["stoppages"]
            ],
        }

    # ---------------------------------------------------------------- actions
    def run_action(
        self,
        entry_id: int,
        action: str,
        *,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "核定停工扣时":
            # 时段从动作入参读取，避免为了登记停工先去改隐患单字段；
            # 入参缺省时回落到隐患单上已有的停工字段。
            payload = {
                key: entry[key]
                for key in ("停工开始", "停工结束", "批准时间", "批准人", "批准来源", "停工说明")
                if key in entry
            }
            payload.update({
                key: value for key, value in (values or {}).items() if value not in (None, "")
            })
            return self._calibrate_break(entry, payload)

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if action == "下达整改":
            # 下达后立即给出“原期限 + 已获批停工”的核定概况，便于安排验收
            summary = self.approved_break(entry_id)
            entry["获准停工扣除分钟"] = summary["扣除分钟"]
            entry["采用时段版本"] = "、".join(summary["采用时段版本"]) or "无"
        return entry, f"{self.ENTITY}已{action}"

    def _calibrate_break(
        self, entry: dict[str, Any], payload: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        """新增/更正同一隐患的批准停工时段，并登记到隐患单。"""
        hazard_id = int(entry.get("id", 0))
        start, end, approved_at = self._candidate_break(payload)
        if start is None or end is None:
            return None, "缺少停工开始/停工结束时间，未登记批准停工"
        if end <= start:
            return None, "停工结束必须晚于停工开始，未登记批准停工"

        row = self._upsert_stoppage(payload, hazard_id, start, end, approved_at)
        summary = self.approved_break(hazard_id)
        entry["获准停工扣除分钟"] = summary["扣除分钟"]
        entry["采用时段版本"] = "、".join(summary["采用时段版本"]) or "无"
        entry["停工时段登记编号"] = row["登记编号"]
        overlapped = summary["重叠分钟"] > 0
        return entry, (
            f"已登记批准停工 {row['登记编号']} v{row['版本']}"
            f"（{row['停工开始']}~{row['停工结束']}）；"
            f"该隐患累计扣时 {summary['扣除分钟']} 分钟"
            + ("，重叠部分只扣一次" if overlapped else "")
        )

    def _candidate_break(
        self, entry: dict[str, Any]
    ) -> tuple[datetime | None, datetime | None, datetime | None]:
        raw_start = entry.get("停工开始")
        raw_end = entry.get("停工结束")
        try:
            start = layout.parse_moment(raw_start) if raw_start else None
        except ValueError:
            start = None
        try:
            end = layout.parse_moment(raw_end) if raw_end else None
        except ValueError:
            end = None
        approved_raw = entry.get("批准时间")
        try:
            approved_at = layout.parse_moment(approved_raw) if approved_raw else None
        except ValueError:
            approved_at = None
        return start, end, approved_at

    def _upsert_stoppage(
        self,
        entry: dict[str, Any],
        hazard_id: int,
        start: datetime,
        end: datetime,
        approved_at: datetime | None,
    ) -> dict[str, Any]:
        """同一起点视为对原时段的更正，版本号加一；否则新增一条获批时段。"""
        rows = store.rows("hazard_stoppage")
        existing = next(
            (
                row for row in rows
                if int(row.get("hazard_id", 0)) == hazard_id
                and layout.parse_moment(row.get("停工开始")) == start
            ),
            None,
        )
        stamp = layout.format_moment(approved_at or datetime.now())
        if existing is not None:
            existing["停工结束"] = layout.format_moment(end)
            existing["版本"] = int(existing.get("版本", 1)) + 1
            existing["批准时间"] = stamp
            existing["状态"] = "获批"
            return existing
        row = {
            "id": max((int(item.get("id", 0)) for item in rows), default=0) + 1,
            "hazard_id": hazard_id,
            "施工区域": entry.get("隐患描述", ""),
            "停工开始": layout.format_moment(start),
            "停工结束": layout.format_moment(end),
            "批准人": entry.get("批准人") or "王矿长",
            "批准来源": entry.get("批准来源") or "矿长签批",
            "批准时间": stamp,
            "版本": 1,
            "登记编号": f"STOP-H{hazard_id}-{len(rows) + 1}",
            "状态": "获批",
            "备注说明": entry.get("停工说明", ""),
        }
        rows.append(row)
        return row

    # ------------------------------------------------------------- snapshots
    def domain_snapshot(self) -> dict[str, Any]:
        snapshot = super().domain_snapshot()
        summary = [
            self.approved_break(int(row.get("id", 0)))
            for row in store.rows(self.MODULE)
        ]
        snapshot["approved_stoppage"] = {
            "hazards_with_break": sum(1 for item in summary if item["扣除分钟"]),
            "total_deducted_minutes": sum(item["扣除分钟"] for item in summary),
        }
        return snapshot
