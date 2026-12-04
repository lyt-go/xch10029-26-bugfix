import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  AnnouncementLookup,
  EntryRow,
  PageResult,
  SourceGapResult,
  WarningAuditResponse,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  params: Record<string, unknown> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, params }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ── 预警来源续办 / 回查专用接口 ────────────────────────────────────

export async function fetchWarningAudit(ref: string): Promise<WarningAuditResponse> {
  const response = await request(`/api/warning-audit/${encodeURIComponent(ref)}`)
  if (!response.ok) throw new Error('预警来源核验数据读取失败')
  return await response.json()
}

export async function fetchAnnouncement(code: string): Promise<AnnouncementLookup> {
  const response = await request(`/api/announcements/${encodeURIComponent(code)}`)
  if (!response.ok) throw new Error('旧公告回查失败')
  return await response.json()
}

export async function fetchSourceGaps(): Promise<SourceGapResult> {
  const response = await request('/api/source-gaps')
  if (!response.ok) throw new Error('待补依据队列读取失败')
  return await response.json()
}

export async function withdrawSegment(
  inspectId: number,
  segmentId: string,
  reason: string,
): Promise<ActionResult> {
  const response = await request(`/api/site-inspect/${inspectId}/withdraw-segment`, {
    method: 'POST',
    body: JSON.stringify({ segment_id: segmentId, reason }),
  })
  return await response.json()
}

export async function restoreOrderRainfall(
  orderId: number,
  payload: Record<string, string>,
): Promise<ActionResult & { order?: EntryRow; rainfall?: EntryRow }> {
  const response = await request(`/api/rainfall-source-orders/${orderId}/restore-rainfall`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
