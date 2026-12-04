<template>
  <section class="page warning-detail" data-testid="warning-detail-page">
    <header class="page-head">
      <div>
        <p class="back-link"><RouterLink to="/early_warning">← 返回预警发布工作台</RouterLink></p>
        <h2>预警详情 · {{ code }}</h2>
        <p class="page-desc">
          按原编号回查同次研判的全部触发来源：雨量原行、站点/隐患点/时段身份、现场路段核定与续办回传状态。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="audit-reload" type="button" :disabled="loading" @click="reload">
          {{ loading ? '核验中…' : '刷新来源核验' }}
        </button>
      </div>
    </header>

    <p v-if="state === 'error'" class="alert alert-error" role="alert" data-testid="audit-error">
      {{ errorMessage }}
      <button class="btn ghost" type="button" @click="reload">重试</button>
    </p>
    <p v-else-if="state === 'loading'" class="status-line" role="status">正在读取预警来源链…</p>

    <template v-else-if="data">
      <!-- 预警主信息 -->
      <article class="detail-card" data-testid="warning-main">
        <div class="detail-title-row">
          <h3>{{ warning.预警编号 }} <span class="level-badge">{{ warning.预警等级 }}</span></h3>
          <span class="status-badge" :data-status="String(warning.status)">{{ warning.status }}</span>
        </div>
        <dl class="detail-grid">
          <div><dt>隐患点</dt><dd>{{ warning.隐患点 ?? '—' }}</dd></div>
          <div><dt>影响范围</dt><dd>{{ warning.影响范围 ?? '—' }}</dd></div>
          <div><dt>发布范围</dt><dd>{{ warning.发布范围 ?? '—' }}</dd></div>
          <div><dt>发布人 / 时间</dt><dd>{{ warning.发布人 ?? '—' }} ｜ {{ warning.发布时间 || '尚未发布' }}</dd></div>
          <div class="span-2"><dt>备注</dt><dd>{{ warning.备注说明 ?? '—' }}</dd></div>
          <div v-if="confirmation" class="span-2 confirm-box" data-testid="formal-confirmation">
            <dt>续办单正式确认材料</dt>
            <dd>
              {{ confirmation['续办单编号'] }} 已回传：{{ confirmation['雨量记录编号'] }}
              ｜ {{ confirmation['监测站点'] }} ｜ {{ confirmation['原时段'] }}
              ｜ 小时雨量 {{ confirmation['小时雨量'] }}
              ｜ 确认人 {{ confirmation['确认人'] }} ｜ {{ confirmation['确认时间'] }}
            </dd>
          </div>
        </dl>
      </article>

      <!-- 发布核验结论 -->
      <article
        class="verdict-banner"
        :class="audit.publishable ? 'verdict-ok' : 'verdict-blocked'"
        data-testid="publish-verdict"
      >
        <strong>{{ audit.publishable ? '发布核验通过：当前触发材料齐备且身份一致' : '发布核验未通过：存在阻断项，确认发布将被服务端拒绝' }}</strong>
        <ul v-if="audit.blockers.length" class="blocker-list" data-testid="blocker-list">
          <li v-for="(item, idx) in audit.blockers" :key="idx">{{ item }}</li>
        </ul>
        <ul v-else class="blocker-list">
          <li>所有触发来源均解析到真实材料，雨量身份与续办回传、现场路段状态均有效。</li>
        </ul>
        <div v-if="actionMessage" class="action-message" :class="actionOk ? 'msg-ok' : 'msg-error'" data-testid="publish-action-message">
          {{ actionMessage }}
        </div>
        <div class="page-actions verdict-actions">
          <button
            class="btn primary"
            data-testid="detail-publish"
            type="button"
            :disabled="publishing || String(warning.status) === '已发布'"
            @click="publish()"
          >
            {{ String(warning.status) === '已发布' ? '该预警已发布' : (publishing ? '发布核验中…' : '确认发布（服务端核验）') }}
          </button>
          <button
            v-if="withdrawnSegments.length && String(warning.status) !== '已发布'"
            class="btn"
            data-testid="detail-publish-exclude"
            type="button"
            :disabled="publishing"
            @click="publish(withdrawnSegments)"
          >
            剔除已撤回路段（{{ withdrawnSegments.length }}）后发布
          </button>
          <RouterLink class="btn ghost link-btn" to="/rainfall_source_order">前往雨量来源续办单</RouterLink>
        </div>
      </article>

      <!-- 缺口台账 -->
      <section v-if="audit.gaps.length" class="detail-card" data-testid="gap-list">
        <h3>缺口与待补依据（{{ audit.gaps.length }}）</h3>
        <ul class="gap-list">
          <li v-for="(gap, idx) in audit.gaps" :key="idx">
            <span class="gap-type">{{ gap.类型 }}</span>
            <template v-if="gap.续办单编号">{{ gap.续办单编号 }}（{{ gap.状态 }}）：{{ gap.缺口说明 }}</template>
            <template v-else>{{ gap.内容 || gap.缺口说明 }}</template>
          </li>
        </ul>
      </section>

      <!-- 来源链 -->
      <section class="source-list">
        <h3>同次研判触发来源（{{ audit.sources.length }}）</h3>
        <article
          v-for="(source, idx) in audit.sources"
          :key="idx"
          class="detail-card source-card"
          :data-source-type="source.来源类型"
          :data-resolved="String(source.resolved)"
        >
          <div class="detail-title-row">
            <h4>
              {{ source.来源类型 === 'rainfall_record' ? '雨量来源' : source.来源类型 === 'site_inspect' ? '现场检查来源' : source.来源类型 }}
              <code>{{ source.来源编号 || '（无稳定编号）' }}</code>
            </h4>
            <span class="source-state" :class="source.usable ? 'state-ok' : 'state-bad'">
              {{ source.usable ? '可作为发布依据' : '暂不能作为发布依据' }}
            </span>
          </div>

          <!-- 雨量来源：真实原雨量行 + 三重身份 -->
          <template v-if="source.来源类型 === 'rainfall_record'">
            <dl class="detail-grid" v-if="source.record">
              <div><dt>真实雨量行</dt><dd>id={{ source.record.id }} ｜ {{ source.record['雨量记录编号'] }}</dd></div>
              <div><dt>监测站点</dt><dd>{{ source.record['监测站点'] ?? '—' }}</dd></div>
              <div><dt>关联隐患点</dt><dd>{{ source.record['关联隐患点'] ?? '—' }}</dd></div>
              <div><dt>原小时时段</dt><dd>{{ source.record['小时时段'] ?? '—' }}</dd></div>
              <div><dt>小时雨量</dt><dd class="rain-value" :class="{ 'rain-missing': source.rain_amount === null || source.rain_amount === undefined }">
                {{ source.record['小时雨量'] ?? '—' }}
                <span v-if="source.rain_amount !== null && source.rain_amount !== undefined">（可读 {{ source.rain_amount }}mm）</span>
              </dd></div>
              <div><dt>日累计 / 强度</dt><dd>{{ source.record['日累计雨量'] ?? '—' }} ｜ {{ source.record['降雨强度'] || '—' }}</dd></div>
              <div><dt>来源状态</dt><dd>{{ source.record['来源状态'] ?? '—' }}</dd></div>
              <div><dt>补核时间</dt><dd>{{ source.record['补核时间'] ?? '—' }}</dd></div>
            </dl>
            <div v-else class="alert alert-error">未解析到真实雨量行：来源关联丢失，需续办补核。</div>

            <ul class="identity-checks" data-testid="identity-checks">
              <li v-for="(ok, key) in source.identity" :key="key" :class="ok ? 'id-ok' : 'id-bad'">
                {{ key }}身份：{{ ok ? '一致' : '不一致' }}
              </li>
              <li :class="source.order_confirmed ? 'id-ok' : 'id-bad'">
                续办回传：{{ source.order ? `${source.order.续办单编号} / ${source.order.状态} / ${source.order.回传状态}` : '无续办单（原始材料直接有效）' }}
              </li>
            </ul>
          </template>

          <!-- 现场检查：逐段核定状态 -->
          <template v-else-if="source.来源类型 === 'site_inspect'">
            <dl class="detail-grid" v-if="source.record">
              <div class="span-2"><dt>检查结果</dt><dd>{{ source.record['检查结果'] ?? '—' }}</dd></div>
              <div class="span-2"><dt>检查人 / 日期</dt><dd>{{ source.record['检查人'] ?? '—' }} ｜ {{ source.record['检查日期'] ?? '—' }}</dd></div>
            </dl>
            <table v-if="source.segments && source.segments.length" class="data-table segment-table" data-testid="segment-table">
              <thead>
                <tr><th>路段编号</th><th>路段名称</th><th>核定状态</th><th>核定人/时间</th><th>撤回留痕</th><th>预警依赖</th></tr>
              </thead>
              <tbody>
                <tr v-for="seg in source.segments" :key="seg.路段编号" :data-segment-id="seg.路段编号" :data-segment-status="seg.状态">
                  <td>{{ seg.路段编号 }}</td>
                  <td>{{ seg.路段名称 }}</td>
                  <td><span class="seg-state" :class="seg.状态 === '已撤回' ? 'seg-withdrawn' : 'seg-approved'">{{ seg.状态 }}</span></td>
                  <td>{{ seg.核定人 || '—' }}<br /><small>{{ seg.核定时间 || '' }}</small></td>
                  <td>
                    <template v-if="seg.状态 === '已撤回'">{{ seg.撤回时间 }}<br /><small>{{ seg.撤回原因 }}</small></template>
                    <template v-else>—</template>
                  </td>
                  <td>{{ seg.预警依赖该段 ? '是' : '否' }}{{ seg.已从预警范围剔除 ? '（已剔除）' : '' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="status-line">该检查记录没有结构化路段明细。</p>
          </template>

          <!-- 其他来源（位移等） -->
          <template v-else>
            <pre v-if="source.record" class="raw-record">{{ JSON.stringify(source.record, null, 2) }}</pre>
            <p v-else class="alert alert-error">未解析到触发材料原行。</p>
          </template>

          <ul v-if="source.issues.length" class="issue-list">
            <li v-for="(issue, i) in source.issues" :key="i">⚠ {{ issue }}</li>
          </ul>
        </article>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { fetchWarningAudit, runAction } from '@/api/backend-service'
import type { EntryRow, WarningAudit, WarningAuditResponse } from '@/data/types'

const props = defineProps<{ code: string }>()

const state = ref<'loading' | 'ready' | 'error'>('loading')
const loading = ref(false)
const publishing = ref(false)
const errorMessage = ref('')
const actionMessage = ref('')
const actionOk = ref(false)
const data = ref<WarningAuditResponse | null>(null)

const warning = computed<EntryRow>(() => data.value?.warning ?? ({} as EntryRow))
const audit = computed<WarningAudit>(() => data.value!.audit)
const confirmation = computed<Record<string, unknown> | null>(() => {
  const stamp = data.value?.warning?.['雨量来源确认材料']
  return stamp && typeof stamp === 'object' ? (stamp as Record<string, unknown>) : null
})
const withdrawnSegments = computed<string[]>(() => {
  if (!audit.value) return []
  const ids: string[] = []
  for (const source of audit.value.sources) {
    if (source.来源类型 !== 'site_inspect' || !source.segments) continue
    for (const seg of source.segments) {
      if (seg.状态 === '已撤回' && seg.预警依赖该段 && !seg.已从预警范围剔除) {
        ids.push(seg.路段编号)
      }
    }
  }
  return ids
})

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    data.value = await fetchWarningAudit(props.code)
    state.value = 'ready'
  } catch (error) {
    state.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '预警来源核验读取失败'
  } finally {
    loading.value = false
  }
}

