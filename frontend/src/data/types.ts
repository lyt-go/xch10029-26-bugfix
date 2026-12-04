/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean | unknown | null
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
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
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
  entry?: EntryRow | null
  [key: string]: unknown
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 预警来源核验中的单个来源结论（结构与后端 source_verify 对齐）。 */
export type SourceVerdict = {
  来源类型: string
  来源编号?: string
  resolved: boolean
  record?: EntryRow | null
  issues: string[]
  usable: boolean
  rain_amount?: number | null
  readable?: boolean
  identity?: Record<string, boolean>
  identity_ok?: boolean
  order?: {
    续办单编号?: string
    状态?: string
    回传状态?: string
    核验结论?: string
    缺口说明?: string
  } | null
  order_confirmed?: boolean
  segments?: SegmentVerdict[]
}

export type SegmentVerdict = {
  路段编号: string
  路段名称: string
  核定结论: string
  状态: string
  核定人: string
  核定时间: string
  撤回时间: string
  撤回原因: string
  预警依赖该段: boolean
  已从预警范围剔除: boolean
}

export type WarningAudit = {
  warning_code: string
  warning_status: string
  publishable: boolean
  blockers: string[]
  gaps: { 类型: string; 续办单编号?: string; 状态?: string; 缺口说明?: string; 内容?: string }[]
  sources: SourceVerdict[]
  orders: { id: number; 续办单编号: string; 状态: string; 回传状态: string; 原雨量记录编号: string }[]
  verified_at: string
}

export type WarningAuditResponse = {
  warning: EntryRow
  audit: WarningAudit
}

export type AnnouncementLookup = {
  公告编号: string
  状态: string
  预警等级: string
  隐患点: string
  影响范围: string
  发布范围: string
  发布人: string
  发布时间: string
  公告正文备注: string
  实际触发材料: {
    来源类型: string
    来源编号?: string
    解析到原行: boolean
    可作为依据: boolean
    关键内容: Record<string, unknown>
  }[]
  当时缺口: string[]
  当前核验阻断: string[]
  缺口台账: WarningAudit['gaps']
  回查结论: string
}

export type GapItem = {
  类型: string
  id?: number
  续办单编号?: string
  关联预警编号?: string
  隐患点编号?: string
  原监测站点?: string
  原雨量记录编号?: string
  原时段?: string
  邻站补报编号?: string
  状态?: string
  缺口说明?: string
  当前核验问题?: string[]
  待值班处理?: boolean
  内容?: string
}

export type SourceGapResult = { total: number; items: GapItem[] }
