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

    <div class="table-scroll"><table class="data-table">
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
            <!-- 预警发布：进入详情页查看来源链与缺口（修复“详情页找不到雨量”） -->
            <button
              v-if="meta.key === 'early_warning'"
              class="link link-strong"
              type="button"
              :data-testid="`warning-detail-${row.id}`"
              @click="openWarningDetail(row)"
            >
              来源详情/回查
            </button>
            <!-- 降雨记录：跳转到续办单工作台 -->
            <button
              v-if="meta.key === 'rainfall_record'"
              class="link link-strong"
              type="button"
              data-testid="goto-orders"
              @click="router.push('/rainfall_source_order')"
            >
              雨量来源续办单
            </button>
            <!-- 续办单：用原号补回真实原雨量行 -->
            <button
              v-if="meta.key === 'rainfall_source_order'"
              class="link link-strong"
              type="button"
              :data-testid="`restore-${row.id}`"
              @click="openRestore(row)"
            >
              原号补回雨量
            </button>
            <button
              v-if="meta.key === 'rainfall_source_order'"
              class="link"
              type="button"
              :data-testid="`order-warning-${row.id}`"
              @click="openLinkedWarning(row)"
            >
              查看关联预警
            </button>
            <!-- 现场检查：逐段撤回核定 -->
            <button
              v-if="meta.key === 'site_inspect' && segmentsOf(row).length"
              class="link link-strong"
              type="button"
              :data-testid="`segments-${row.id}`"
              @click="openSegments(row)"
            >
              路段核定/撤回
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 续办单：原号补回 RN-736 等真实原雨量行 -->
    <div v-if="restoreTarget" class="modal-backdrop" data-testid="restore-modal" @click.self="restoreTarget = null">
      <form class="modal" @submit.prevent="submitRestore">
        <h3>原号补回雨量 · {{ restoreForm['雨量记录编号'] }}</h3>
        <p class="modal-hint">
          只能按续办单锁定的「{{ restoreForm['关联隐患点'] }} / {{ restoreForm['监测站点'] }} /
          {{ restoreForm['小时时段'] }}」补核；邻站编号（如 RN-738）不能替代原关联。
        </p>
        <label v-for="field in restoreFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="restoreForm[field]" :data-testid="`restore-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="restoreTarget = null">取消</button>
          <button class="btn primary" data-testid="submit-restore" type="submit" :disabled="restoring">
            {{ restoring ? '补回中…' : '按原号补回并补核' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 现场检查：路段核定明细与逐段撤回 -->
    <div v-if="segmentTarget" class="modal-backdrop" data-testid="segment-modal" @click.self="segmentTarget = null">
      <div class="modal modal-wide">
        <h3>路段核定 · {{ segmentTarget['检查记录编号'] || segmentTarget.id }}</h3>
        <p class="modal-hint">撤回只影响所选路段；其余已核路段仍可支持各自范围，服务端发布核验按最新状态执行。</p>
        <table class="data-table segment-modal-table">
          <thead>
            <tr><th>路段</th><th>状态</th><th>撤回留痕</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="seg in segmentsOf(segmentTarget)" :key="String(seg['路段编号'])" :data-segment-id="String(seg['路段编号'])">
              <td>
                <strong>{{ seg['路段编号'] }}</strong><br />
                <small>{{ seg['路段名称'] }}</small>
              </td>
              <td>
                <span :class="String(seg['状态']) === '已撤回' ? 'seg-withdrawn' : 'seg-approved'">
                  {{ seg['状态'] }}
                </span>
              </td>
              <td>
                <template v-if="String(seg['状态']) === '已撤回'">
                  {{ seg['撤回时间'] }}<br /><small>{{ seg['撤回原因'] }}</small>
                </template>
                <template v-else>—</template>
              </td>
              <td>
                <button
                  v-if="String(seg['状态']) !== '已撤回'"
                  class="link link-danger"
                  type="button"
                  :data-testid="`withdraw-${seg['路段编号']}`"
                  :disabled="withdrawingId === String(seg['路段编号'])"
                  @click="withdrawSegmentRow(seg)"
                >
                  {{ withdrawingId === String(seg['路段编号']) ? '撤回中…' : '撤回该段核定' }}
                </button>
                <span v-else class="muted-text">已撤回</span>
              </td>
            </tr>
          </tbody>
        </table>
        <label class="create-field" style="margin-top: 12px;">
          <span>撤回原因（可选）</span>
          <input v-model="segmentReason" data-testid="withdraw-reason" placeholder="例如：复查依据不足，撤回该段核定" />
        </label>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="segmentTarget = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="notice-message">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text" data-testid="error-message">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  restoreOrderRainfall,
  runAction as applyAction,
  withdrawSegment,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

// 模板中读取种子数据里的结构化明细（核定路段等），统一按记录字典访问。
function asRecord(row: EntryRow): Record<string, any> {
  return row as unknown as Record<string, any>
}

const router = useRouter()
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
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function flashNotice(message: string) {
  noticeMessage.value = message
  window.setTimeout(() => {
    if (noticeMessage.value === message) noticeMessage.value = ''
  }, 6000)
}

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
    flashNotice(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow, params: Record<string, unknown> = {}) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, params)
    if (!result.ok) throw new Error(result.message)
    flashNotice(result.message)
    await reload()
    // 若路段弹窗开着，同步其中的行状态。
    if (segmentTarget.value && segmentTarget.value.id === row.id) {
      segmentTarget.value = rows.value.find((item) => item.id === row.id) ?? segmentTarget.value
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function openWarningDetail(row: EntryRow) {
  const code = asRecord(row)['预警编号'] ? String(asRecord(row)['预警编号']) : String(row.id)
  void router.push(`/warning/${encodeURIComponent(code)}`)
}

function openLinkedWarning(row: EntryRow) {
  const code = String(asRecord(row)['关联预警编号'] ?? '')
  if (code) void router.push(`/warning/${encodeURIComponent(code)}`)
}

// ── 续办单：原号补回 ─────────────────────────────────────────────
const restoreTarget = ref<EntryRow | null>(null)
const restoring = ref(false)
const restoreForm = ref<Record<string, string>>({})
const restoreFields = ['雨量记录编号', '关联隐患点', '监测站点', '小时时段', '小时雨量', '日累计雨量', '降雨强度', '触发阈值', '记录人', '记录日期', '备注说明']

function openRestore(row: EntryRow) {
  const rec = asRecord(row)
  restoreTarget.value = row
  restoreForm.value = {
    雨量记录编号: String(rec['原雨量记录编号'] ?? ''),
    关联隐患点: String(rec['隐患点编号'] ?? ''),
    监测站点: String(rec['原监测站点'] ?? ''),
    小时时段: String(rec['原时段'] ?? ''),
    小时雨量: '',
    日累计雨量: '',
    降雨强度: '暴雨',
    触发阈值: '50mm',
    记录人: String(rec['经办人'] ?? '值班员'),
    记录日期: '2026-12-04',
    备注说明: '原站找回，按原号补回原小时雨量',
  }
  errorMessage.value = ''
}

async function submitRestore() {
  if (!restoreTarget.value) return
  restoring.value = true
  errorMessage.value = ''
  try {
    const result = await restoreOrderRainfall(Number(restoreTarget.value.id), restoreForm.value)
    if (!result.ok) throw new Error(result.message)
    restoreTarget.value = null
    flashNotice(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '原号补回失败'
  } finally {
    restoring.value = false
  }
}

// ── 现场检查：路段明细与撤回 ─────────────────────────────────────
const segmentTarget = ref<EntryRow | null>(null)
const segmentReason = ref('')
const withdrawingId = ref('')

function segmentsOf(row: EntryRow): Record<string, any>[] {
  const value = asRecord(row)['核定路段明细']
  return Array.isArray(value) ? (value as Record<string, any>[]) : []
}

function openSegments(row: EntryRow) {
  segmentTarget.value = row
  segmentReason.value = ''
  errorMessage.value = ''
}

async function withdrawSegmentRow(seg: Record<string, any>) {
  if (!segmentTarget.value) return
  const segmentId = String(seg['路段编号'] ?? '')
  withdrawingId.value = segmentId
  errorMessage.value = ''
  try {
    const result = await withdrawSegment(
      Number(segmentTarget.value.id),
      segmentId,
      segmentReason.value.trim() || '现场检查撤回该段核定',
    )
    if (!result.ok) throw new Error(result.message)
    flashNotice(result.message)
    await reload()
    const updated = rows.value.find((item) => item.id === segmentTarget.value?.id)
    if (updated) segmentTarget.value = updated
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '路段撤回失败'
  } finally {
    withdrawingId.value = ''
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
    if (segmentTarget.value) {
      segmentTarget.value = rows.value.find((item) => item.id === segmentTarget.value?.id) ?? null
    }
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.link-strong { font-weight: 700; }
.link-danger { color: #b42318; }
.notice-text { color: #166534; font-weight: 600; }
.muted-text { color: var(--muted, #64748b); font-size: 12px; }
.modal-hint { font-size: 12px; color: var(--muted, #50665e); line-height: 1.7; background: #f2f5f0; border-radius: 8px; padding: 8px 10px; }
.modal-wide { width: min(860px, 100%); }
.segment-modal-table { margin-top: 8px; }
.seg-approved { background: #e7f4ec; color: #166534; border-radius: 6px; padding: 2px 8px; font-size: 12px; white-space: nowrap; }
.seg-withdrawn { background: #fdecec; color: #b42318; border-radius: 6px; padding: 2px 8px; font-size: 12px; white-space: nowrap; }
</style>
