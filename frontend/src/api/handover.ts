/** 证据交割回执接口封装：领回执、断点续传材料、送审与按回执审核、调阅查询。 */
import { request } from './client'

export type HandoverEvidence = {
  材料编号: string
  材料名称: string
  材料类型: string
  出处: string
  来源轮次: string
  材料状态: string
  上传时间: string
  签收说明: string
}

export type HandoverReceipt = {
  id: number
  回执编号: string
  特情编号: string
  复盘请求号: string
  交割状态: string
  evidence: HandoverEvidence[]
  已收材料数: number
  待补交数: number
  可调阅数: number
  中断槽位数: number
  实际收到材料: HandoverEvidence[]
  中断材料: HandoverEvidence[]
  待审清单: { 材料编号: string; 材料名称: string; 出处: string; 来源轮次: string }[]
  待补交清单: { 材料编号: string; 材料名称: string; 中断时间: string; 说明: string }[]
  调阅清单: { 材料编号: string; 材料名称: string; 出处: string; 来源轮次: string; 归档编号: string }[]
  归档编号: string
  冲突提示: string[]
  备注说明: string
  创建时间: string
  更新时间: string
}

type HandoverResponse = {
  ok: boolean
  message: string
  receipt: HandoverReceipt | null
}

async function post(path: string, body: Record<string, unknown>): Promise<HandoverResponse> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return (await response.json()) as HandoverResponse
}

export function openReceipt(incidentCode: string): Promise<HandoverResponse> {
  return post('/api/handover/receipts', { incident_code: incidentCode })
}

export function getReceiptByCode(incidentCode: string): Promise<HandoverResponse> {
  return request(`/api/handover/receipts/by-code/${encodeURIComponent(incidentCode)}`).then((r) => r.json())
}

export function uploadEvidence(input: {
  incidentCode: string
  materialName: string
  materialType: string
  source: string
  roundName: string
  interrupted: boolean
}): Promise<HandoverResponse> {
  return post('/api/handover/evidence', {
    incident_code: input.incidentCode,
    material_name: input.materialName,
    material_type: input.materialType,
    source: input.source,
    round_name: input.roundName,
    interrupted: input.interrupted,
  })
}

export function submitToArchive(incidentCode: string): Promise<HandoverResponse> {
  return post('/api/handover/archive/submit', { incident_code: incidentCode })
}

export function reviewArchive(
  incidentCode: string,
  approve: boolean,
  reviewNote: string,
): Promise<HandoverResponse> {
  return post('/api/handover/archive/review', {
    incident_code: incidentCode,
    approve,
    review_note: reviewNote,
  })
}
