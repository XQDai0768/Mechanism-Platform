<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId } from 'vue'
import { FileInput, ListTree, Play } from 'lucide-vue-next'
import { acceptFiles, fileProblem, type Parameter, bindingLabel, fileUrl, keyOf, message, request, types, type Binding, type Card, type Run, type Transfer } from './catalog'
import { collect, fieldsFor, fill, flatten } from './runForm'
import RunResult from './RunResult.vue'
import DependencyCheck from './DependencyCheck.vue'

const { card } = defineProps<{ card: Card }>()
const emit = defineEmits<{ history: []; transfer: [run?: Run] }>()
const formId = useId()
const tree = fieldsFor(card.inputs)
const outputs = card.outputs.filter(field => !field.name.includes('.'))
// A required child is conditional on its parent. The server checks these after grouping.
const fields = flatten(tree).map(f => ({ ...f, requiredAtRoot: f.required && !f.name.includes('.') }))
const values = ref(fill(fields, {}))
const bindings = ref<Record<string, Binding>>(Object.create(null))
const source = ref('手动输入')
const busy = ref(false)
const error = ref('')
const result = ref<Run>()
const output = ref<HTMLElement>()
// A file field can use a bundled sample path, a local File or a saved input.
type Selection = { part: File | string; name: string; preview?: string }
const picked = ref<Record<string, Selection>>(Object.create(null))

function remove(name: string) {
  const selection = picked.value[name]
  if (selection?.preview && selection.part instanceof File) URL.revokeObjectURL(selection.preview)
  delete picked.value[name]
  values.value[name] = ''
  reset()
}

function pick(field: Parameter, event: Event) {
  const {name} = field
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  remove(name)
  const problem = fileProblem(field, file)
  if (problem) {
    input.value = ''
    error.value = problem
    return
  }
  if (source.value.startsWith('synthetic:')) source.value = '手动输入'
  picked.value[name] = { part: file, name: file.name, preview: field.type === 'image' ? URL.createObjectURL(file) : undefined }
}

function clearFiles() {
  Object.keys(picked.value).forEach(remove)
}
onBeforeUnmount(clearFiles)

function reset() {
  result.value = undefined
  error.value = ''
}

function load(input?: Pick<Run, 'data' | 'source'> & Partial<Pick<Run, 'files' | 'id'>>) {
  reset()
  clearFiles()
  bindings.value = Object.create(null)
  values.value = fill(fields, input?.data ?? {})
  source.value = input?.source ?? '手动输入'
  for (const file of input?.files ?? []) {
    if (file.side !== 'input' || !input?.id) continue
    values.value[file.field] = ''
    picked.value[file.field] = {
      part: String(input.id), name: file.name,
      preview: file.media.startsWith('image/') ? fileUrl(card, input.id, file) : undefined,
    }
  }
}
function attach(transfer: Transfer) {
  if (transfer.useSample) load(card.sample)
  const { binding, value, file } = transfer
  remove(binding.input)
  for (const [id, old] of Object.entries(bindings.value)) {
    if (old.input === binding.input && (!binding.row || !old.row)) delete bindings.value[id]
  }
  const id = binding.row ? binding.input + '[' + binding.row + ']' : binding.input
  bindings.value[id] = binding
  if (!file) {
    values.value[binding.input] = typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
  }
  if (source.value === '手动输入') source.value = '复用历史输出'
  if (transfer.synthetic && !source.value.startsWith('synthetic:')) source.value = 'synthetic:' + source.value
}

function detach(name: string) {
  delete bindings.value[name]
  reset()
}
defineExpose({ load, attach, values })

async function calculate() {
  if (busy.value) return
  reset()
  busy.value = true
  try {
    // Resolve locked fields from the original record, avoiding JSON number rounding in the browser.
    const manual = { ...values.value }
    for (const binding of Object.values(bindings.value)) {
      if (!binding.merge_by && !binding.row) delete manual[binding.input]
    }
    const body = { source: source.value, data: collect(tree, manual), reuse: Object.values(bindings.value) }
    const path = '/' + keyOf(card) + '/runs'
    const files = Object.entries(picked.value)
    if (files.length) {
      const form = new FormData()
      form.append('metadata', JSON.stringify(body))
      for (const [name, file] of files) form.append('input:' + name, file.part)
      result.value = await request(path + '/files', 'POST', form)
    } else {
      result.value = await request(path, 'POST', body)
    }
  } catch (e) {
    error.value = message(e)
  } finally {
    busy.value = false
  }
  await nextTick()
  output.value?.scrollTo(0, 0)
  output.value?.scrollIntoView({ block: 'nearest' })
}
</script>

