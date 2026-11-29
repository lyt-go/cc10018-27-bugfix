"""设备部署领域服务。

「标记运行」是设备启用动作，启用前必须核对该仪器（设备编号即仪器编号）的零点校准凭据：
- 凭据由数据校准模块签发，只属于对应仪器编号与校准项目，其他仪器不能越权领取，
  仪器调站不挪用原凭据（按仪器编号匹配，与部署站点无关）。
- 拒绝没有实测（待实测）或不合格/超差的校准；没有唯一生效合格凭据不得标记运行。
- 已处于「运行中」的历史设备保留旧凭据与运行资格，不因新规则被追溯打断。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_calibration import DataCalibrationService
from app.store import store


class EquipmentDeployService(BaseModuleService):
    MODULE = "equipment_deploy"
    ENTITY = "设备记录"
    OPERATION_TERM = "确认部署"
    LIST_FIELDS = ["设备编号", "设备类型", "部署站点", "部署深度", "回收日期", "负责人", "设备状态", "备注说明"]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "部署站点"]
    STATUS_ORDER = ["待部署", "已部署", "运行中", "已回收"]
    ACTION_RULES = {"确认部署": "已部署", "标记运行": "运行中", "回收设备": "已回收"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action == "标记运行" and entry.get("status") != "运行中":
            block = self._check_zero_credential(entry)
            if block:
                return None, block
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    @staticmethod
    def _check_zero_credential(entry: dict[str, Any]) -> str:
        """启用闸门：必须存在唯一生效、实测合格且属于本仪器的零点凭据。"""
        calibration = DataCalibrationService()
        summary = calibration.zero_check_summary(str(entry["设备编号"]))
        if summary["eligibility"] != "可开机":
            return f"标记运行被拒：{summary['reason']}"
        cred = summary["active_credential"]
        # 越权保护：凭据仪器身份必须与本设备一致。
        if cred["instrument_id"] != entry["设备编号"]:
            return "标记运行被拒：零点凭据仪器编号与本设备不符，禁止越权领取"
        if cred["verdict"] != "合格":
            return f"标记运行被拒：零点凭据结论为「{cred['verdict']}」，缺少实测合格结论"
        entry["zero_credential_no"] = cred["credential_no"]
        entry["zero_credential_record_id"] = cred["record_id"]
        entry["zero_credential_standard"] = cred["standard_value"]
        return ""

    def calibration_detail(self, entry_id: int) -> dict[str, Any]:
        """设备详情的开机资格视图：原次已获准还是还需再核对，逐项可辨。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return {}
        calibration = DataCalibrationService()
        summary = calibration.zero_check_summary(str(entry["设备编号"]))
        already_running = entry.get("status") == "运行中"
        if already_running:
            # 历史已通过设备保留旧资格：展示其原次受理，不被迟到读数改写。
            credential_no = entry.get("zero_credential_no")
            legacy = {
                "credential_no": credential_no,
                "record_id": entry.get("zero_credential_record_id"),
                "standard_value": entry.get("zero_credential_standard"),
                "instrument_id": entry["设备编号"],
                "verdict": "合格",
                "status": "生效",
            } if credential_no else None
            qualification = "原次已获准"
            if credential_no:
                qualification_reason = "设备已在运行中，保留启用时核准的零点凭据"
            else:
                qualification_reason = "设备为历史已通过设备，保留原运行资格，不追溯适用新零点闸门"
        else:
            legacy = None
            qualification = "可开机" if summary["eligibility"] == "可开机" else "还需再核对"
            qualification_reason = summary["reason"]
        return {
            "equipment_id": entry["id"],
            "equipment_no": entry["设备编号"],
            "equipment_status": entry.get("status"),
            "qualification": qualification,
            "qualification_reason": qualification_reason,
            "legacy_credential": legacy,
            "zero_check": summary,
        }
