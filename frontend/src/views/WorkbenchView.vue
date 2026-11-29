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

    <section v-if="isVerify" class="calibration-panel" data-testid="calibration-panel">
      <span class="calibration-hint">
        验收签收时形成整改期限核定回执，确认验收时核销并同步逾期台账；已签收的验收保留当时依据。
      </span>
    </section>

    <section v-if="isHazard" class="calibration-panel" data-testid="stoppage-form">
      <label class="analysis-form">
        <span>目标隐患</span>
        <strong>{{ selectedHazard ? (selectedHazard['登记编号'] ?? selectedHazard.id) : '未选择' }}</strong>
        <span>停工开始</span>
        <input v-model="stoppageForm.start" type="datetime-local" data-testid="stoppage-start" />
        <span>停工结束</span>
        <input v-model="stoppageForm.end" type="datetime-local" data-testid="stoppage-end" />
        <button class="btn" type="button" data-testid="stoppage-submit" @click="registerStoppage">
          登记获批停工
        </button>
      </label>
      <p class="calibration-hint">先选中一条隐患单再登记；同一起点视为更正，版本号加一，重叠部分只扣一次。</p>
    </section>

    <section v-if="isVerify" class="calibration-panel" data-testid="overdue-ledger">
      <div class="calibration-head">
        <strong>逾期台账</strong>
        <button class="btn ghost" type="button" data-testid="ledger-refresh" @click="reloadLedger">
          刷新台账
        </button>
      </div>
      <table class="data-table">
        <thead>
          <tr><th>台账号</th><th>隐患</th><th>原责任人</th><th>验收结论</th><th>逾期结论</th><th>核定截止</th><th>超期说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in ledger" :key="item.id" :data-testid="`ledger-${item.id}`">
            <td>{{ item.id }}</td>
            <td>{{ item.登记编号 }}</td>
            <td>{{ item.原责任人 }}</td>
            <td>{{ item.验收结论 }}</td>
            <td>{{ item.是否超期 ? `超期 ${item.逾期分钟} 分钟` : '未超期' }}</td>
            <td>{{ item.核定截止 }}</td>
            <td>{{ item.超期说明状态 }}</td>
          </tr>
          <tr v-if="!ledger.length">
            <td colspan="7" class="empty-state">暂无逾期台账记录，确认验收后自动同步</td>
          </tr>
        </tbody>
      </table>
    </section>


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
          <td>{{ row.status }}</td>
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
              v-if="isVerify"
              class="link"
              type="button"
              :data-testid="`calibration-${row.id}`"
              @click="openCalibration(row)"
            >
              查看核定依据
            </button>
            <button
              v-if="isHazard"
              class="link"
              type="button"
              :data-testid="`select-hazard-${row.id}`"
              @click="selectHazard(row)"
            >
              选择登记停工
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
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="calibration" class="modal-backdrop" data-testid="calibration-modal">
      <div class="modal">
        <h3>整改期限核定回执 · {{ calibration.receipt?.回执编号 ?? '预核定' }}</h3>
        <dl class="dag-detail">
          <div><dt>采用规则</dt><dd>{{ calibration.receipt?.采用规则 }}</dd></div>
          <div><dt>回执状态</dt><dd>{{ calibration.receipt?.状态 }}</dd></div>
          <div><dt>原整改期限</dt><dd>{{ calibration.receipt?.原整改期限 }}</dd></div>
          <div><dt>获准停工扣除</dt><dd>{{ calibration.receipt?.扣除分钟 }} 分钟</dd></div>
          <div><dt>重叠扣除</dt><dd>{{ calibration.receipt?.重叠扣除分钟 }} 分钟（只扣一次）</dd></div>
          <div><dt>核定截止 / 逾期阈值</dt><dd>{{ calibration.receipt?.核定截止 }}</dd></div>
          <div><dt>验收开始 / 判定基准</dt><dd>{{ calibration.receipt?.验收开始 }} / {{ calibration.receipt?.判定基准 }}</dd></div>
          <div>
            <dt>逾期结论</dt>
            <dd>
              {{ calibration.receipt?.是否超期 ? `超期 ${calibration.receipt?.逾期分钟} 分钟` : '未超期' }}
            </dd>
          </div>
          <div class="calibration-span"><dt>采用时段版本</dt><dd>{{ (calibration.receipt?.采用时段版本 ?? []).join('、') || '无' }}</dd></div>
        </dl>
        <table v-if="calibration.receipt?.扣除明细?.length" class="data-table">
          <thead><tr><th>来源</th><th>版本</th><th>原时段</th><th>合并后</th><th>批准人</th></tr></thead>
          <tbody>
            <tr v-for="item in calibration.receipt.扣除明细" :key="item.来源">
              <td>{{ item.来源 }}</td><td>{{ item.时段版本 }}</td><td>{{ item.原时段 }}</td>
              <td>{{ item.合并后 }}</td><td>{{ item.批准人 ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="calibration.replay" class="calibration-hint">
          该验收已签收，回执固定为当时采用的核定，不受后续补批时段影响。
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="calibration = null">关闭</button>
          <button
            v-if="calibration.can_continue"
            class="btn primary"
            type="button"
            data-testid="calibration-confirm"
            @click="confirmSelected"
          >
            确认验收并核销回执
          </button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchCalibration,
  fetchOverdueLedger,
  confirmVerify,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { CalibrationResult, OverdueLedgerRow } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isVerify = props.moduleKey === 'rectify_verify'
const isHazard = props.moduleKey === 'hazard_rectify'
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const calibration = ref<(CalibrationResult & { verifyId?: number }) | null>(null)
const stoppageForm = ref({ start: '', end: '' })
const selectedHazard = ref<EntryRow | null>(null)
const ledger = ref<OverdueLedgerRow[]>([])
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
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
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

function selectHazard(row: EntryRow) {
  selectedHazard.value = row
  errorMessage.value = `已选择隐患 ${row['登记编号'] ?? row.id}，登记获批停工后将按重叠合并扣时。`
}

async function registerStoppage() {
  errorMessage.value = ''
  if (!selectedHazard.value) {
    errorMessage.value = '请先在隐患单列表中点击“选择登记停工”。'
    return
  }
  if (!stoppageForm.value.start || !stoppageForm.value.end) {
    errorMessage.value = '请填写停工开始和结束时间。'
    return
  }
  try {
    const result = await applyAction(meta.key, Number(selectedHazard.value.id), '核定停工扣时', {
      停工开始: stoppageForm.value.start,
      停工结束: stoppageForm.value.end,
    })
    if (!result.ok) throw new Error(result.message)
    errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记停工失败'
  }
}

async function openCalibration(row: EntryRow) {
  errorMessage.value = ''
  try {
    calibration.value = {
      ...(await fetchCalibration(Number(row.id))),
      verifyId: Number(row.id),
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核定回执读取失败'
  }
}

async function confirmSelected() {
  errorMessage.value = ''
  const verifyId = calibration.value?.verifyId
  if (!verifyId) return
  try {
    const result = await confirmVerify(verifyId)
    if (!result.ok) throw new Error(result.message)
    calibration.value = null
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认验收失败'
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

async function reloadLedger() {
  if (!isVerify) return
  try {
    ledger.value = await fetchOverdueLedger()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '逾期台账读取失败'
  }
}

onMounted(() => {
  void reload()
  void reloadLedger()
})
</script>
