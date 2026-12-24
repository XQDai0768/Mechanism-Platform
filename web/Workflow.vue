<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { CheckCircle2, Download, Play, Upload, Workflow, X } from 'lucide-vue-next'
import OutputPreview from './OutputPreview.vue'
import { workflowRequest, type Design } from './design'
import { keyOf, isAttachment, message, type Entry, type Card } from './catalog'
import { downloadJSON } from './evaluation'

interface Definition {
  name: string
  nodes: {id: string; algorithm: string; inputs: Record<string,string>; foreach?: string}[]
  outputs: Record<string,string>
}
interface Trial { workflow: Definition; data: Record<string,unknown>; source: string }
interface Stage { id: string; algorithm: string; name: string; parents: string[]; count: number }
interface Result {
  files?: Record<string, {name:string; media:string; data:string; rows?:string[][]}>
  status: 'validated' | 'ok' | 'error'
  plan: Stage[]
  steps: { id: string; elapsed_ms: number; status: string; output?: object; error?: string }[]
  output: Record<string,unknown> | null
  error?: string
}

const props = defineProps<{ design:Design; uploads:Map<string,File>; entries: Entry[]; initial: Trial; base?: string; pinned?: Record<string,Card> }>()
const emit = defineEmits<{ close: [] }>()
const modal = ref<HTMLDialogElement>()
const file = ref<HTMLInputElement>()
const definition = ref('')
const data = ref('')
const source = ref('')
const selected = ref('')
const tab = ref('流程定义')
const error = ref('')
const busy = ref(false)
const result = ref<Result>()
const checked = ref<Trial>()
const library = computed(() => props.entries.filter(e => e.executable))
const lookup = ref('')
const card = computed(() => library.value.find(e => keyOf(e.card) === lookup.value)?.card)
const node = computed(() => checked.value?.workflow.nodes.find(n => n.id === selected.value))
const step = computed(() => result.value?.steps.find(s => s.id === selected.value))
const pretty = (value: unknown) => JSON.stringify(value, null, 2)
const labels = computed(() => Object.entries(checked.value?.workflow.outputs ?? {}).map(([key, path]) => {
  const [id, field] = path.split('.')
  const alg = result.value?.plan.find(n => n.id === id)?.algorithm
  const source = (alg && props.pinned?.[alg]) || props.entries.find(e => keyOf(e.card) === alg)?.card
  const param = (id === 'input' ? props.design.inputs : source?.outputs)?.find(p => p.name === field)
  return {key, label: param?.label ?? key, unit: param?.unit, value: result.value?.output?.[key]}
}))

// Each stage is placed just after its last dependency. The server returns topological order.
const graph = computed(() => {
  const layers: Stage[][] = []
  const depths = new Map<string,number>()
  for (const item of result.value?.plan ?? []) {
    const depth = Math.max(-1, ...item.parents.map(id => depths.get(id)!)) + 1
    depths.set(item.id, depth)
    if (!layers[depth]) layers[depth] = []
    layers[depth].push(item)
  }
  const height = Math.max(1, ...layers.map(l => l.length)) * 112
  const boxes = layers.flatMap((layer,i) => layer.map((n,j) => ({
    ...n, x: 16+i*252, y: (height-layer.length*112)/2+j*112+9,
    step: result.value?.steps.find(s => s.id === n.id),
  })))
  const paths = boxes.flatMap(to => to.parents.map(id => {
    const from = boxes.find(b => b.id === id)!
    const x = from.x+196, y = from.y+47, end = to.y+47
    return 'M '+x+' '+y+' C '+(x+30)+' '+y+' '+(to.x-30)+' '+end+' '+(to.x-4)+' '+end
  }))
  return {boxes, paths, height, width: layers.length*252-24}
})

watch([definition, data, source], () => {
  result.value = checked.value = undefined
  error.value = ''
}, {flush:'sync'})

async function submit(run: boolean) {
  busy.value = true
  error.value = ''
  if (result.value) {
    result.value = {...result.value, status: 'validated', steps: [], output: null}
    tab.value = '节点详情'
  }
  try {
    const body: Trial = {workflow: JSON.parse(definition.value), data: JSON.parse(data.value), source: source.value}
    const response: Result = await workflowRequest(run?'run':'validate',
      props.base?'?base='+encodeURIComponent(props.base):'',body,props.design,props.uploads)
    checked.value = body
    result.value = response
    selected.value = response.steps.find(s => s.error)?.id ?? response.plan[0].id
    tab.value = response.status === 'ok' ? '最终输出' : '节点详情'
    error.value = response.error ?? ''
  } catch (e) {
    result.value = checked.value = undefined
    if (tab.value === '节点详情') tab.value = '流程定义'
    error.value = e instanceof SyntaxError ? '请检查流程定义和输入数据的 JSON 格式。' : message(e)
  } finally { busy.value = false }
}

