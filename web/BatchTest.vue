<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Download, Play } from 'lucide-vue-next'
import { keyOf, message, request, versionLabel, type Entry } from './catalog'
import { downloadJSON, evaluate, type Dataset, type Report } from './evaluation'
import EvaluationReport from './EvaluationReport.vue'

const { entry, versions } = defineProps<{ entry: Entry; versions: Entry[] }>()
const key = keyOf(entry.card)
const path = '/' + key + '/evaluations'
const others = versions.filter(e => e.executable && keyOf(e.card) !== key)
const acceptsFiles = entry.card.inputs.some(f => ['image', 'file'].includes(f.type))
const compare = ref<string[]>([])
const history = ref<{id: number; source: string; created: string}[]>([])
const report = ref<Report>()
const dataset = ref<Dataset>()
const file = ref<File>()
const picker = ref<HTMLInputElement>()
const attachments = ref<HTMLInputElement>()
const error = ref('')
const busy = ref(false)
const done = ref(0)
const last = ref('')
const total = computed(() => (dataset.value?.cases.length ?? 0) * (compare.value.length + 1))

async function loadFile(input?: File) {
  error.value = ''
  dataset.value = file.value = undefined
  report.value = undefined
  if (attachments.value) attachments.value.value = ''
  if (!input) return
  try {
    if (input.size > 2 * 1024 * 1024) throw new Error('JSON 文件最大 2 MiB')
    const data = JSON.parse(await input.text())
    if (typeof data?.source !== 'string' || !data.source.trim() || !Array.isArray(data.cases) || !data.cases.length)
      throw new Error('数据集需要 source 来源和非空 cases 数组，请检查测试集格式')
    if (data.cases.length > 500) throw new Error('单批最多 500 条样本，请拆分数据集')
    dataset.value = data
    file.value = input
  } catch (e) {
    error.value = e instanceof SyntaxError ? '请检查 JSON 文件格式和编码' : message(e)
  }
}

async function sample(download: boolean) {
  error.value = ''
  try {
    const data = await request('/' + key + '/dataset')
    if (download) return downloadJSON(key + '-dataset', data)
    picker.value!.value = ''
    await loadFile(new File([JSON.stringify(data)], 'synthetic.json'))
  } catch (e) { error.value = message(e) }
}

async function openReport(id: number) {
  error.value = ''
  try { report.value = await request(path + '/' + id) }
  catch (e) { error.value = message(e) }
}

async function run() {
  if (busy.value || !file.value) return
  const form = new FormData()
  form.append('dataset', file.value)
  for (const other of compare.value) form.append('compare', other)
  for (const attachment of Array.from(attachments.value?.files ?? [])) form.append('attachment', attachment)
  busy.value = true
  error.value = last.value = ''
  done.value = 0
  report.value = undefined
  try {
    const result = await evaluate(path, form, (count, label) => { done.value = count; last.value = label })
    report.value = result
    history.value.unshift({id: result.id, source: result.dataset.source, created: result.created})
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

onMounted(async () => {
  try { history.value = await request(path) }
  catch (e) { error.value = message(e) }
})
</script>

<template>
  <section class="batch">
    <fieldset v-if="entry.executable" :disabled="busy">
      <div class="row">
        <h3>测试数据集</h3>
        <button v-if="entry.card.sample?.expected" class="link push" @click="sample(false)">载入样例</button>
        <button v-if="entry.card.sample?.expected" class="link" @click="sample(true)"><Download :size="15"/>下载模板</button>
      </div>
      <div class="form-grid">
        <label :class="{wide: !acceptsFiles}">导入 JSON · 最多 500 条
          <input ref="picker" type="file" accept=".json,application/json" @change="loadFile(picker?.files?.[0])">
        </label>
        <label v-if="acceptsFiles">数据集附件 · 可多选
          <input ref="attachments" type="file" multiple>
        </label>
      </div>
      <details>
        <summary>数据集格式与评价规则</summary>
        <p>source 填写数据来源。cases 每条包含唯一 id、输入 data 和真实结果 expected。field 留空比对完整输出，指定时只比对该输出字段。positive 列出正类值。没有正样本时不计算查全率。</p>
        <p>数组输出可用 item_key 指定位置标识，用 item_label 指定判定字段，expected 按位置给出真实类别。按编号对齐，缺少的预测记为错误。</p>
        <p v-if="acceptsFiles">附件通过每条样本的 files 指定，如 {"photo":"工件01.png"}。请从 data 移除该字段，选择对应文件。对比时所有版本共享一套附件，单件最大 16 MiB，每批合计 128 MiB。</p>
        <p>每次执行会保存运行记录和附件，批次完成后另存评价报告。请使用脱敏数据。</p>
      </details>
      <p v-if="dataset" class="hint">{{ file?.name }} · {{ dataset.source }} · {{ dataset.cases.length }} 条 · {{ dataset.field || '完整输出' }} · 正类 {{ JSON.stringify(dataset.positive || []) }}</p>
      <div class="row versions">
        <h3>对比版本</h3><span class="version">当前 {{ versionLabel(entry.card.version) }}</span>
        <label v-for="other in others" :key="other.revision" class="check">
          <input type="checkbox" v-model="compare" :value="keyOf(other.card)"
            :disabled="compare.length >= 10 && !compare.includes(keyOf(other.card))">{{ versionLabel(other.card.version) }}
        </label>
        <small v-if="!others.length">暂无其他可执行版本，可先评价当前版本。</small>
      </div>
      <div class="actions">
        <button class="primary" :disabled="!file" @click="run"><Play :size="15"/>{{ busy ? '测试中…' : '开始批量测试' }}</button>
        <small v-if="total">{{ busy ? done + ' / ' + total + ' · ' + (last || '正在校验') : '共 ' + total + ' 次计算' }}</small>
      </div>
      <progress v-if="busy" :value="done" :max="total"/>
    </fieldset>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="history.length" class="row past">
      <h3>评价报告</h3>
      <select aria-label="历史报告" :value="report?.id || ''" :disabled="busy" @change="openReport(Number(($event.target as HTMLSelectElement).value))">
        <option value="" disabled>查看历史报告（{{ history.length }}）</option>
        <option v-for="row in history" :key="row.id" :value="row.id">
          #{{ row.id }} · {{ row.source }} · {{ new Date(row.created.replace(' ', 'T') + 'Z').toLocaleString() }}
        </option>
      </select>
      <button v-if="report" class="link" @click="downloadJSON(entry.card.id + '-report-' + report.id, report)"><Download :size="15"/>导出报告</button>
    </div>
    <EvaluationReport v-if="report" :key="report.id" :report="report"/>
    <small v-else-if="!busy && !history.length">暂无评价报告</small>
  </section>
</template>
