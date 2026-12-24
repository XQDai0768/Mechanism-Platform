<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { keyOf, message, request, versionLabel, types, type Card, type Entry, type Parameter, type Run, type Transfer } from './catalog'

const props = defineProps<{
  current: Card
  entries: Entry[]
  run?: Run
  values: Record<string, string | number>
}>()
const emit = defineEmits<{ close: []; apply: [item: Transfer] }>()
const dialog = ref<HTMLDialogElement>()
const selected = ref('')
const runs = ref<Run[]>([])
const runId = ref<number>()
const loading = ref(false)
const more = ref(false)
const before = ref<number>()
const loadError = ref('')
const output = ref('')
const input = ref('')
const merge = ref(false)
const column = ref('key')
const row = ref(1)
const useSample = ref(false)
const preview = ref<Transfer>()
const error = ref('')
const pending = ref(false)

function leafFields(fields: Parameter[]) {
  return fields.filter(f => !fields.some(child => child.name.startsWith(f.name + '.')))
}

function compatible(from: Parameter, to: Parameter, target: Card) {
  if (from.unit && to.unit && from.unit !== to.unit) return false
  if (to.type === 'array' && ['number', 'integer', 'string', 'boolean', 'object'].includes(from.type)) {
    const rows = lookup(target.sample?.data, to.name)
    const value = Array.isArray(rows) ? rows[0]?.[from.name] : undefined
    if (from.type === 'object') return value != null && typeof value === 'object' && !Array.isArray(value)
    return from.type === 'integer' ? Number.isSafeInteger(value) : typeof value === from.type
  }
  if (from.format && to.format && from.format !== to.format) return false
  return from.type === to.type || (from.type === 'integer' && to.type === 'number')
}

function lookup(data: unknown, path: string): unknown {
  for (const key of path.split('.')) {
    if (!data || typeof data !== 'object' || !Object.prototype.hasOwnProperty.call(data, key)) return
    data = (data as Record<string, unknown>)[key]
  }
  return data
}

function sameName(a: Parameter, b: Parameter) {
  // Targeting one row already requires a same-named column in the sample.
  return a.name === b.name || (a.type !== 'array' && b.type === 'array')
}

// A transfer starts either at a particular result or at an unfinished input form.
const choices = computed(() => props.entries.filter(e => e.executable && keyOf(e.card) !== keyOf(props.current))
  .map(({card}) => {
    const from = props.run ? props.current : card
    const to = props.run ? card : props.current
    const pairs = leafFields(from.outputs).flatMap(a => leafFields(to.inputs)
      .filter(b => compatible(a, b, to) && (!props.run || lookup(props.run.output, a.name) != null))
      .map(b => ({a, b})))
    return { card, from, to, pairs, exact: pairs.some(({a, b}) => sameName(a, b)) }
  }).filter(c => c.pairs.length).sort((a, b) => Number(b.exact) - Number(a.exact)))
const choice = computed(() => choices.value.find(c => keyOf(c.card) === selected.value))
const run = computed(() => props.run ?? runs.value.find(r => r.id === runId.value))
const pairs = computed(() => (choice.value?.pairs ?? []).filter(({a}) => lookup(run.value?.output, a.name) != null))
const outputs = computed(() => [...new Set(pairs.value.map(p => p.a))])
const inputs = computed(() => pairs.value.filter(p => p.a.name === output.value).map(p => p.b))
const array = computed(() => inputs.value.find(f => f.name === input.value)?.type === 'array')
const perRow = computed(() => array.value && outputs.value.find(f => f.name === output.value)?.type !== 'array')

async function load(older = false) {
  const key = selected.value
  if (!key || props.run || loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const page = await request('/' + key + '/runs' + (older ? '?before=' + before.value : ''))
    runs.value.push(...page.items.filter((r: Run) => r.status === 'ok' && r.matches_expected !== false))
    before.value = page.items[page.items.length-1]?.id
    more.value = page.more
    runId.value ??= runs.value[0]?.id
  } catch (e) { loadError.value = message(e) }
  finally { loading.value = false }
}

watch(selected, () => {
  runs.value = []
  runId.value = undefined
  more.value = useSample.value = false
  load()
})
watch(pairs, list => {
  const first = list.find(({a, b}) => sameName(a, b)) ?? list[0]
  output.value = first?.a.name ?? ''
})
watch(inputs, fields => {
  const from = outputs.value.find(f => f.name === output.value)
  input.value = from ? fields.find(f => sameName(from, f))?.name ?? '' : ''
})
watch([input, output, run, choice], () => {
  column.value = 'key'
  row.value = 1
  const rows = lookup(run.value?.output, output.value)
  merge.value = array.value && Array.isArray(rows) && rows.length > 0 && rows.every(r => r?.key != null)
})