async function publish(excludeSegments: string[] = []) {
  if (!data.value) return
  publishing.value = true
  actionMessage.value = ''
  try {
    const result = await runAction(
      'early_warning',
      Number(data.value.warning.id),
      '确认发布',
      excludeSegments.length ? { exclude_segments: excludeSegments } : {},
    )
    actionOk.value = result.ok
    actionMessage.value = result.message
    await reload()
  } catch (error) {
    actionOk.value = false
    actionMessage.value = error instanceof Error ? error.message : '发布请求失败'
  } finally {
    publishing.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.back-link { margin: 0 0 6px; }
.back-link a { color: var(--brand, #1f6feb); text-decoration: none; font-size: 13px; }
.detail-card { background: #fff; border: 1px solid var(--border, #d8dee6); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.detail-title-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.detail-title-row h3, .detail-title-row h4 { margin: 0; font-size: 17px; }
.detail-title-row h4 code { font-size: 13px; color: #175849; background: #e6ede7; padding: 2px 8px; border-radius: 6px; margin-left: 6px; }
.level-badge { font-size: 13px; background: #fdecec; color: #b42318; border-radius: 6px; padding: 2px 8px; margin-left: 8px; vertical-align: middle; }
.status-badge { font-size: 12px; border-radius: 999px; padding: 3px 12px; background: #e6ede7; color: #344e40; }
.status-badge[data-status='已发布'] { background: #e7f4ec; color: #166534; }
.status-badge[data-status='已研判'] { background: #fff4e0; color: #9a5b06; }
.detail-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 18px; margin: 12px 0 0; }
.detail-grid dt { font-size: 12px; color: var(--muted, #64748b); margin-bottom: 2px; }
.detail-grid dd { margin: 0; font-size: 13px; line-height: 1.6; word-break: break-word; }
.span-2 { grid-column: 1 / -1; }
.confirm-box { background: #eef7f0; border: 1px solid #bfe3cc; border-radius: 8px; padding: 10px 12px; }
.verdict-banner { border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; border: 1px solid; }
.verdict-blocked { background: #fef3f2; border-color: #f2c4c0; }
.verdict-ok { background: #eef7f0; border-color: #bfe3cc; }
.blocker-list, .issue-list, .gap-list { margin: 8px 0 0; padding-left: 20px; font-size: 13px; line-height: 1.8; }
.blocker-list li { color: #912018; }
.issue-list li { color: #9a5b06; }
.gap-list { list-style: none; padding-left: 0; }
.gap-list li { background: #fff8ec; border: 1px solid #f0dfb8; border-radius: 8px; padding: 8px 12px; margin-bottom: 8px; font-size: 13px; line-height: 1.7; }
.gap-type { display: inline-block; background: #f0dfb8; color: #6b4a12; border-radius: 6px; padding: 1px 8px; font-size: 12px; margin-right: 8px; }
.verdict-actions { margin-top: 12px; }
.link-btn { display: inline-flex; align-items: center; text-decoration: none; }
.action-message { margin-top: 10px; font-size: 13px; padding: 8px 12px; border-radius: 8px; }
.msg-ok { background: #e7f4ec; color: #166534; }
.msg-error { background: #fdecec; color: #b42318; }
.alert { border-radius: 8px; padding: 10px 12px; font-size: 13px; display: flex; gap: 10px; align-items: center; }
.alert-error { background: #fef3f2; border: 1px solid #f2c4c0; color: #912018; }
.status-line { color: var(--muted, #64748b); font-size: 13px; }
.source-list h3 { font-size: 16px; margin: 18px 0 10px; }
.source-card { margin-bottom: 12px; }
.source-state { font-size: 12px; border-radius: 999px; padding: 3px 10px; }
.state-ok { background: #e7f4ec; color: #166534; }
.state-bad { background: #fdecec; color: #b42318; }
.rain-value { font-weight: 700; }
.rain-missing { color: #b42318; }
.identity-checks { list-style: none; display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0 0; padding: 0; }
.identity-checks li { font-size: 12px; border-radius: 999px; padding: 4px 12px; }
.id-ok { background: #e7f4ec; color: #166534; }
.id-bad { background: #fdecec; color: #b42318; }
.segment-table { margin-top: 10px; font-size: 12px; }
.seg-state { border-radius: 6px; padding: 2px 8px; font-size: 12px; }
.seg-approved { background: #e7f4ec; color: #166534; }
.seg-withdrawn { background: #fdecec; color: #b42318; }
.raw-record { background: #1e293b; color: #e2e8f0; border-radius: 8px; padding: 12px; font-size: 12px; overflow-x: auto; }
@media (max-width: 720px) {
  .detail-grid { grid-template-columns: 1fr; }
}
</style>