async function load(body: Trial, run = false) {
  if (!body?.workflow || !body.data || typeof body.source !== 'string') throw Error('请导入带流程、输入和来源的试运行文件。')
  definition.value = pretty(body.workflow)
  data.value = pretty(body.data)
  source.value = body.source
  tab.value = '流程定义'
  await submit(run)
}

async function importTrial() {
  const item = file.value?.files?.[0]
  if (!item) return
  file.value!.value = ''
  try { await load(JSON.parse(await item.text())) }
  catch (e) { error.value = message(e) }
}
onMounted(async () => {
  modal.value?.showModal()
  try {
    await load(props.initial,true)
  } catch (e) { error.value = message(e) }
})
</script>

<template>
  <dialog class="flow" ref="modal" @cancel.prevent="!busy && emit('close')">
    <div class="dialog-title">
      <h2 class="row"><Workflow :size="20"/>组合试运行</h2>
      <button class="icon" aria-label="关闭" :disabled="busy" @click="emit('close')"><X/></button>
    </div>
    <fieldset :disabled="busy">
      <div class="row tools">
        <button @click="file?.click()"><Upload :size="15"/>导入</button>
        <input hidden ref="file" type="file" accept=".json" @change="importTrial">
        <button :disabled="!checked" title="包含流程定义、输入数据和来源" @click="downloadJSON('workflow-trial', checked)"><Download :size="15"/>导出试运行文件</button>
        <button class="push" @click="submit(false)"><CheckCircle2 :size="16"/>校验流程</button>
        <button class="primary" @click="submit(true)"><Play :size="16"/>{{ busy ? '处理中…' : '运行组合' }}</button>
      </div>
      <div v-if="error" role="alert" class="error">{{ error }}</div>
      <div v-if="result" class="canvas">
        <div class="diagram" :style="{height: graph.height+'px', width: graph.width+'px'}">
          <svg :width="graph.width" :height="graph.height" aria-hidden="true">
            <defs><marker id="flow-tip" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0 L6 3 L0 6Z" fill="#728eb7"/></marker></defs>
            <path v-for="p in graph.paths" :key="p" :d="p" stroke="#728eb7" stroke-width="1.7" marker-end="url(#flow-tip)" fill="none"/>
          </svg>
          <button v-for="n in graph.boxes" :key="n.id" class="node" :class="n.step?.status" :style="{left:n.x+'px',top:n.y+'px'}"
            :aria-pressed="tab === '节点详情' && selected === n.id" @click="selected=n.id; tab='节点详情'">
            <span><b>{{ n.id }}</b>{{ n.step ? (n.step.error ? '失败' : '完成') + ' · ' + n.step.elapsed_ms.toFixed(2) + ' ms' : result.status === 'error' ? '未执行' : '待运行' }}</span>
            <strong :title="n.name">{{ n.name }}</strong>
          </button>
        </div>
      </div>
      <div class="row summary">
        <span v-if="busy">正在处理流程…</span>
        <span v-else-if="result">{{ checked?.workflow.name }} · {{ result.plan.length }} 个节点 · {{ result.status === 'validated' ? '校验通过，尚未执行' : result.status === 'ok' ? '运行成功' : '运行中止' }}</span>
        <span v-else>编辑后请重新校验，或直接运行。</span>
        <small class="push">试运行不入库，导出的 JSON 不包含附件</small>
      </div>
      <nav>
        <button v-for="label in ['流程定义','输入数据','节点详情','最终输出']" :key="label" :class="{chosen: tab===label}"
          :disabled="(label==='节点详情' && !result) || (label==='最终输出' && !result?.output)" @click="tab=label">{{ label }}</button>
      </nav>
      <article v-if="tab==='流程定义'" class="definition">
        <textarea v-model="definition" aria-label="流程定义" spellcheck="false"/>
        <div>
          <h3>字段连接</h3>
          <p>左边填当前节点的输入名，右边填来源。用 <code>input.字段名</code> 读取原始输入，用 <code>A.字段名</code> 读取节点 A 的输出。</p>
          <p>按行计算时，foreach 指向原始数组。用 <code>item.字段名</code> 读取当前行，用 <code>A.items</code> 取得补充结果后的数组。</p>
          <select v-model="lookup" aria-label="查看可用算法和模型">
            <option value="">查看可用算法和模型</option>
            <option v-for="e in library" :key="keyOf(e.card)" :value="keyOf(e.card)">{{ e.card.name }} · {{ e.card.version }}</option>
          </select>
          <div v-if="card" class="reference"><code>{{ keyOf(card) }}</code>
            <div>输入 {{ card.inputs.map(f => f.name + (f.required ? ' *' : '')).join('、') }}</div>
            <div>输出 {{ card.outputs.map(f => f.name).join('、') }}</div>
          </div>
        </div>
      </article>
      <article v-else-if="tab==='输入数据'">
        <label>数据来源<input v-model.trim="source" placeholder="使用自有数据时请填写真实来源"></label>
        <p v-for="f in design.inputs.filter(isAttachment)" :key="f.name">{{ f.label }} · {{ uploads.get(f.value)?.name }}（请在画布起点更换附件）</p>
        <textarea v-model="data" aria-label="输入数据" spellcheck="false"/>
      </article>
      <article v-else-if="tab==='节点详情' && node">
        <div class="row"><h3>{{ node.id }} · {{ result?.plan.find(s => s.id === selected)?.name }}</h3><code>{{ node.algorithm }}</code></div>
        <p v-if="node.foreach">逐行处理 {{ node.foreach }}，输出保留每行原有字段。</p>
        <div class="wires"><code v-for="(path,key) in node.inputs" :key="key">{{ path }} → {{ key }}</code></div>
        <pre v-if="step?.output">{{ pretty(step.output) }}</pre>
        <small v-else>点击上方节点可查看输入映射，运行后显示中间结果。</small>
      </article>
      <article v-else-if="result?.output">
        <div class="values">
          <div v-for="v in labels.filter(l => typeof l.value === 'number')" :key="v.key">
            <small>{{ v.label }}</small><strong>{{ Number(v.value).toLocaleString('zh-CN',{maximumFractionDigits:5}) }} {{ v.unit }}</strong>
          </div>
        </div>
        <OutputPreview v-for="v in labels.filter(l => typeof l.value !== 'number')" :key="v.key"
          :label="v.label" :value="v.value" :file="result.files?.[v.key]"/>
        <details><summary>查看原始输出</summary><pre>{{ pretty(result.output) }}</pre></details>
      </article>
    </fieldset>
  </dialog>
