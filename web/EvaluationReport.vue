<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Report } from './evaluation'

const { report } = defineProps<{ report: Report }>()
const { dataset, results } = report
const errorsOnly = ref(false)
const limit = ref(20)
const rows = computed(() => dataset.cases.map((sample, index) => ({
  sample, index, mismatch: results.some(r => r.details[index].correct !== r.details[index].total),
})).filter(row => !errorsOnly.value || row.mismatch))

function percent(value: number | null) {
  return value == null ? '—' : (value * 100).toFixed(2) + '%'
}
</script>

<template>
  <section aria-live="polite">
    <p class="basis">{{ dataset.cases.length }} 条样本 · {{ dataset.item_key ? '按 ' + dataset.item_key + ' 逐项评价' : '按样本评价' }} · {{ dataset.field || '完整输出' }} · 正类 {{ JSON.stringify(dataset.positive) }}</p>
    <section v-for="r in results" :key="r.key" class="scoreboard">
      <strong>{{ r.key }}</strong>
      <div>准确率<b>{{ percent(r.accuracy) }}</b><small>正确 {{ r.correct }} / {{ r.total }}</small></div>
      <div>查全率<b>{{ percent(r.recall) }}</b><small>{{ r.positives ? '检出 ' + r.hits + ' / ' + r.positives : dataset.positive?.length ? '无正样本' : '未指定正类' }}</small></div>
      <div>平均耗时<b>{{ r.mean_ms.toFixed(3) }}</b><small>毫秒 / 样本</small></div>
      <div>异常样本<b :class="{danger: r.errors}">{{ r.errors }}</b><small>共 {{ dataset.cases.length }} 条</small></div>
    </section>
    <small>准确率按完全一致的结果计。查全率按正类中类别正确的比例计。异常、漏检和未正确判定的待复核项均保留在分母中。</small>
    <div class="row breakdown">
      <h3>样本明细 · {{ rows.length }}</h3>
      <label class="check push"><input v-model="errorsOnly" type="checkbox">只看有差异的样本</label>
    </div>
    <details v-for="{sample, index, mismatch} in rows.slice(0, limit)" :key="sample.id" class="history">
      <summary><span class="status" :class="{muted: mismatch}">{{ mismatch ? '有差异' : '全部正确' }}</span>{{ sample.id }}</summary>
      <div class="examples">
        <section><h3>输入与附件</h3><pre>{{ JSON.stringify({data: sample.data, files: sample.files}, null, 2) }}</pre></section>
        <section><h3>真实结果</h3><pre>{{ JSON.stringify(sample.expected, null, 2) }}</pre></section>
        <section v-for="r in results" :key="r.key">
          <h3>{{ r.key }} · 运行 #{{ r.details[index].run_id }}</h3>
          <small>正确 {{ r.details[index].correct }} / {{ r.details[index].total }} · {{ r.details[index].elapsed_ms.toFixed(3) }} ms</small>
          <p v-if="r.details[index].error" class="error">{{ r.details[index].error }}</p>
          <pre v-else>{{ JSON.stringify(r.details[index].actual, null, 2) }}</pre>
        </section>
      </div>
    </details>
    <button v-if="rows.length > limit" class="link" @click="limit += 20">显示更多样本</button>
  </section>
</template>
