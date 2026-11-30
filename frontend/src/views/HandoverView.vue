<template>
  <section class="page" data-module="handover">
    <header class="page-head">
      <div>
        <h2>证据交割回执</h2>
        <p class="page-desc">
          提交复盘后凭特情编号领取回执并断点续传证据；上传中断只留待补交槽位，
          档案员按回执签收审核，仅实际收到且审核通过的材料才进入调阅清单。
        </p>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="loadReceipt">
      <label class="filter-item">
        <span>特情编号（原请求号）</span>
        <input v-model="incidentCode" data-testid="handover-code" placeholder="如 E92，刷新后凭原号继续" />
      </label>
      <button class="btn primary" data-testid="handover-find" type="submit">找回/新建回执</button>
      <button class="btn ghost" type="button" data-testid="handover-refresh" @click="loadReceipt">刷新进度</button>
    </form>

    <p v-if="message" class="handover-message" :class="{ 'is-error': hasError }" data-testid="handover-message">
      {{ message }}
    </p>

    <template v-if="receipt">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">回执编号</span>
          <strong class="stat-value">{{ receipt.回执编号 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">交割状态</span>
          <strong class="stat-value" data-testid="handover-status">{{ receipt.交割状态 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">实际收到</span>
          <strong class="stat-value">{{ receipt.已收材料数 }} 份</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">待补交</span>
          <strong class="stat-value">{{ receipt.待补交数 }} 份</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">可调阅</span>
          <strong class="stat-value">{{ receipt.可调阅数 }} 份</strong>
        </article>
      </div>

      <div v-if="receipt.冲突提示?.length" class="handover-conflict" data-testid="handover-conflict">
        <strong>两轮资料冲突提示：</strong>
        <ul>
          <li v-for="note in receipt.冲突提示" :key="note">{{ note }}</li>
        </ul>
      </div>

      <h3 class="handover-sub">材料逐项台账（独立编号与出处）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>材料编号</th><th>材料名称</th><th>类型</th><th>出处</th><th>来源轮次</th><th>材料状态</th><th>签收说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in receipt.evidence" :key="item.材料编号" :data-status="item.材料状态"
              :data-testid="`evidence-${item.材料编号}`">
            <td>{{ item.材料编号 }}</td>
            <td>{{ item.材料名称 }}</td>
            <td>{{ item.材料类型 }}</td>
            <td>{{ item.出处 }}</td>
            <td>{{ item.来源轮次 }}</td>
            <td>
              <span class="handover-badge" :class="badgeClass(item.材料状态)">{{ item.材料状态 }}</span>
            </td>
            <td>{{ item.签收说明 }}</td>
          </tr>
          <tr v-if="!receipt.evidence.length">
            <td colspan="7" class="empty-state">尚无材料，使用下方表单上传</td>
          </tr>
        </tbody>
      </table>

      <div class="handover-panels">
        <form class="handover-panel" @submit.prevent="submitMaterial">
          <h3>上传证据材料</h3>
          <label class="create-field"><span>材料名称</span>
            <input v-model="form.materialName" data-testid="ev-name" required /></label>
          <label class="create-field"><span>材料类型</span>
            <input v-model="form.materialType" data-testid="ev-type" /></label>
          <label class="create-field"><span>出处（独立来源）</span>
            <input v-model="form.source" data-testid="ev-source" placeholder="如：特情员执法记录仪" /></label>
          <label class="create-field"><span>来源轮次</span>
            <input v-model="form.roundName" data-testid="ev-round" placeholder="留空按首轮/自动补交轮次" /></label>
          <label class="create-field handover-check">
            <input v-model="form.interrupted" type="checkbox" data-testid="ev-interrupted" />
            <span>模拟上传响应中断（不签收，仅留待补交槽位）</span>
          </label>
          <button class="btn primary" data-testid="ev-submit" type="submit">提交材料</button>
        </form>

        <div class="handover-panel">
          <h3>归档与调阅</h3>
          <p class="handover-hint">归档编号：{{ receipt.归档编号 }}</p>
          <div class="page-actions handover-actions">
            <button class="btn" data-testid="archive-submit" type="button" @click="sendToArchive">
              送档案员按回执审核
            </button>
            <button class="btn primary" data-testid="archive-approve" type="button" @click="approve(true)">
              审核通过并开放调阅
            </button>
            <button class="btn" data-testid="archive-reject" type="button" @click="approve(false)">
              退回补充材料
            </button>
          </div>

          <h4>调阅清单（仅实际收到且开放调阅）</h4>
          <ul class="handover-list" data-testid="access-list">
            <li v-for="item in receipt.调阅清单" :key="item.材料编号">
              {{ item.材料编号 }}｜{{ item.材料名称 }}｜{{ item.出处 }}
            </li>
            <li v-if="!receipt.调阅清单.length" class="empty-state">暂无可调阅材料</li>
          </ul>

          <h4>尚须补交（中断未签收）</h4>
          <ul class="handover-list handover-pending" data-testid="supplement-list">
            <li v-for="item in receipt.待补交清单" :key="item.材料编号">
              {{ item.材料编号 }}｜{{ item.材料名称 }}｜{{ item.说明 }}
            </li>
            <li v-if="!receipt.待补交清单.length" class="empty-state">无待补交内容</li>
          </ul>
        </div>
      </div>
    </template>

    <div v-else class="handover-empty">
      输入特情编号并点击「找回/新建回执」开始证据交割；服务重启后仍可凭原号继续原交割进度。
    </div>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import {
  getReceiptByCode,
  openReceipt,
  reviewArchive,
  submitToArchive,
  uploadEvidence,
  type HandoverReceipt,
} from '@/api/handover'

const incidentCode = ref('E92')
const receipt = ref<HandoverReceipt | null>(null)
const message = ref('')
const hasError = ref(false)
const form = reactive({
  materialName: '',
  materialType: '照片',
  source: '',
  roundName: '',
  interrupted: false,
})

function notify(text: string, error = false) {
  message.value = text
  hasError.value = error
}

function applyResponse(result: { ok: boolean; message: string; receipt: HandoverReceipt | null }) {
  notify(result.message, !result.ok)
  if (result.receipt) receipt.value = result.receipt
}

async function loadReceipt() {
  const code = incidentCode.value.trim()
  if (!code) {
    notify('请输入特情编号', true)
    return
  }
  try {
    const found = await getReceiptByCode(code)
    if (found.receipt) {
      applyResponse(found)
    } else {
      // 尚无回执：代表特情员提交复盘，幂等领取
      applyResponse(await openReceipt(code))
    }
  } catch (error) {
    notify(error instanceof Error ? error.message : '回执读取失败', true)
  }
}

async function submitMaterial() {
  if (!receipt.value) return
  try {
    applyResponse(
      await uploadEvidence({
        incidentCode: receipt.value.特情编号,
        materialName: form.materialName,
        materialType: form.materialType,
        source: form.source,
        roundName: form.roundName,
        interrupted: form.interrupted,
      }),
    )
    form.materialName = ''
    form.source = ''
    form.roundName = ''
    form.interrupted = false
  } catch (error) {
    notify(error instanceof Error ? error.message : '材料提交失败', true)
  }
}

async function sendToArchive() {
  if (!receipt.value) return
  try {
    applyResponse(await submitToArchive(receipt.value.特情编号))
  } catch (error) {
    notify(error instanceof Error ? error.message : '送审失败', true)
  }
}

async function approve(ok: boolean) {
  if (!receipt.value) return
  try {
    applyResponse(
      await reviewArchive(receipt.value.特情编号, ok, ok ? '审核通过，开放调阅' : '材料不全，退回补充'),
    )
  } catch (error) {
    notify(error instanceof Error ? error.message : '审核操作失败', true)
  }
}

function badgeClass(status: string): string {
  if (status === '可调阅') return 'badge-ok'
  if (status === '传输中断') return 'badge-warn'
  return 'badge-info'
}
</script>

<style scoped>
.handover-message {
  margin: 12px 0;
  padding: 8px 12px;
  border-radius: 6px;
  background: #eef6ff;
  color: #1d4ed8;
}
.handover-message.is-error {
  background: #fef2f2;
  color: #b91c1c;
}
.handover-conflict {
  margin: 12px 0;
  padding: 10px 14px;
  border: 1px solid #f59e0b;
  border-radius: 6px;
  background: #fffbeb;
  color: #92400e;
}
.handover-conflict ul { margin: 6px 0 0; padding-left: 18px; }
.handover-sub { margin: 18px 0 8px; }
.handover-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
}
.badge-ok { background: #dcfce7; color: #166534; }
.badge-warn { background: #fee2e2; color: #991b1b; }
.badge-info { background: #e0e7ff; color: #3730a3; }
.handover-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-top: 18px;
}
.handover-panel {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 14px 16px;
  background: #fff;
}
.handover-panel h3, .handover-panel h4 { margin: 4px 0 10px; }
.handover-check { display: flex; align-items: center; gap: 8px; }
.handover-check input { width: auto; }
.handover-actions { flex-wrap: wrap; margin-bottom: 12px; }
.handover-list {
  list-style: none;
  margin: 0 0 12px;
  padding: 0;
  font-size: 13px;
}
.handover-list li { padding: 4px 0; border-bottom: 1px dashed #e2e8f0; }
.handover-pending li { color: #b45309; }
.handover-hint { color: #475569; font-size: 13px; }
.handover-empty {
  margin-top: 24px;
  padding: 28px;
  text-align: center;
  color: #64748b;
  border: 1px dashed #cbd5e1;
  border-radius: 8px;
}
@media (max-width: 900px) {
  .handover-panels { grid-template-columns: 1fr; }
}
</style>