watch([choice, run, output, input, merge, column, row, useSample], async (_, __, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  preview.value = undefined
  error.value = ''
  pending.value = false
  if (!choice.value || !run.value || !input.value || !output.value) return
  const {from, to} = choice.value
  const binding = { model_key: keyOf(from), run_id: run.value.id, output: output.value, input: input.value,
    row: perRow.value ? row.value : undefined,
    merge_by: array.value && merge.value && !perRow.value ? column.value.trim() : undefined }
  pending.value = true
  try {
    let base
    if (binding.merge_by || perRow.value) {
      if (useSample.value) base = lookup(to.sample?.data, input.value)
      else if (!props.run && props.values[input.value]) base = JSON.parse(String(props.values[input.value]))
    }
    const result = await request('/' + keyOf(to) + '/reuse-preview', 'POST', {binding, base})
    if (current) preview.value = { ...result, binding, target: keyOf(to), useSample: useSample.value,
      synthetic: run.value.source.startsWith('synthetic:') || useSample.value }
  } catch (e) {
    if (current) error.value = e instanceof SyntaxError ? '目标数组的 JSON 格式不正确，请先修正。' : message(e)
  } finally { if (current) pending.value = false }
})

onMounted(() => {
  dialog.value?.showModal()
  selected.value = choices.value.length ? keyOf(choices.value[0].card) : ''
})
</script>

<template>
  <dialog ref="dialog" aria-label="复用运行结果" @close="emit('close')">
    <div class="dialog-title">
      <h2>复用运行结果</h2>
      <button class="icon" aria-label="关闭" @click="emit('close')"><X/></button>
    </div>
    <article>
      <p v-if="!choices.length">暂无类型和单位兼容的其他可执行条目。</p>
      <template v-else>
        <div class="form-grid">
          <small class="wide">{{ props.run ? '来源' : '目标' }} · {{ current.name }} {{ versionLabel(current.version) }}
            {{ props.run ? '#' + props.run.id + ' · ' + props.run.source : '' }}</small>
          <label class="wide">{{ props.run ? '目标条目' : '来源条目' }}
            <select v-model="selected" :disabled="loading" aria-label="选择版本">
              <option v-for="c in choices" :key="keyOf(c.card)" :value="keyOf(c.card)">
                {{ c.card.kind }} · {{ c.card.name }} · {{ keyOf(c.card) }}{{ c.exact ? ' · 字段同名' : '' }}
              </option>
            </select>
          </label>
          <div v-if="!props.run" class="wide">
            <label>来源记录
              <select v-model="runId" :disabled="!runs.length" aria-label="来源记录">
                <option v-for="r in runs" :key="r.id" :value="r.id">#{{ r.id }} · {{ r.source }} · {{ r.created }} UTC</option>
              </select>
            </label>
            <small v-if="!runs.length">{{ loading ? '正在读取…' : '当前页没有可用的成功记录。' }}</small>
            <button v-if="more" class="link" :disabled="loading" @click="load(true)">加载更早的记录</button>
            <p v-if="loadError" class="error">{{ loadError }}</p>
          </div>
          <template v-if="run && outputs.length">
            <label>输出字段
              <select v-model="output" aria-label="输出字段">
                <option v-for="f in outputs" :key="f.name" :value="f.name">{{ f.label }} · {{ f.name }}（{{ f.format || f.unit || types[f.type] }}）</option>
              </select>
            </label>
            <label>目标输入
              <select v-model="input" aria-label="目标输入">
                <option value="" disabled>请核对含义并选择输入</option>
                <option v-for="f in inputs" :key="f.name" :value="f.name">{{ f.label }} · {{ f.name }}（{{ f.format || f.unit || types[f.type] }}）</option>
              </select>
            </label>
            <small class="wide">{{ inputs.find(f => f.name === input)?.description || '请核对字段含义和单位，类型相同不一定能直接使用。' }}</small>
            <label v-if="props.run && choice?.to.sample" class="wide row">
              <input v-model="useSample" type="checkbox">用目标条目的合成样例补充其他参数
            </label>
            <label v-if="perRow" class="wide">写入第几行的 {{ output }} 列
              <input v-model.number="row" type="number" min="1" step="1">
            </label>
            <template v-else-if="array">
              <label class="row"><input v-model="merge" type="checkbox">按键合并对象数组</label>
              <label v-if="merge">匹配键<input v-model="column" placeholder="如 key"></label>
            </template>
          </template>
          <small v-else-if="run" class="wide">此记录没有可用的匹配输出。</small>
        </div>
        <p v-if="error" role="alert" class="error">{{ error }}</p>
        <p v-else-if="pending">正在核对来源…</p>
        <template v-else-if="preview">
          <h3>带入预览</h3>
          <small v-if="perRow">只填入指定行的同名列。请核对行号和单位，补充该行的其他参数。</small>
          <small v-else-if="preview.binding.merge_by">按匹配键逐行合并，来源覆盖同名列。可在表单中补充其他列。</small>
          <small v-else>将替换目标字段。请核对单位与含义，确认后仍需手动运行。</small>
          <pre>{{ preview.file?.name ?? JSON.stringify(preview.value, null, 2) }}</pre>
        </template>
      </template>
    </article>
    <footer>
      <button @click="emit('close')">取消</button>
      <button class="primary" :disabled="!preview" @click="preview && emit('apply', preview)">带入运行表单</button>
    </footer>
  </dialog>
</template>

<style scoped>
select { width: 100%; margin-top: 4px; }
input[type=checkbox] { width: auto; margin: 0; }
h3 { margin-top: 16px; }
pre { max-height: 210px; overflow: auto; }
</style>
