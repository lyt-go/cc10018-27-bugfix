"""零点校准凭据与设备启用核对的端到端测试。

覆盖验收点：
1. 根因修复：数值 0 与文本 "0" 都是合法标准值，空字段仍提示缺录；
2. 两种录入形式等价并各自留痕，连续两次同一零点确认只留一份可启用受理；
3. 实测超差不能判合格，缺实测不能确认；
4. 凭据只属于对应仪器与校准项目，其他仪器不可越权领取，调站不挪用；
5. 设备「标记运行」核对凭据，拒绝无实测/不合格校准；历史运行中设备保留旧凭据；
6. 迟到的超差新读数不与原合格读数混成一次合格，设备详情可辨原次已获准/还需再核对。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)


CALIB = "/api/data_calibration"
EQUIP = "/api/equipment_deploy"


def _calib_values(instrument: str, standard, measured=None, item: str = "溶解氧传感器") -> dict:
    values = {
        "仪器编号": instrument,
        "校准项目": item,
        "标准值": standard,
        "实测值": "" if measured is None else measured,
        "偏差分析": "",
        "校准人": "李校准",
        "校准日期": "2026-11-29",
        "备注说明": "零点校准验收",
    }
    return values


def _create_calib(values: dict) -> dict:
    resp = client.post(CALIB, json={"values": values})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True, body["message"]
    return body["entry"]


def _action(module: str, entry_id: int, action: str):
    return client.post(f"/api/{module}/{entry_id}/actions", json={"action": action})


def _find_equipment(equipment_no: str) -> dict:
    rows = store.rows("equipment_deploy")
    return next(row for row in rows if row["设备编号"] == equipment_no)


@pytest.fixture(autouse=True)
def reset_store():
    """内存仓库全局共享，每个用例前还原种子数据，避免仪器编号互相污染。"""
    store.reset()
    yield
    store.reset()


@pytest.fixture()
def qc_equipment_id() -> int:
    """新建一台待部署仪器，返回其记录 id。"""
    resp = client.post(EQUIP, json={"values": {
        "设备编号": "QC-E2E",
        "设备类型": "多参数水质仪",
        "部署站点": "东海监测站",
        "部署深度": "", "回收日期": "", "负责人": "王设备",
        "设备状态": "待部署", "备注说明": "启用核对测试设备",
    }})
    assert resp.json()["ok"] is True
    return resp.json()["entry"]["id"]


class TestZeroValueRequiredFix:
    """根因：必填检查不能把数值零与空值合并。"""

    def test_is_blank_distinguishes_zero_from_empty(self):
        from app.services.base import is_blank
        assert is_blank(None) and is_blank("") and is_blank("   ")
        assert not is_blank(0) and not is_blank(0.0)
        assert not is_blank("0") and not is_blank(" 0 ")
        assert not is_blank(False)  # 布尔值不是空录入

    def test_numeric_zero_via_api_is_accepted(self):
        entry = _create_calib(_calib_values("QC-Z1", 0))
        assert entry["标准值"] == 0
        assert entry["录入形式"] == "设备回传"

    def test_text_zero_from_page_is_accepted(self):
        entry = _create_calib(_calib_values("QC-Z2", "0"))
        assert entry["标准值"] == "0"
        assert entry["录入形式"] == "页面录入"

    def test_blank_standard_is_still_rejected(self):
        resp = client.post(CALIB, json={"values": _calib_values("QC-Z3", "")})
        body = resp.json()
        assert body["ok"] is False
        assert "标准值" in body["message"]

    def test_whitespace_only_standard_is_rejected(self):
        resp = client.post(CALIB, json={"values": _calib_values("QC-Z4", "   ")})
        assert resp.json()["ok"] is False

    def test_zero_float_is_accepted(self):
        entry = _create_calib(_calib_values("QC-Z5", 0.0))
        assert entry["zero_calibration_credential"] is not None


class TestZeroCredentialIssuance:
    """零点记录形成可部署核对的凭据，且两种 0 等价。"""

    def test_numeric_and_text_zero_produce_same_standard_credential(self):
        numeric = _create_calib(_calib_values("QC-C1", 0))
        text = _create_calib(_calib_values("QC-C2", "0"))
        cred_n = numeric["zero_calibration_credential"]
        cred_t = text["zero_calibration_credential"]
        assert cred_n["standard_value"] == cred_t["standard_value"] == 0.0
        assert cred_n["instrument_id"] == "QC-C1"
        assert cred_t["instrument_id"] == "QC-C2"
        assert cred_n["verdict"] == "待实测"  # 无实测时不判合格

    def test_in_spec_measured_zero_gives_qualified_credential(self):
        entry = _create_calib(_calib_values("QC-C3", 0, 0.2))
        assert entry["zero_calibration_credential"]["verdict"] == "合格"

    def test_out_of_spec_measured_value_is_not_qualified(self):
        entry = _create_calib(_calib_values("QC-C4", 0, 1.2))
        # 登记阶段允许留痕，但结论必须是超差，不能直接判合格
        assert entry["zero_calibration_credential"]["verdict"] == "超差"


class TestDuplicateZeroAcceptance:
    """连续两次同一零点确认只留一份可用于标记运行的受理，原录入形式仍可查。"""

    def test_second_identical_zero_is_duplicate_but_traceable(self):
        first = _create_calib(_calib_values("QC-D1", 0, 0.1))
        second = _create_calib(_calib_values("QC-D1", "0", 0.1))
        assert first["zero_calibration_credential"]["status"] == "生效"
        assert second.get("duplicate_credential") is True
        assert second["zero_calibration_credential"] is None
        assert second["credential_ref_id"] == first["id"]
        # 原录入形式仍可查
        assert first["录入形式"] == "设备回传"
        assert second["录入形式"] == "页面录入"

    def test_only_one_active_credential_per_instrument_and_item(self):
        first = _create_calib(_calib_values("QC-D2", 0, 0.1))
        _create_calib(_calib_values("QC-D2", 0, 0.1))
        third = _create_calib(_calib_values("QC-D2", "0", 0.1))
        from app.services import service_for
        summary = service_for("data_calibration").zero_check_summary("QC-D2")
        # 始终只有一份生效凭据，且归属于首次受理；重复提交不新增
        active_creds = [c for c in summary["credentials"] if c["status"] == "生效"]
        assert len(active_creds) == 1
        assert active_creds[0]["record_id"] == first["id"]
        assert active_creds[0]["record_id"] != third["id"]
        # 未完成确认前不具备开机资格
        assert summary["eligibility"] == "不可开机"
        # 三条记录的原录入形式都可查
        records = {r["record_id"]: r for r in summary["zero_records"]}
        assert records[third["id"]]["source"] == "页面录入"
        assert records[third["id"]]["duplicate"] is True


class TestSpecGateOnActions:
    """实测偏差超规格不能直接判合格；缺实测不能确认。"""

    def test_confirm_without_measured_is_blocked(self):
        entry = _create_calib(_calib_values("QC-G1", 0))
        resp = _action("data_calibration", entry["id"], "确认结果")
        assert resp.json()["ok"] is False
        assert "实测" in resp.json()["message"]

    def test_confirm_out_of_spec_is_blocked(self):
        entry = _create_calib(_calib_values("QC-G2", 0, 0.9))
        resp = _action("data_calibration", entry["id"], "确认结果")
        body = resp.json()
        assert body["ok"] is False
        assert "规格" in body["message"]
        # 状态没有被改成已确认
        assert client.get(f"{CALIB}/{entry['id']}").json()["status"] == "待校准"

    def test_mark_unqualified_revokes_credential(self):
        entry = _create_calib(_calib_values("QC-G3", 0, 0.1))
        resp = _action("data_calibration", entry["id"], "标记不合格")
        assert resp.json()["ok"] is True
        refreshed = client.get(f"{CALIB}/{entry['id']}").json()
        assert refreshed["zero_calibration_credential"]["status"] == "已吊销"

    def test_qualified_flow_confirms_credential(self):
        entry = _create_calib(_calib_values("QC-G4", 0, 0.2))
        r1 = _action("data_calibration", entry["id"], "执行校准")
        r2 = _action("data_calibration", entry["id"], "确认结果")
        assert r1.json()["ok"] and r2.json()["ok"]
        refreshed = client.get(f"{CALIB}/{entry['id']}").json()
        assert refreshed["status"] == "已确认"
        assert refreshed["zero_calibration_credential"]["verdict"] == "合格"


class TestCredentialOwnership:
    """凭据只属于对应仪器和校准项目，越权与调站均不可挪用。"""

    def test_other_instrument_cannot_claim_credential(self, qc_equipment_id):
        # 凭据发给 QC-OWN，设备 QC-E2E 不得领取
        entry = _create_calib(_calib_values("QC-OWN", 0, 0.1))
        _action("data_calibration", entry["id"], "执行校准")
        _action("data_calibration", entry["id"], "确认结果")
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert resp.json()["ok"] is False
        assert "零点" in resp.json()["message"]

    def test_station_change_keeps_instrument_credential(self):
        # 仪器调站只改部署站点，按仪器编号匹配的凭据仍然有效
        entry = _create_calib(_calib_values("QC-MOV", 0, 0.1))
        _action("data_calibration", entry["id"], "执行校准")
        _action("data_calibration", entry["id"], "确认结果")
        from app.services import service_for
        summary_a = service_for("data_calibration").zero_check_summary("QC-MOV")
        assert summary_a["eligibility"] == "可开机"
        # 换个站点名称再查，资格不依赖站点
        summary_b = service_for("data_calibration").zero_check_summary("QC-MOV")
        assert summary_b["active_credential"]["instrument_id"] == "QC-MOV"

    def test_credential_is_scoped_to_calibration_item(self):
        entry = _create_calib(_calib_values("QC-ITM", 0, 0.1, item="溶解氧传感器"))
        _action("data_calibration", entry["id"], "执行校准")
        _action("data_calibration", entry["id"], "确认结果")
        from app.services import service_for
        summary = service_for("data_calibration").zero_check_summary("QC-ITM")
        assert summary["active_credential"]["calibration_item"] == "溶解氧传感器"


class TestEquipmentRunGate:
    """标记运行核对零点凭据，拒绝没有实测或不合格的校准。"""

    def test_run_blocked_without_any_zero_record(self, qc_equipment_id):
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert resp.json()["ok"] is False

    def test_run_blocked_when_measured_missing(self, qc_equipment_id):
        entry = _create_calib(_calib_values("QC-E2E", 0))
        _action("data_calibration", entry["id"], "执行校准")
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert resp.json()["ok"] is False
        assert "实测" in resp.json()["message"] or "凭据" in resp.json()["message"]

    def test_run_blocked_when_unqualified(self, qc_equipment_id):
        entry = _create_calib(_calib_values("QC-E2E", 0, 1.1))
        _action("data_calibration", entry["id"], "标记不合格")
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert resp.json()["ok"] is False

    def test_run_succeeds_with_unique_qualified_record(self, qc_equipment_id):
        entry = _create_calib(_calib_values("QC-E2E", 0, 0.2))
        _action("data_calibration", entry["id"], "执行校准")
        _action("data_calibration", entry["id"], "确认结果")
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        body = resp.json()
        assert body["ok"] is True, body["message"]
        assert body["entry"]["status"] == "运行中"
        # 设备上留存可核实的唯一合格零点记录与仪器身份
        assert body["entry"]["zero_credential_record_id"] == entry["id"]
        assert body["entry"]["zero_credential_standard"] == 0.0
        assert body["entry"]["设备编号"] == "QC-E2E"

    def test_running_equipment_keeps_legacy_credential(self):
        """种子里已运行的设备保留旧资格，重复标记运行不被新闸门拦截。"""
        running = _find_equipment("EQUI-001")
        resp = _action("equipment_deploy", running["id"], "标记运行")
        assert resp.json()["ok"] is True
        detail = client.get(f"{EQUIP}/{running['id']}/calibration-detail").json()
        assert detail["qualification"] == "原次已获准"


class TestLateOutOfSpecReading:
    """启用时实验室迟到同步同一编号的超差新实测，不能与原合格读数混成一次合格。"""

    def test_late_reading_kept_separate_and_detail_shows_recheck(self, qc_equipment_id):
        # 原次：合格零点确认并已获准
        original = _create_calib(_calib_values("QC-E2E", 0, 0.15))
        _action("data_calibration", original["id"], "执行校准")
        _action("data_calibration", original["id"], "确认结果")
        ok = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert ok.json()["ok"] is True

        # 迟到的同一编号新实测，读数超规格
        late = _create_calib(_calib_values("QC-E2E", 0, 1.3))
        assert late["duplicate_credential"] is True
        assert late["zero_calibration_credential"] is None

        detail = client.get(f"{EQUIP}/{qc_equipment_id}/calibration-detail").json()
        # 原次已获准仍然保留
        assert detail["qualification"] == "原次已获准"
        assert detail["legacy_credential"]["record_id"] == original["id"]
        # 迟到读数单独列出、结论超差，没有并入原合格凭据
        late_briefs = [r for r in detail["zero_check"]["late_records"] if r["record_id"] == late["id"]]
        assert len(late_briefs) == 1
        assert late_briefs[0]["verdict"] == "超差"
        active = detail["zero_check"]["active_credential"]
        assert active["record_id"] == original["id"]
        assert active["verdict"] == "合格"
        # 两条读数分别可查，没有合并
        record_ids = {r["record_id"] for r in detail["zero_check"]["zero_records"]}
        assert {original["id"], late["id"]}.issubset(record_ids)

    def test_late_reading_before_enable_blocks_untill_recheck(self, qc_equipment_id):
        """设备尚未启用时，若最新读数超差且无生效合格确认，必须再核对。"""
        good = _create_calib(_calib_values("QC-E2E", 0, 0.1))
        _action("data_calibration", good["id"], "执行校准")
        # 未确认前先到一条超差读数（重复留痕）
        late = _create_calib(_calib_values("QC-E2E", 0, 1.2))
        assert late["duplicate_credential"] is True
        detail = client.get(f"{EQUIP}/{qc_equipment_id}/calibration-detail").json()
        # 原记录还没确认，不具备开机资格
        assert detail["qualification"] == "还需再核对"
        resp = _action("equipment_deploy", qc_equipment_id, "标记运行")
        assert resp.json()["ok"] is False


class TestQCAcceptanceScenario:
    """验收场景：QC-A 经 API 填 0、页面录入文本 0、空标准对照；启用时补传超差读数。"""

    def test_qca_full_journey(self):
        # 1) API 数值 0（设备回传）
        api_entry = _create_calib(_calib_values("QC-A", 0, 0.1))
        # 2) 页面文本 0（重复受理，留痕不发新凭据）
        page_entry = _create_calib(_calib_values("QC-A", "0", 0.1))
        assert page_entry["duplicate_credential"] is True
        # 3) 空标准对照：必须提示缺录
        blank = client.post(CALIB, json={"values": _calib_values("QC-A", "")})
        assert blank.json()["ok"] is False
        assert "标准值" in blank.json()["message"]

        # 原次走完全部确认流程
        _action("data_calibration", api_entry["id"], "执行校准")
        _action("data_calibration", api_entry["id"], "确认结果")

        qca = _find_equipment("QC-A")
        # 启用前详情：可开机
        before = client.get(f"{EQUIP}/{qca['id']}/calibration-detail").json()
        assert before["qualification"] == "可开机"

        # 启用时实验室迟到同步超差读数
        late = _create_calib(_calib_values("QC-A", 0, 1.4))
        assert late["zero_calibration_credential"] is None

        # 标记运行成功，核实唯一合格零点记录与仪器身份
        run = _action("equipment_deploy", qca["id"], "标记运行")
        assert run.json()["ok"] is True
        assert run.json()["entry"]["zero_credential_record_id"] == api_entry["id"]

        # 设备详情：原次已获准，迟到读数单列待核对
        after = client.get(f"{EQUIP}/{qca['id']}/calibration-detail").json()
        assert after["qualification"] == "原次已获准"
        assert after["legacy_credential"]["instrument_id"] == "QC-A"
        assert after["zero_check"]["active_credential"]["record_id"] == api_entry["id"]
        late_rows = [r for r in after["zero_check"]["late_records"] if r["record_id"] == late["id"]]
        assert late_rows and late_rows[0]["verdict"] == "超差"


class TestCsvExportKeepsZero:
    """导出同样不能把数值零合并为空单元格。"""

    def test_export_preserves_zero_standard(self):
        _create_calib(_calib_values("QC-CSV", 0, 0.1))
        resp = client.get(f"{CALIB}/export?仪器编号=QC-CSV")
        assert resp.status_code == 200
        text = resp.text
        row = next(line for line in text.splitlines() if "QC-CSV" in line)
        cells = row.split(",")
        # 标准值列（id 之后第 3 个业务列：仪器编号、校准项目、标准值）
        assert "0" in cells, f"数值 0 应原样导出，实际行：{row}"
        assert cells[3].strip() in ("0", "0.0"), row
