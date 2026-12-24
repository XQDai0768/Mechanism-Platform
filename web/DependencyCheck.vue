<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { PackageCheck } from 'lucide-vue-next'
import { dependencyStatus, message, request } from './catalog'

const props = defineProps<{ text?: string; auto?: boolean }>()
const labels = { ok: '符合', missing: '未安装', conflict: '版本不符', manual: '人工确认' }
interface Report {
  python: string
  status: keyof typeof dependencyStatus
  items: { requirement: string; installed: string | null; status: keyof typeof labels }[]
}
const report = ref<Report>()
const error = ref('')
const busy = ref(false)

async function check() {
  const text = props.text
  busy.value = true
  error.value = ''
  try {
    const result = await request('/dependencies', 'POST', { dependencies: text ?? '' })
    if (text === props.text) report.value = result
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
watch(() => props.text, () => { report.value = undefined; error.value = '' })
onMounted(() => { if (props.auto) check() })
</script>

<template>
  <div class="env-check">
    <div class="row">
      <button class="link" type="button" :disabled="busy" @click="check">
        <PackageCheck :size="15"/>{{ busy ? '检查中…' : report ? '重新检查' : '检查依赖' }}
      </button>
      <small v-if="report">Python {{ report.python }}</small>
      <span v-if="report" class="status" :class="{muted: report.status !== 'ok'}">{{ dependencyStatus[report.status] }}</span>
    </div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <details v-if="report?.items.length" :open="report.status !== 'ok' || !auto">
      <summary>依赖明细 · {{ report.items.length }} 项</summary>
      <div v-for="(item, i) in report.items" :key="i" class="row">
        <code>{{ item.requirement }}</code>
        <small v-if="item.installed">当前 {{ item.installed }}</small>
        <span class="push" :class="{danger: item.status !== 'ok'}">{{ labels[item.status] }}</span>
      </div>
      <small>仅核对声明的包与版本。不会安装依赖或运行代码。</small>
    </details>
  </div>
</template>
