"""整改验收领域服务：签收时形成整改期限核定回执，确认时核销并同步逾期台账。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services import rectify_layout as layout
from app.services.base import BaseModuleService
from app.store import store


class RectifyVerifyService(BaseModuleService):
    MODULE = "rectify_verify"
    ENTITY = "验收记录"
    OPERATION_TERM = "确认验收"
    LIST_FIELDS = ["对应隐患", "验收日期", "验收结论", "复查意见", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["对应隐患", "验收日期", "验收结论"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认验收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    # ---------------------------------------------------------------- helpers
    def _hazard_for(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        hazard_id = entry.get("hazard_id")
        if hazard_id is None:
            registration = str(entry.get("对应隐患", ""))
            match = next(
                (row for row in store.rows("hazard_rectify")
                 if str(row.get("登记编号", "")) == registration),
                None,
            )
            return match
        return store.find("hazard_rectify", int(hazard_id))

    def _verify_start(self, entry: dict[str, Any], fallback: datetime | None = None) -> datetime:
        raw = entry.get("验收开始") or entry.get("验收日期")
        try:
            return layout.parse_moment(raw)
        except ValueError:
            return fallback or datetime.now()

    def receipt_for(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        """读取该验收已签收的核定回执。"""
        receipt = layout.active_receipt(
            int(entry.get("hazard_id") or 0),
            statuses=("待核销", "已核销"),
        )
        if receipt is not None and int(receipt.get("verify_id") or 0) == int(entry.get("id", 0)):
            return receipt
        verify_id = int(entry.get("id", 0))
        hits = [
            row for row in store.rows("rectify_calibration")
            if int(row.get("verify_id") or 0) == verify_id
        ]
        if not hits:
            return None
        # 已核销的取最后一份；未签收但已有草稿回执的取最新草稿
        confirmed = [row for row in hits if row.get("状态") == "已核销"]
        if confirmed:
            return max(confirmed, key=lambda row: int(row.get("id", 0)))
        return max(hits, key=lambda row: int(row.get("id", 0)))

    def preview(self, entry_id: int) -> dict[str, Any] | None:
        """计算当前验收在“此刻”会采用的核定，供页面展示截止依据（不落库）。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        hazard = self._hazard_for(entry)
        if hazard is None:
            return None
        signed = self.receipt_for(entry)
        if signed and signed.get("状态") == "已核销":
            return signed
        receipt = layout.build_receipt(hazard, verify_start=self._verify_start(entry))
        return {
            "回执编号": "预核定",
            "hazard_id": int(hazard.get("id", 0)),
            "verify_id": int(entry.get("id", 0)),
            **receipt,
            "状态": "未签收",
            "生成方式": "实时核算",
        }

    def _sign(self, entry: dict[str, Any], hazard: dict[str, Any]) -> dict[str, Any]:
        """签收（提交确认）：形成并固定一份核定回执。"""
        receipt = layout.build_receipt(hazard, verify_start=self._verify_start(entry))
        return layout.record_receipt(
            hazard,
            verify_id=int(entry.get("id", 0)),
            receipt=receipt,
            status="待核销",
            kind="验收签收",
            owner=str(entry.get("负责人") or hazard.get("负责人") or ""),
            remark=str(entry.get("复查意见") or ""),
        )

    def _refresh(
        self, receipt: dict[str, Any], entry: dict[str, Any], hazard: dict[str, Any]
    ) -> dict[str, Any]:
        """尚未办完的核定按最新获批时段重算，回执编号保持不变（同一份核定）。"""
        fresh = layout.build_receipt(hazard, verify_start=self._verify_start(entry))
        for key, value in fresh.items():
            receipt[key] = value
        receipt["更新时间"] = layout.format_moment(datetime.now())
        return receipt

    def _mark_basis(self, entry: dict[str, Any], receipt: dict[str, Any]) -> None:
        """把截止依据平铺到验收记录上，列表和详情都不用二次请求。"""
        entry["核定回执编号"] = receipt["回执编号"]
        entry["扣除分钟"] = receipt.get("扣除分钟", 0)
        entry["核定截止"] = receipt.get("核定截止")
        entry["逾期阈值"] = receipt.get("逾期阈值")
        entry["判定基准"] = receipt.get("判定基准")
        entry["是否超期"] = bool(receipt.get("是否超期"))
        entry["逾期分钟"] = int(receipt.get("逾期分钟", 0))
        entry["采用时段版本"] = "、".join(receipt.get("采用时段版本") or []) or "无"

    # ----------------------------------------------------------------- actions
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
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        hazard = self._hazard_for(entry)
        if action == "撤回记录":
            self._void_pending(entry)
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}已{action}"

        if hazard is None:
            return None, f"{self.ENTITY}未关联有效的隐患单，无法核定整改期限"

        if action == "提交确认":
            if entry.get("status") in ("已确认",):
                return None, "已签收的验收保留当时采用的核定依据，不再改写"
            self._void_pending(entry)
            receipt = self._sign(entry, hazard)
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["abnormal"] = False
            self._mark_basis(entry, receipt)
            return entry, (
                f"{self.ENTITY}已签收，核定回执 {receipt['回执编号']}："
                f"核定截止 {receipt['核定截止']}，是否超期：{'是' if receipt['是否超期'] else '否'}"
            )

        if action == "确认验收":
            receipt = self.receipt_for(entry)
            if receipt is None or receipt.get("状态") != "待核销":
                receipt = self._sign(entry, hazard)
            else:
                # 尚未办完的核验：签字时按最新获批时段再算一次（同一份回执）
                receipt = self._refresh(receipt, entry, hazard)
            receipt["状态"] = "已核销"
            receipt["签收时间"] = receipt.get("签收时间") or layout.format_moment(datetime.now())
            receipt["更新时间"] = layout.format_moment(datetime.now())
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = bool(receipt.get("是否超期"))
            self._mark_basis(entry, receipt)
            ledger = layout.write_overdue_ledger(
                hazard,
                verify_id=int(entry.get("id", 0)),
                verify_conclusion=str(entry.get("验收结论", "")),
                receipt=receipt,
                owner=str(entry.get("负责人") or ""),
            )
            entry["逾期台账编号"] = ledger["id"]
            return entry, (
                f"{self.ENTITY}已确认，回执 {receipt['回执编号']} 已核销；"
                f"逾期台账{'已同步：超期 ' + str(receipt['逾期分钟']) + ' 分钟，原责任人需办理超期说明' if receipt['是否超期'] else '已同步：未超期'}"
            )

        return super().run_action(entry_id, action, values=values)

    def _void_pending(self, entry: dict[str, Any]) -> None:
        """签收前的实时核算不落库；重新签收时把上一份未核销回执作废。"""
        for row in store.rows("rectify_calibration"):
            if int(row.get("verify_id") or 0) == int(entry.get("id", 0)) and row.get("状态") == "待核销":
                row["状态"] = "已作废"
                row["更新时间"] = layout.format_moment(datetime.now())