<template>
  <div class="run-layout">
    <div class="run-body">
      <form :id="formId" class="run-inputs" aria-label="运行参数" @submit.prevent="calculate" @input="reset">
        <fieldset :disabled="busy">
          <div class="row">
            <h3>输入参数</h3>
            <button v-if="card.sample" class="link push" type="button" @click="load(card.sample)">
              <FileInput :size="15"/>{{ card.composite?'填入发布样例':'填入合成样例' }}
            </button>
          </div>
          <DependencyCheck :text="card.dependencies" auto/>
          <button v-if="fields.length" type="button" class="link" @click="emit('transfer')">从其他条目复用结果</button>
          <div v-for="(link, id) in bindings" :key="id" class="binding row">
            <span>{{ bindingLabel(link) }}</span>
            <button type="button" class="link push" @click="detach(String(id))">解除复用</button>
          </div>
          <div class="form-grid">
            <template v-for="f in fields" :key="f.name">
              <div v-if="f.children.length" class="wide section-title">
                <strong>{{ f.label }}</strong> <small>{{ f.description }}</small>
              </div>
              <div v-else-if="f.type === 'file' || f.type === 'image'" class="wide file-field">
                <label>
                  {{ f.label }} <span v-if="f.required" class="danger">*</span>
                  <small>{{ f.format || (f.type === 'image' ? 'PNG / JPEG / WEBP' : '文件') }} · 最大 16 MiB</small>
                  <span v-if="bindings[f.name]" class="field-note">使用来源记录 #{{ bindings[f.name].run_id }} 的输出附件</span>
                  <input v-else-if="!picked[f.name] && !values[f.name]" type="file" :name="f.name" :required="f.requiredAtRoot"
                    :accept="acceptFiles(f)"
                    @change="pick(f, $event)">
                </label>
                <div v-if="picked[f.name] || values[f.name]" class="attachment">
                  <img v-if="picked[f.name]?.preview" :src="picked[f.name].preview" :alt="f.label + '预览'">
                  <div class="row">
                    <span>{{ picked[f.name]?.name ?? '包内样例 · ' + values[f.name] }}</span>
                    <button class="link push" type="button" @click="remove(f.name)">移除</button>
                  </div>
                </div>
                <small v-if="f.description" class="field-note">{{ f.description }}</small>
              </div>
              <label v-else :class="{wide: ['object','array'].includes(f.type)}">
                {{ f.label }} <small v-if="f.unit">({{ f.unit }})</small>
                <span v-if="f.required" class="danger"> *</span>
                <select v-if="f.type === 'boolean'" v-model="values[f.name]" :disabled="!!bindings[f.name]" :name="f.name" :required="f.requiredAtRoot">
                  <option value="">{{ f.required ? '请选择' : '未提供' }}</option>
                  <option value="true">是</option><option value="false">否</option>
                </select>
                <textarea v-else-if="f.type === 'array' || f.type === 'object'" v-model="values[f.name]"
                  :readonly="!!bindings[f.name] && !bindings[f.name].merge_by"
                  :name="f.name" :required="f.requiredAtRoot" rows="6" spellcheck="false" :placeholder="'JSON ' + types[f.type]"/>
                <input v-else v-model="values[f.name]" :name="f.name" :required="f.requiredAtRoot"
                  :readonly="!!bindings[f.name]"
                  :type="f.type === 'string' ? 'text' : 'number'" :min="f.minimum" :max="f.maximum"
                  :step="f.type === 'integer' ? 1 : 'any'" :placeholder="f.required ? '请输入' + f.label : '选填'">
                <small v-if="f.description" class="field-note">{{ f.description }}</small>
              </label>
            </template>
            <label class="wide">数据来源 <span class="danger">*</span>
              <input v-model="source" name="source" maxlength="100" required pattern=".*\S.*" placeholder="如试验批次或数据文件名">
            </label>
          </div>
        </fieldset>
      </form>
      <section ref="output" class="output" aria-live="polite">
        <p v-if="error" role="alert" class="error">{{ error }}</p>
        <template v-else-if="result">
          <RunResult :card="card" :run="result" can-forward @forward="emit('transfer', $event)"/>
          <button class="link" @click="emit('history')">查看运行记录 →</button>
        </template>
        <div v-else class="output-fields">
          <div class="row">
            <ListTree :size="17"/><h3>输出参数</h3><span class="counter">{{ outputs.length }}</span>
            <small class="push">{{ busy ? '正在计算…' : '等待计算' }}</small>
          </div>
          <div v-for="f in outputs" :key="f.name" class="output-field">
            <div class="row">
              <strong>{{ f.label }}</strong><small v-if="!f.required">可选</small>
              <span class="datatype push">{{ f.format || types[f.type] }}{{ f.unit ? ' · ' + f.unit : '' }}</span>
            </div>
            <code>{{ f.name }}</code>
            <p v-if="f.description">{{ f.description }}</p>
          </div>
          <small>运行后将在此显示结果，并保存至运行记录。</small>
        </div>
      </section>
    </div>
    <div class="actions">
      <button class="primary" :form="formId" type="submit" :disabled="busy"><Play :size="15"/>{{ busy ? '计算中…' : '开始计算' }}</button>
      <button type="button" :disabled="busy" @click="load()">清空</button>
    </div>
  </div>
</template>
