<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { History, RefreshCw } from 'lucide-vue-next'
import { keyOf, message, request, versionLabel, type Card, type Run } from './catalog'
import RunResult from './RunResult.vue'
import RunFiles from './RunFiles.vue'

const { card } = defineProps<{ card: Card; canReuse: boolean }>()
defineEmits<{ reuse: [run: Run]; forward: [run: Run] }>()
const rows = ref<Run[]>([])
const more = ref(false)
const loading = ref(false)
const error = ref('')

async function load(before?: number) {
  loading.value = true
  error.value = ''
  try {
    const path = '/' + keyOf(card) + '/runs' + (before ? '?before=' + before : '')
    const page = await request(path)
    rows.value = before ? rows.value.concat(page.items) : page.items
    more.value = page.more
  } catch (e) { error.value = message(e) }
  finally { loading.value = false }
}

function status(run: Run) {
  if (run.matches_expected !== null) return run.matches_expected ? '自检通过' : '自检未通过'
  return run.status === 'ok' ? '计算成功' : '计算失败'
}

onMounted(() => load())
</script>

<template>
  <div class="row">
    <h3>运行记录</h3><span class="version">{{ versionLabel(card.version) }}</span>
    <button class="link push" :disabled="loading" @click="load()"><RefreshCw :size="15"/>刷新</button>
  </div>
  <p v-if="error" role="alert" class="error">{{ error }}</p>
  <div v-else-if="!rows.length" class="empty"><History/>{{ loading ? '正在读取…' : '该版本暂无运行记录' }}</div>
  <details v-for="run in rows" :key="run.id" class="history">
    <summary>
      <span class="status" :class="{muted: run.status === 'error' || run.matches_expected === false}">{{ status(run) }}</span>
      <span>#{{ run.id }} · {{ new Date(run.created.replace(' ', 'T') + 'Z').toLocaleString() }}</span>
      <small>调用账号 {{ run.actor || '未记录' }}</small>
      <small>{{ run.source }}</small>
    </summary>
    <div class="examples">
      <section>
        <div class="row"><h3>输入数据</h3><button v-if="canReuse" class="link push" @click="$emit('reuse', run)">回填参数</button></div>
        <pre>{{ JSON.stringify(run.data, null, 2) }}</pre>
        <RunFiles :card="card" :run="run" side="input"/>
      </section>
      <RunResult :card="card" :run="run" :can-forward="canReuse" @forward="$emit('forward', $event)"/>
    </div>
  </details>
  <button v-if="more" class="link" :disabled="loading" @click="load(rows[rows.length-1]?.id)">加载更早的记录</button>
</template>
