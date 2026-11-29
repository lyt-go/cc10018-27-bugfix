"""数据校准领域服务。

零点校准凭据（zero_calibration_credential）是可给设备部署核对的受理凭证：
- 标准值为 0 的校准记录才会产生零点凭据；数值 0（设备/API 回传）与文本 "0"（页面录入）
  是同一个合法标准值，空字段仍按缺录处理（根因修复在 base.is_blank）。
- 凭据只属于对应「仪器编号 + 校准项目」，其他仪器不能越权领取，仪器调站也不挪用。
- 同一仪器同一校准项目连续重复提交同一零点确认，只保留一份可用于标记运行的受理，
  原录入形式仍各自留痕可查。
- 实测偏差超过规格不能直接判合格，凭据上必须带实测核对结论。
"""
from __future__ import annotations

import math
from typing import Any

from app.services.base import BaseModuleService, is_blank
from app.store import store

# 零点校准的标准值：两种写法（数值 0 与文本 "0"）表示同一个合法标准值。
ZERO_STANDARD = 0.0
# 允许的最大相对偏差（百分比，按标准值为非零基准换算）；零点按绝对偏差判定。
MAX_ABS_DEVIATION = 0.5
MAX_REL_DEVIATION_PCT = 5.0


def to_float(value: Any) -> float | None:
    """宽松数值解析；空值与不可解析内容返回 None，绝不把缺测当成 0。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def is_zero_standard(value: Any) -> bool:
    """标准值是否为零点：数字 0、0.0 与文本 "0"/"0.0" 等价。"""
    number = to_float(value)
    return number is not None and number == ZERO_STANDARD


def evaluate_spec(standard: float, measured: float | None) -> tuple[str, float | None, float | None]:
    """核对实测值是否在规格内，返回（结论, 绝对偏差, 相对偏差百分比）。"""
    if measured is None:
        return "待实测", None, None
    abs_dev = round(measured - standard, 6)
    if standard == ZERO_STANDARD:
        # 零点无法做相对偏差，按绝对偏差判定。
        within = abs(abs_dev) <= MAX_ABS_DEVIATION
        rel_dev: float | None = None
    else:
        rel_dev = round(abs_dev / standard * 100, 4)
        within = abs(rel_dev) <= MAX_REL_DEVIATION_PCT
    return ("合格" if within else "超差"), abs_dev, rel_dev


class DataCalibrationService(BaseModuleService):
    MODULE = "data_calibration"
    ENTITY = "校准记录"
    OPERATION_TERM = "执行校准"
    LIST_FIELDS = ["仪器编号", "校准项目", "标准值", "实测值", "偏差分析", "校准人", "校准日期", "备注说明"]
    REQUIRED_FIELDS = ["仪器编号", "校准项目", "标准值"]
    STATUS_ORDER = ["待校准", "已校准", "已确认", "不合格"]
    ACTION_RULES = {"执行校准": "已校准", "确认结果": "已确认", "标记不合格": "不合格"}
    NEGATIVE_ACTIONS = ["标记不合格"]

    # ---- 登记：零点凭据签发与重复受理识别 ------------------------------------
    def after_create(self, entry: dict[str, Any], values: dict[str, Any]) -> None:
        entry["录入形式"] = self._entry_source(values.get("标准值"))
        if not is_zero_standard(entry.get("标准值")):
            return
        standard = ZERO_STANDARD
        measured = to_float(entry.get("实测值"))
        verdict, abs_dev, rel_dev = evaluate_spec(standard, measured)
        active = self._active_zero_credential(entry["仪器编号"], entry["校准项目"])
        duplicate = active is not None and is_zero_standard(active.get("标准值"))
        if duplicate:
            # 连续重复的同一零点确认：留痕但不再产生可用于标记运行的受理。
            entry["duplicate_credential"] = True
            entry["credential_ref_id"] = active["id"]
            entry["notice"] = (
                f"同一仪器同一校准项目已有生效零点受理（记录 {active['id']}），"
                "本次确认仅留痕，标记运行仍以原受理为准"
            )
            entry["zero_calibration_credential"] = None
            return
        entry["zero_calibration_credential"] = self._build_credential(entry, standard, measured, verdict)
        entry["notice"] = "零点校准凭据已签发，可用于该仪器对应校准项目的设备启用核对"

    @staticmethod
    def _entry_source(standard_value: Any) -> str:
        """区分设备/API 数值回传与页面文本录入，原录入形式可查。"""
        if isinstance(standard_value, bool):
            return "页面录入"
        if isinstance(standard_value, (int, float)):
            return "设备回传"
        return "页面录入"

    def _build_credential(
        self,
        entry: dict[str, Any],
        standard: float,
        measured: float | None,
        verdict: str,
    ) -> dict[str, Any]:
        _, abs_dev, rel_dev = evaluate_spec(standard, measured)
        return {
            "credential_no": f"ZC-{entry['id']:04d}",
            "instrument_id": entry["仪器编号"],
            "calibration_item": entry["校准项目"],
            "standard_value": standard,
            "measured_value": measured,
            "abs_deviation": abs_dev,
            "rel_deviation_pct": rel_dev,
            "verdict": verdict,
            "spec_limit": (
                f"零点绝对偏差≤{MAX_ABS_DEVIATION}"
                if standard == ZERO_STANDARD
                else f"相对偏差≤{MAX_REL_DEVIATION_PCT}%"
            ),
            "source": entry.get("录入形式"),
            "record_id": entry["id"],
            "status": "生效",
        }

    # ---- 动作：规格闸门与凭据换发/吊销 ---------------------------------------
    def before_action(self, entry: dict[str, Any], action: str, target: str) -> str:
        if action == "确认结果":
            measured = to_float(entry.get("实测值"))
            if measured is None:
                return "缺少实测值，无法确认校准结果；请补传实测读数后再核对"
            standard = to_float(entry.get("标准值"))
            if standard is None:
                return "标准值缺失，无法核对规格"
            verdict, _, _ = evaluate_spec(standard, measured)
            if verdict == "超差":
                return (
                    f"实测偏差已超出规格（{self._spec_text(standard)}），不能判合格，"
                    "请改走「标记不合格」并重新校准"
                )
        if action == "执行校准":
            measured = to_float(entry.get("实测值"))
            if measured is not None and is_zero_standard(entry.get("标准值")):
                verdict, _, _ = evaluate_spec(ZERO_STANDARD, measured)
                if verdict == "超差":
                    return f"零点实测读数{measured}超出规格（绝对偏差≤{MAX_ABS_DEVIATION}），不能按合格受理"
        return ""

    def after_action(self, entry: dict[str, Any], action: str, target: str) -> None:
        if action == "确认结果":
            self._refresh_credential(entry)
        elif action == "标记不合格":
            # 凭据随不合格结论吊销；标记运行只能再等新的合格受理。
            if entry.get("zero_calibration_credential"):
                entry["zero_calibration_credential"]["status"] = "已吊销"
                entry["notice"] = "零点校准凭据已随不合格结论吊销，设备启用需重新核对零点"
        elif action == "执行校准":
            self._refresh_credential(entry)

    def _refresh_credential(self, entry: dict[str, Any]) -> None:
        """实测值补传/状态推进后，按当前读数重算凭据结论；超差不签发合格凭据。"""
        if not is_zero_standard(entry.get("标准值")):
            return
        if entry.get("duplicate_credential"):
            return
        measured = to_float(entry.get("实测值"))
        verdict, _, _ = evaluate_spec(ZERO_STANDARD, measured)
        if verdict == "超差":
            entry["zero_calibration_credential"] = None
            entry["notice"] = "新实测读数超出规格，原零点受理不再具备启用资格，需重新校准"
            return
        entry["zero_calibration_credential"] = self._build_credential(entry, ZERO_STANDARD, measured, verdict)
        if verdict == "合格":
            entry["notice"] = "实测核对合格，零点校准凭据生效，可用于设备启用"
        else:
            entry["notice"] = "零点标准已受理，等待实测读数完成规格核对"

    # ---- 查询：供设备部署核对 -------------------------------------------------
    def _rows(self) -> list[dict[str, Any]]:
        return store.rows(self.MODULE)

    def _active_zero_credential(self, instrument_id: str, calibration_item: str) -> dict[str, Any] | None:
        """找到该仪器该项目当前唯一生效的零点凭据对应的记录。"""
        for row in self._rows():
            cred = row.get("zero_calibration_credential")
            if not cred:
                continue
            if cred.get("status") != "生效":
                continue
            if row.get("仪器编号") == instrument_id and row.get("校准项目") == calibration_item:
                return row
        return None

    @staticmethod
    def _spec_text(standard: float) -> str:
        if standard == ZERO_STANDARD:
            return f"零点绝对偏差≤{MAX_ABS_DEVIATION}"
        return f"相对偏差≤{MAX_REL_DEVIATION_PCT}%"

    def zero_check_summary(self, instrument_id: str) -> dict[str, Any]:
        """设备详情/启用前核对：返回该仪器全部零点校准记录与开机资格判断。"""
        zero_rows = [
            row for row in self._rows()
            if row.get("仪器编号") == instrument_id and is_zero_standard(row.get("标准值"))
        ]
        credentials = [
            row["zero_calibration_credential"]
            for row in zero_rows
            if row.get("zero_calibration_credential")
        ]
        active = [c for c in credentials if c.get("status") == "生效"]
        # 迟到的新实测：凭据签发之后才出现的同仪器零点记录（尤其超差/不合格）。
        late_records: list[dict[str, Any]] = []
        for row in zero_rows:
            cred = row.get("zero_calibration_credential")
            if cred and cred.get("status") == "生效":
                issued_id = cred.get("record_id")
                for other in zero_rows:
                    if other["id"] == issued_id:
                        continue
                    if other["id"] > issued_id:
                        late_records.append(self._record_brief(other))
        if active:
            unique = active[0]
            active_row = self._active_zero_credential(instrument_id, unique["calibration_item"])
            confirmed = bool(active_row and active_row.get("status") == "已确认")
            if unique.get("verdict") == "合格" and confirmed:
                eligibility = "可开机"
                reason = (
                    f"存在唯一生效零点凭据 {unique['credential_no']}（标准值 {unique['standard_value']}，"
                    f"结论：{unique['verdict']}，记录 {unique['record_id']} 已确认）"
                )
                if late_records:
                    reason += "；另有迟到的新实测记录，未并入本次合格凭据，需逐条再核对"
            else:
                unique = None
                eligibility = "不可开机"
                reason = "零点凭据尚未完成确认或实测核对，不能作为启用依据"
        else:
            unique = None
            eligibility = "不可开机"
            if not zero_rows:
                reason = "该仪器没有零点校准记录，缺少可核对的零点凭据"
            else:
                reason = "零点记录均未形成生效合格凭据（待实测、超差或已吊销），需重新校准"
        return {
            "instrument_id": instrument_id,
            "eligibility": eligibility,
            "reason": reason,
            "active_credential": unique,
            "credentials": credentials,
            "zero_records": [self._record_brief(row) for row in zero_rows],
            "late_records": late_records,
        }

    @staticmethod
    def _record_brief(row: dict[str, Any]) -> dict[str, Any]:
        measured = to_float(row.get("实测值"))
        standard = to_float(row.get("标准值"))
        verdict = "待实测"
        if measured is not None and standard is not None:
            verdict, _, _ = evaluate_spec(standard, measured)
        if row.get("status") == "不合格":
            verdict = "超差"
        return {
            "record_id": row["id"],
            "instrument_id": row.get("仪器编号"),
            "calibration_item": row.get("校准项目"),
            "standard_value": standard,
            "measured_value": measured,
            "status": row.get("status"),
            "verdict": verdict,
            "source": row.get("录入形式"),
            "duplicate": bool(row.get("duplicate_credential")),
            "credential_ref_id": row.get("credential_ref_id"),
            "has_active_credential": bool(
                row.get("zero_calibration_credential")
                and row["zero_calibration_credential"].get("status") == "生效"
            ),
        }