</template>

<style scoped>
.flow { width:min(1040px,96vw) }
fieldset { margin:0; padding:0; border:0; min-width:0 }
.row { flex-wrap:wrap }
.tools,.summary { padding:12px 22px }
.tools select { width:min(310px,100%) }
.tools button { font-size:13px }
.summary { font-size:13px; color:#395e90 }
.canvas { overflow:auto; max-height:292px; background:radial-gradient(#d9e3f1 .8px,transparent .9px) 0 0/15px 15px,#f6f9fd; border-block:1px solid var(--line) }
.diagram { margin:auto; position:relative }
.node { position:absolute; width:196px; height:94px; display:block; padding:10px 12px; text-align:left; white-space:normal; border-color:#bfd2eb; box-shadow:0 3px 6px #16385809 }
.node[aria-pressed=true] { outline:2px solid var(--blue); outline-offset:1px }
.node span { display:flex; align-items:center; gap:8px; color:#53749e; font-size:12px }
.node b { display:block; background:#e7efff; color:#2058bf; padding:1px 7px; max-width:90px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; border-radius:5px }
.node.ok b { background:#d7f5ed; color:#067455 }
.node.ok { border-color:#94d6c4 }
.node.error { border-color:#cd5757 }
.node strong { display:-webkit-box; overflow:hidden; -webkit-line-clamp:2; -webkit-box-orient:vertical; line-height:1.4; margin-top:6px; font-size:14px; font-weight:550; text-wrap:balance }
article { min-height:168px }
.definition { display:grid; grid-template-columns:1.5fr 1fr; gap:18px; font-size:13px }
.reference { margin-top:8px }
textarea { width:100%; height:260px; resize:vertical; font:13px/1.6 Consolas,monospace; margin-top:8px }
.wires,.values { display:flex; flex-wrap:wrap; gap:8px; margin:12px 0 }
.wires code,.values div { background:#f1f6fd; border-radius:6px; padding:4px 10px; color:#305d98 }
.values div { flex:1; min-width:124px; padding:10px 14px }
.values strong { display:block; font-size:17px }
pre { max-height:240px; margin-bottom:0; font-size:13px }
@media(max-width:760px) { .definition { grid-template-columns:1fr } }
</style>
