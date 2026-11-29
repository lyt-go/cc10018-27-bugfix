/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow
}

export type ZeroCredential = {
  credential_no: string
  instrument_id: string
  calibration_item: string
  standard_value: number
  measured_value: number | null
  abs_deviation: number | null
  rel_deviation_pct: number | null
  verdict: string
  spec_limit: string
  source: string
  record_id: number
  status: string
}

export type ZeroRecordBrief = {
  record_id: number
  instrument_id: string
  calibration_item: string
  standard_value: number | null
  measured_value: number | null
  status: string
  verdict: string
  source: string
  duplicate: boolean
  credential_ref_id: number | null
  has_active_credential: boolean
}

export type CalibrationDetail = {
  equipment_id: number
  equipment_no: string
  equipment_status: string
  qualification: string
  qualification_reason: string
  legacy_credential: ZeroCredential | null
  zero_check: {
    instrument_id: string
    eligibility: string
    reason: string
    active_credential: ZeroCredential | null
    credentials: ZeroCredential[]
    zero_records: ZeroRecordBrief[]
    late_records: ZeroRecordBrief[]
  }
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
