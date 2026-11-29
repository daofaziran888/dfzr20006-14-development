import { request, fetchJson } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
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
  values: Record<string, string> = {},
): Promise<ActionResult & { entry?: EntryRow }> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, values }),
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

export type CalibrationReceipt = {
  回执编号?: string
  hazard_id?: number
  verify_id?: number
  原整改期限?: string
  扣除分钟?: number
  核定截止?: string
  验收开始?: string
  判定基准?: string
  逾期阈值?: string
  是否超期?: boolean
  逾期分钟?: number
  采用时段版本?: string[]
  重叠扣除分钟?: number
  采用规则?: string
  状态?: string
  签收时间?: string | null
  扣除明细?: { 来源: string; 时段版本: string; 原时段: string; 合并后: string; 批准人?: string }[]
}

export type CalibrationResult = {
  ok: boolean
  message: string
  replay?: boolean
  can_continue?: boolean
  receipt?: CalibrationReceipt
  verify_status?: string
}

export async function fetchCalibration(
  verifyId: number,
  base?: string,
): Promise<CalibrationResult> {
  const query = base ? `?base=${encodeURIComponent(base)}` : ''
  return (await fetchJson(`/api/cross/rectify-calibration/${verifyId}${query}`)) as CalibrationResult
}

export async function confirmVerify(verifyId: number): Promise<{
  ok: boolean
  message: string
  receipt?: CalibrationReceipt
  verify?: EntryRow
  overdue_ledger?: Record<string, unknown>
}> {
  return (await fetchJson(`/api/cross/rectify-verify/${verifyId}/confirm`, {
    method: 'POST',
  })) as { ok: boolean; message: string; receipt?: CalibrationReceipt }
}

export type OverdueLedgerRow = {
  id: number
  hazard_id: number
  verify_id: number
  校准回执编号?: string
  登记编号?: string
  验收结论?: string
  原责任人?: string
  是否超期?: boolean
  逾期分钟?: number
  核定截止?: string
  逾期阈值?: string
  超期说明状态?: string
  超期说明?: string
}

export async function fetchOverdueLedger(): Promise<OverdueLedgerRow[]> {
  const payload = await fetchJson<{ total: number; items: OverdueLedgerRow[] }>('/api/cross/overdue-ledger')
  return payload.items
}

export async function submitOverdueExplanation(
  ledgerId: number,
  explanation: string,
): Promise<{ ok: boolean; message: string }> {
  const query = `explanation=${encodeURIComponent(explanation)}`
  return (await fetchJson(`/api/cross/overdue-ledger/${ledgerId}/explanation?${query}`, {
    method: 'POST',
  })) as { ok: boolean; message: string }
}

export type HazardStoppage = {
  ok: boolean
  扣除分钟: number
  重叠分钟: number
  时段数: number
  采用时段版本: string[]
  时段: {
    id: number
    登记编号?: string
    版本?: number
    停工开始: string
    停工结束: string
    批准人?: string
    状态?: string
  }[]
}

export async function fetchHazardStoppage(hazardId: number): Promise<HazardStoppage> {
  return (await fetchJson(`/api/cross/hazard-stoppage/${hazardId}`)) as HazardStoppage
}

