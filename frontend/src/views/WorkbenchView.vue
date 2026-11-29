<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            {{ row.status }}
            <span v-if="meta.key === 'data_calibration' && row.录入形式" class="source-tag" :data-testid="`source-${row.id}`">
              {{ row.录入形式 }}
            </span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="meta.key === 'equipment_deploy'"
              class="link"
              type="button"
              data-testid="open-zero-check"
              @click="openCalibrationDetail(row)"
            >
              零点核对
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" />
        </label>
        <p v-if="meta.key === 'data_calibration'" class="form-hint">
          标准值填数值 0 或文本 0 均为合法零点；留空将提示缺少必填字段。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="calibrationDetail" class="modal-backdrop" data-testid="zero-check-modal">
      <div class="modal">
        <h3>设备零点校准核对 · {{ calibrationDetail.equipment_no }}</h3>
        <p class="form-hint">设备当前状态：{{ calibrationDetail.equipment_status }}</p>
        <article class="qual-card" :data-qualification="calibrationDetail.qualification">
          <strong data-testid="qualification">{{ qualificationText(calibrationDetail.qualification) }}</strong>
          <span>{{ calibrationDetail.qualification_reason }}</span>
        </article>

        <div v-if="calibrationDetail.legacy_credential" class="detail-block">
          <h4>原次已获准凭据</h4>
          <p>
            凭据号 {{ calibrationDetail.legacy_credential.credential_no }} ｜
            仪器编号 {{ calibrationDetail.legacy_credential.instrument_id }} ｜
            标准值 {{ calibrationDetail.legacy_credential.standard_value }} ｜
            结论 {{ calibrationDetail.legacy_credential.verdict }}
          </p>
        </div>

        <div v-if="calibrationDetail.zero_check.active_credential" class="detail-block">
          <h4>唯一生效零点凭据</h4>
          <p>
            凭据号 {{ calibrationDetail.zero_check.active_credential.credential_no }} ｜
            记录 #{{ calibrationDetail.zero_check.active_credential.record_id }} ｜
            标准值 {{ calibrationDetail.zero_check.active_credential.standard_value }} ｜
            实测值 {{ calibrationDetail.zero_check.active_credential.measured_value ?? '待实测' }} ｜
            结论 {{ calibrationDetail.zero_check.active_credential.verdict }} ｜
            录入形式 {{ calibrationDetail.zero_check.active_credential.source }}
          </p>
        </div>

        <div class="detail-block">
          <h4>该仪器全部零点记录</h4>
          <table class="data-table inner-table">
            <thead>
              <tr><th>记录</th><th>校准项目</th><th>标准值</th><th>实测值</th><th>录入形式</th><th>状态</th><th>核对结论</th><th>备注</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in calibrationDetail.zero_check.zero_records" :key="item.record_id" :data-testid="`zero-record-${item.record_id}`">
                <td>#{{ item.record_id }}</td>
                <td>{{ item.calibration_item }}</td>
                <td>{{ item.standard_value ?? '—' }}</td>
                <td>{{ item.measured_value ?? '待实测' }}</td>
                <td>{{ item.source }}</td>
                <td>{{ item.status }}</td>
                <td :data-verdict="item.verdict">{{ item.verdict }}</td>
                <td>
                  <span v-if="item.duplicate" class="source-tag">重复受理（引用 #{{ item.credential_ref_id }}）</span>
                  <span v-else-if="item.has_active_credential">生效凭据</span>
                </td>
              </tr>
              <tr v-if="!calibrationDetail.zero_check.zero_records.length">
                <td colspan="8" class="empty-state">该仪器暂无零点校准记录</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="calibrationDetail.zero_check.late_records.length" class="detail-block">
          <h4>迟到的新实测（未并入原合格凭据，需逐条再核对）</h4>
          <ul>
            <li v-for="item in calibrationDetail.zero_check.late_records" :key="item.record_id" data-testid="late-record">
              记录 #{{ item.record_id }}：标准值 {{ item.standard_value }}，实测值 {{ item.measured_value ?? '待实测' }}，
              结论 <strong :data-verdict="item.verdict">{{ item.verdict }}</strong>
            </li>
          </ul>
        </div>

        <div class="page-actions">
          <button class="btn primary" type="button" @click="calibrationDetail = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="notice-message">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadCalibrationDetail,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { CalibrationDetail, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const calibrationDetail = ref<CalibrationDetail | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function openCalibrationDetail(row: EntryRow) {
  errorMessage.value = ''
  try {
    calibrationDetail.value = await loadCalibrationDetail(Number(row.id))
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '零点核对信息读取失败'
  }
}

function qualificationText(qualification: string): string {
  if (qualification === '可开机') return '✓ 可开机：存在唯一合格零点凭据'
  if (qualification === '原次已获准') return '✓ 原次已获准：保留启用时核准的凭据'
  return '✗ 还需再核对：缺少实测或校准不合格'
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
