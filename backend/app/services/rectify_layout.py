"""整改期限核定：获准停工计时的重叠合并、扣时计算与核定回执生成。

规则要点
--------
1. 只有覆盖该隐患且状态为「获批」的停工时段才参与扣时。
2. 多个时段重叠时，重叠部分只扣一次（按合并后的区间计算）。
3. 扣时后的截止时间 = 原整改期限 + 获准停工净时长，得到「核定截止」。
4. 逾期阈值取「核定截止」；判定基准取验收开始时间（或调用方指定的更正生效点）。
5. 回执一经签收（核销）即固定，补批时段只能重算尚未办完的核定。
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

from app.store import store

DATETIME_LAYOUTS = ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S")


def parse_moment(value: Any, *, end_of_day: bool = False) -> datetime:
    """把种子/入参里的时间统一解析为 datetime。

    纯日期按当天 00:00 解析；作为“期限”使用时调用方传 end_of_day=True，
    按当日 23:59 处理，保持原系统“日期即期限”的语义。
    """
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        raise ValueError("时间为空")
    for layout in DATETIME_LAYOUTS:
        try:
            return datetime.strptime(text, layout)
        except ValueError:
            continue
    parsed_date = date.fromisoformat(text)
    return datetime.combine(parsed_date, time(23, 59) if end_of_day else time(0, 0))


def format_moment(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M")


def hazard_deadline(hazard: dict[str, Any]) -> datetime:
    """隐患的原定整改期限。"""
    return parse_moment(hazard.get("整改期限"), end_of_day=True)


def approved_stoppages(hazard_id: int, *, until: datetime | None = None) -> list[dict[str, Any]]:
    """返回覆盖该隐患的获批停工时段，按开始时间排序。

    until 用于“只采用在某一时点之前已生效的更正”：补批时段只影响之后才办理的核定。
    """
    rows = [
        row for row in store.rows("hazard_stoppage")
        if int(row.get("hazard_id", 0)) == int(hazard_id)
        and row.get("状态") == "获批"
        and str(row.get("停工开始") or "").strip()
        and str(row.get("停工结束") or "").strip()
    ]
    if until is not None:
        rows = [
            row for row in rows
            if parse_moment(row.get("批准时间") or row.get("停工开始")) <= until
        ]
    rows.sort(key=lambda row: (row.get("停工开始"), int(row.get("id", 0))))
    return rows


def merge_intervals(intervals: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """合并重叠/首尾相接的区间，保证重叠部分只计一次。"""
    ordered = sorted((start, end) for start, end in intervals if end > start)
    merged: list[tuple[datetime, datetime]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def stoppage_deduction(
    hazard_id: int, *, until: datetime | None = None
) -> dict[str, Any]:
    """计算该隐患可扣除的停工净时长（重叠只扣一次）。"""
    rows = approved_stoppages(hazard_id, until=until)
    raw = [
        (parse_moment(row["停工开始"]), parse_moment(row["停工结束"]))
        for row in rows
    ]
    merged = merge_intervals(raw)
    total = sum((end - start for start, end in merged), timedelta())
    # 仍被上层判为重叠的时段单独提示，便于回执说明重算原因
    raw_total = sum((end - start for start, end in raw), timedelta())
    overlap = raw_total - total
    return {
        "stoppages": rows,
        "merged": merged,
        "deduction": total,
        "deduction_minutes": int(total.total_seconds() // 60),
        "overlap_minutes": int(overlap.total_seconds() // 60),
        "versions": sorted({
            f"{row.get('登记编号') or row.get('id')}@v{row.get('版本', 1)}" for row in rows
        }),
    }


def build_receipt(
    hazard: dict[str, Any],
    *,
    verify_start: datetime,
    base: datetime | None = None,
    until: datetime | None = None,
) -> dict[str, Any]:
    """按当前获批时段生成一份核定结果（不落库）。

    base 为判定基准，默认取验收开始时间；更正场景可传入更正生效点。
    until 限定只采用该时点之前已生效的批文，用于保护已签收的验收。
    """
    deadline = hazard_deadline(hazard)
    deduction = stoppage_deduction(int(hazard.get("id", 0)), until=until)
    calibrated_deadline = deadline + deduction["deduction"]
    reference = base or verify_start
    overdue = reference > calibrated_deadline
    overdue_minutes = (
        int((reference - calibrated_deadline).total_seconds() // 60) if overdue else 0
    )
    if deduction["merged"]:
        rule = (
            "采用覆盖该隐患的获批停工时段，重叠部分只扣一次；"
            "核定截止=原整改期限+获准停工净时长"
        )
    else:
        rule = "无覆盖该隐患的获批停工时段，按原整改期限判定；未覆盖的时段不扣时"
    details: list[dict[str, Any]] = []
    for row, (m_start, m_end) in zip(
        deduction["stoppages"], _align_merged(deduction["stoppages"], deduction["merged"])
    ):
        details.append({
            "来源": str(row.get("登记编号") or row.get("id")),
            "时段版本": f"v{row.get('版本', 1)}",
            "原时段": f"{format_moment(parse_moment(row['停工开始']))}"
                      f"~{format_moment(parse_moment(row['停工结束']))}",
            "合并后": f"{format_moment(m_start)}~{format_moment(m_end)}",
            "批准人": row.get("批准人"),
        })
    return {
        "原整改期限": format_moment(deadline),
        "扣除分钟": deduction["deduction_minutes"],
        "扣除明细": details,
        "核定截止": format_moment(calibrated_deadline),
        "验收开始": format_moment(verify_start),
        "判定基准": format_moment(reference),
        "逾期阈值": format_moment(calibrated_deadline),
        "是否超期": overdue,
        "逾期分钟": overdue_minutes,
        "采用时段版本": deduction["versions"],
        "重叠扣除分钟": deduction["overlap_minutes"],
        "采用规则": rule,
    }


def _align_merged(
    rows: list[dict[str, Any]], merged: list[tuple[datetime, datetime]]
) -> list[tuple[datetime, datetime]]:
    """把每个来源时段映射到覆盖它的合并区间，便于回执展示“原时段→合并后”。"""
    aligned: list[tuple[datetime, datetime]] = []
    for row in rows:
        start = parse_moment(row["停工开始"])
        end = parse_moment(row["停工结束"])
        span = next(
            ((m_start, m_end) for m_start, m_end in merged if m_start <= start and end <= m_end),
            (start, end),
        )
        aligned.append(span)
    return aligned


def next_receipt_id() -> tuple[int, str]:
    rows = store.rows("rectify_calibration")
    new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
    return new_id, f"CAL-{new_id}"


def record_receipt(
    hazard: dict[str, Any],
    *,
    verify_id: int | None,
    receipt: dict[str, Any],
    status: str,
    kind: str,
    owner: str,
    signed_at: datetime | None = None,
    remark: str = "",
) -> dict[str, Any]:
    """把一份核定回执落库，回执编号按隐患+验收编号编排。"""
    rows = store.rows("rectify_calibration")
    new_id, default_no = next_receipt_id()
    if verify_id:
        default_no = f"CAL-H{int(hazard.get('id', 0))}-V{verify_id}"
    now = signed_at or datetime.now()
    entry = {
        "id": new_id,
        "hazard_id": int(hazard.get("id", 0)),
        "verify_id": verify_id,
        "回执编号": default_no,
        **receipt,
        "状态": status,
        "生成方式": kind,
        "负责人": owner,
        "签收时间": format_moment(signed_at) if signed_at else None,
        "更新时间": format_moment(now),
        "备注说明": remark,
    }
    rows.append(entry)
    return entry


def active_receipt(hazard_id: int, *, statuses: tuple[str, ...] = ("待核销",)) -> dict[str, Any] | None:
    candidates = [
        row for row in store.rows("rectify_calibration")
        if int(row.get("hazard_id", 0)) == int(hazard_id) and row.get("状态") in statuses
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda row: int(row.get("id", 0)))


def write_overdue_ledger(
    hazard: dict[str, Any],
    *,
    verify_id: int,
    verify_conclusion: str,
    receipt: dict[str, Any],
    owner: str,
    confirmed_at: datetime | None = None,
) -> dict[str, Any]:
    """验收确认时把逾期结论同步到逾期台账，供原责任人办理超期说明。"""
    rows = store.rows("overdue_ledger")
    existing = next(
        (row for row in rows if int(row.get("verify_id") or 0) == int(verify_id)), None
    )
    now = format_moment(confirmed_at or datetime.now())
    if existing is None:
        existing = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "hazard_id": int(hazard.get("id", 0)),
            "verify_id": int(verify_id),
        }
        rows.append(existing)
    existing.update({
        "校准回执编号": receipt.get("回执编号"),
        "登记编号": hazard.get("登记编号"),
        "对应隐患": receipt.get("回执编号") and hazard.get("登记编号"),
        "原责任人": hazard.get("负责人") or owner,
        "验收结论": verify_conclusion,
        "是否超期": bool(receipt.get("是否超期")),
        "逾期分钟": int(receipt.get("逾期分钟", 0)),
        "核定截止": receipt.get("核定截止"),
        "逾期阈值": receipt.get("逾期阈值"),
        "确认时间": now,
        "更新时间": now,
    })
    if receipt.get("是否超期"):
        existing.setdefault("超期说明状态", "待提交")
        if existing.get("超期说明状态") not in ("已提交", "已审核"):
            existing["超期说明状态"] = "待提交"
    else:
        existing["超期说明状态"] = "无需说明"
    return existing
