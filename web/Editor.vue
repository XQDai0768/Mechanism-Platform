<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { FileCode2, Plus, Trash2, X } from 'lucide-vue-next'
import DependencyCheck from './DependencyCheck.vue'
import { fileFormats, isAttachment, api, categories, kinds, keyOf, message, request, versionLabel, types, type Card, type Entry, type Kind, type Mode, type Parameter, type User } from './catalog'

const props = defineProps<{ user: User, mode: Mode, entry?: Entry, kind: Kind | '', category: string }>()
const emit = defineEmits<{ close: [], saved: [key: string, published: boolean] }>()
const modal = ref<HTMLDialogElement>()
const busy = ref(false)
const error = ref('')
const chooseOwner = props.user.admin && (props.mode === 'create' || props.mode === 'edit')
type Owner = Pick<User, 'username' | 'nickname'>
const owners = ref<Owner[]>([props.user])
const currentOwner = props.mode === 'create' ? props.user : props.entry!.owner
const initialOwner = currentOwner.username ?? '@other'
const owner = ref(initialOwner)
const editing = props.mode === 'edit'
const bound = editing && props.entry?.bound
const updating = props.mode === 'update'
const original = props.mode === 'create' ? undefined : props.entry?.card
const title = { create: '新增算法或模型', edit: '编辑信息', version: '新建版本', update: '更新版本' }[props.mode]
const tagText = ref(original?.tags?.join('、') || '')
const groups = ['inputs','outputs'] as const
const python = ref(updating)
const script = ref<HTMLInputElement>()
const imported = ref(false)
const trusted = ref(false)
const sample = updating ? original?.sample : undefined
const provideSample = ref(!!sample)
const sampleSource = ref(sample?.source ?? '')
const dataset = ref<unknown>(sample?.dataset)
const sampleInput = ref(sample ? JSON.stringify(sample.data, null, 2) : '')
const expected = ref(sample?.expected ? JSON.stringify(sample.expected, null, 2) : '')

function newField(): Parameter {
  return { name: '', label: '', type: 'number', unit: '', required: true, description: '' }
}

const draft = reactive<Card>({
  id: original?.id || '',
  version: updating || props.mode === 'version' ? '' : original?.version || '1.0',
  name: original?.name || '',
  kind: original?.kind || props.kind || '算法',
  type: original?.type || props.category,
  applications: [],
  scope: original?.scope || '',
  reference: original?.reference || '',
  documentation_url: original?.documentation_url || '',
  dependencies: original?.dependencies || '',
  inputs: original ? original.inputs.map(f => ({...f})) : [newField()],
  outputs: original ? original.outputs.map(f => ({...f})) : [newField()],
})

function updateType(field: Parameter) {
  delete field.format
  if (isAttachment(field)) field.unit = ''
  if (!['number','integer'].includes(field.type)) {
    delete field.minimum
    delete field.maximum
  }
}

function parseObject(text: string, label: string) {
  let value
  try { value = JSON.parse(text) }
  catch { throw new Error(label + '的 JSON 格式有误') }
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error(label + '必须是 JSON 对象')
  return value
}

function packageForm() {
  const file = script.value?.files?.[0]
  if (!file?.name.toLowerCase().endsWith('.zip') || !file.size || file.size > 256 * 1024 * 1024)
    throw new Error('请选择非空且不超过 256 MiB 的 ZIP 包')
  const body = new FormData()
  body.append('package', file)
  return body
}

async function readDescription() {
  error.value = ''
  trusted.value = false
  busy.value = true
  try {
    const {card, sample} = await request('/python?preview=true', 'POST', packageForm())
    Object.assign(draft, card, {type: card.type || ''})
    tagText.value = card.tags.join('、')
    provideSample.value = !!sample
    sampleSource.value = sample?.source ?? ''
    dataset.value = sample?.dataset
    sampleInput.value = sample ? JSON.stringify(sample.data, null, 2) : ''
    expected.value = sample?.expected ? JSON.stringify(sample.expected, null, 2) : ''
    imported.value = true
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

async function importSample(event: Event) {
  const picker = event.target as HTMLInputElement
  const file = picker.files?.[0]
  if (!file) return
  picker.value = ''
  busy.value = true
  error.value = ''
  try {
    if (file.size > 1024 * 1024) throw Error('样例 JSON 不能超过 1 MiB')
    const doc = parseObject(await file.text(), '样例文件')
    if (!doc.data || Array.isArray(doc.data) || typeof doc.data !== 'object') throw Error('样例必须包含 data 对象')
    if (doc.expected !== undefined && (!doc.expected || Array.isArray(doc.expected) || typeof doc.expected !== 'object'))
      throw Error('expected 应为预期输出对象')
    sampleInput.value = JSON.stringify(doc.data, null, 2)
    expected.value = doc.expected ? JSON.stringify(doc.expected, null, 2) : ''
    dataset.value = doc.dataset
    sampleSource.value = typeof doc.source === 'string' ? doc.source : ''
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

async function publish(query: string) {
  const body = packageForm()
  body.append('metadata', JSON.stringify({
    card: definition(), revision: editing ? props.entry!.revision : undefined,
    trusted: trusted.value,
    dataset: provideSample.value ? dataset.value : undefined,
    sample_source: provideSample.value && sampleSource.value.trim() || undefined,
    data: provideSample.value ? parseObject(sampleInput.value, '样例输入') : undefined,
    expected: provideSample.value && expected.value.trim() ? parseObject(expected.value, '预期输出') : undefined,
  }))
  return request('/python' + query, 'POST', body)
}

function definition() {
  return {
    ...draft, applications: undefined, id: draft.id || undefined, type: draft.kind === '算法' ? draft.type : undefined,
  }
}

async function save() {
  if (busy.value) return
  error.value = ''
  if (updating && draft.version === original?.version) {
    error.value = '请使用新的版本号，原版本将保留。'
    return
  }
  draft.tags = tagText.value.split(/[,，、]/).map(s => s.trim()).filter(Boolean)
  for (const group of groups) {
    const fields = draft[group]
    if (new Set(fields.map(f => f.name)).size !== fields.length) {
      error.value = '同一组内的参数标识不能重复'
      return
    }
    for (const field of fields) {
      if (!bound && isAttachment(field) && !field.format) {
        error.value = '请选择文件格式 · ' + field.label
        return
      }
      for (const limit of ['minimum','maximum'] as const) {
        if (typeof field[limit] !== 'number') delete field[limit]
      }
      if (field.minimum != null && field.maximum != null && field.minimum > field.maximum) {
        error.value = field.label + '的下限不能大于上限'
        return
      }
    }
  }
  busy.value = true
  try {
    const params = new URLSearchParams()
    if (chooseOwner && (!editing || owner.value !== initialOwner)) params.set('owner', owner.value)
    if (editing && !python.value) params.set('revision', props.entry!.revision)
    const query = params.size ? '?' + params : ''
    const path = editing ? '/' + keyOf(draft) : ''
    const {key} = python.value ? await publish(query) : await request(path + query, editing ? 'PUT' : 'POST', definition())
    emit('saved', key, python.value)
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
onMounted(async () => {
  modal.value?.showModal()
  if (!chooseOwner) return
  try {
    owners.value = await api('/api/auth/users')
  } catch (e) { error.value = message(e) }
})
</script>

<template>
  <dialog ref="modal" class="editor" @cancel.prevent="!busy && emit('close')">
    <form @submit.prevent="save">
      <div class="dialog-title">
        <h2>{{ title }}</h2>
        <button type="button" class="icon" aria-label="关闭" :disabled="busy" @click="emit('close')"><X/></button>
      </div>
      <article :inert="busy">
        <p v-if="bound" class="hint">已绑定实现。要修改代码、权重或参数，请新建版本。</p>
        <template v-else>
          <p v-if="updating" class="hint">基于 {{ versionLabel(original?.version) }} 发布新版本。请上传新包，填写新版本号并核对参数和样例。原版本及其记录会保留。</p>
          <div v-else-if="user.can_upload" class="method">
            <button type="button" :aria-pressed="!python" @click="python = false; error = ''">仅登记信息</button>
            <button type="button" :aria-pressed="python" @click="python = true; error = ''"><FileCode2 :size="16"/>上传 ZIP 包</button>
          </div>
          <div v-show="python" class="upload">
            <div class="row">
              <strong>Python ZIP 包</strong>
            </div>
            <small>将 <code>main.py</code> 和所需模块、配置、权重一起压缩为 ZIP，最大 256 MiB。<br>
              入口函数 <code>evaluate(data, parameters)</code> 返回字典。第三方依赖需提前安装。<br>原包可供下载，请提前移除不希望共享的文件和数据。</small>
            <input ref="script" type="file" aria-label="ZIP 包" accept=".zip" :required="python" @change="trusted = false; imported = false; error = ''">
            <div v-if="mode === 'create'" class="row">
              <button type="button" class="link" @click="readDescription">读取包内说明</button>
              <small>{{ imported ? '已读取包内说明，请核对标识和样例。' : '从完整导出包填入下方表单，不执行代码。' }}</small>
            </div>
          </div>
        </template>
        <div class="form-grid">
          <label :class="{wide: draft.kind === '模型'}">入库类型
            <select v-model="draft.kind" :disabled="original?.composite" required aria-label="入库类型">
              <option v-for="k in kinds" :key="k">{{ k }}</option>
            </select>
          </label>
          <label v-if="draft.kind === '算法'">用途分类
            <select v-model="draft.type" required aria-label="用途分类">
              <option value="" disabled>请选择分类</option>
              <option v-for="c in categories" :key="c">{{ c }}</option>
            </select>
          </label>
          <small v-if="draft.kind === '算法'" class="wide">计算步骤、规则或训练程序选“算法”。用途难以归类时选“其他”。</small>
          <small v-else class="wide">模型用于保存带训练权重或标定参数的成果。</small>
          <label>{{ draft.kind }}名称<input v-model.trim="draft.name" required maxlength="100" placeholder="填写名称"></label>
          <label>所属应用
            <select v-if="chooseOwner" v-model="owner" aria-label="所属应用" required>
              <option v-for="u in owners" :key="u.username" :value="u.username">{{ u.nickname }}（{{ u.username }}）</option>
              <option value="@other">其他应用</option>
            </select>
            <input v-else readonly :value="currentOwner.nickname">
          </label>
          <small v-if="chooseOwner && editing && owner !== initialOwner" class="wide">
            保存后，同一标识下的所有版本将一起转交，仅管理员和新归属账号可以管理这些版本。
          </small>
          <small v-else-if="chooseOwner && owner === '@other'" class="wide">未注册的应用由管理员代管，注册后可在编辑信息中转交。</small>
          <label>{{ draft.kind }}标识<input v-model.trim="draft.id" :disabled="!!original" pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}" title="字母或数字开头，可使用英文句点、下划线和连字符" placeholder="留空自动生成"></label>
          <label>版本号<input v-model.trim="draft.version" required :disabled="editing" pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}" placeholder="如 1.1"></label>
          <label class="wide">用途与适用范围<textarea v-model.trim="draft.scope" required maxlength="1000" rows="2"/></label>
          <label>标签（选填）<input v-model="tagText" placeholder="用顿号分隔，最多 20 项"></label>
          <label class="wide">接口文档地址（选填）<input v-model.trim="draft.documentation_url" type="url" maxlength="1000" placeholder="已有的 HTTP 或 HTTPS 文档链接"></label>
          <div class="wide">
            <label>运行依赖（选填）<textarea v-model="draft.dependencies" maxlength="1000" rows="2" placeholder="每行一项，如 Pillow>=11,<14 或 Python>=3.10。无第三方包时写 Python 标准库。"/></label>
            <DependencyCheck :text="draft.dependencies"/>
          </div>
          <label class="wide">{{ draft.kind }}来源（选填）<input v-model.trim="draft.reference" maxlength="500" :disabled="bound" placeholder="原始系统、文件或技术文档"></label>
        </div>
        <template v-if="!bound">
          <section v-for="group in groups" :key="group">
            <div class="row">
              <h3>{{ group === 'inputs' ? '输入参数' : '输出参数' }}</h3>
              <button type="button" class="link push" @click="draft[group].push(newField())"><Plus :size="16"/>添加参数</button>
            </div>
            <div v-for="(field,index) in draft[group]" :key="index" class="field">
              <div class="row">
                <input v-model.trim="field.name" aria-label="参数标识" required pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}" placeholder="字段标识">
                <input v-model.trim="field.label" aria-label="参数名称" required maxlength="100" placeholder="中文名称">
                <select v-model="field.type" aria-label="字段类型" @change="updateType(field)">
                  <option v-for="(label, value) in types" :key="value" :value="value">{{ label }}</option>
                </select>
                <label class="check"><input type="checkbox" v-model="field.required">{{ group==='inputs' ? '必填' : '必返' }}</label>
                <button type="button" class="icon" title="删除参数" :disabled="group==='outputs' && draft.outputs.length===1" @click="draft[group].splice(index,1)"><Trash2 :size="16"/></button>
              </div>
              <div class="row">
                <input v-model.trim="field.description" aria-label="字段说明" maxlength="500" placeholder="字段说明">
                <select v-if="isAttachment(field)" v-model="field.format" required aria-label="文件格式" class="short">
                  <option :value="undefined" disabled>选择格式</option>
                  <option v-for="(_,format) in fileFormats(field)" :key="format" :value="format">{{ format }}</option>
                </select>
                <input v-else v-model.trim="field.unit" aria-label="单位" class="short" maxlength="32" placeholder="单位">
                <template v-if="['number','integer'].includes(field.type)">
                  <input v-model.number="field.minimum" type="number" step="any" aria-label="下限" class="short" placeholder="下限">
                  <input v-model.number="field.maximum" type="number" step="any" aria-label="上限" class="short" placeholder="上限">
                </template>
              </div>
            </div>
          </section>
          <section v-if="python" class="sample-check">
            <label class="trust"><input type="checkbox" v-model="provideSample">提供可一键填入的样例（选填）</label>
            <small v-if="!provideSample">仅检查 ZIP 结构和入口语法，不执行算法。其他用户需自行填写输入。下载原包仍能看到包内文件。</small>
            <template v-else>
              <div v-if="dataset" class="row">
                <small>样例包含批量测试集，将一起共享。</small>
                <button type="button" class="link" @click="dataset=undefined">移除测试集</button>
              </div>
              <small>请提供可共享的数据。填写输入会验证运行，另填预期输出后可自检。也可导入含 data 对象的 JSON 文件，expected 和 source 选填。</small>
              <div class="form-grid">
                <label>导入样例 JSON<input type="file" accept=".json,application/json" @change="importSample"></label>
                <label>样例来源（选填）<input v-model="sampleSource" maxlength="100" placeholder="创作者提供"></label>
              </div>
              <small v-if="[...draft.inputs, ...draft.outputs].some(f => ['image','file'].includes(f.type))" class="field-note">
                图片与文件须选择固定格式。CSV 按 UTF-8 编码、逗号分隔，TXT 和 JSON 使用 UTF-8。样例输入放在包内 samples/，运行时将结果写入 outputs/ 并返回路径。自检会检查扩展名和文件内容，不比对文件内容。
              </small>
              <div class="form-grid">
                <label>样例输入<textarea v-model="sampleInput" rows="4" required spellcheck="false" placeholder="输入字段组成的 JSON 对象"/></label>
                <label>预期输出（选填）<textarea v-model="expected" rows="4" spellcheck="false" placeholder="输出字段组成的 JSON 对象"/></label>
              </div>
            </template>
            <label class="trust"><input type="checkbox" required v-model="trusted">我已审查并信任整个 ZIP 包。运行会以服务进程的权限执行代码，可访问服务器上的文件和网络。</label>
          </section>
        </template>
      </article>
      <footer>
        <span v-if="error" role="alert">{{ error }}</span>
        <button type="button" :disabled="busy" @click="emit('close')">取消</button>
        <button class="primary" :disabled="busy">{{ python ? (busy ? '验证中…' : updating ? '发布新版本' : provideSample ? '验证并注册' : '确认注册') : (busy ? '保存中…' : '保存') }}</button>
      </footer>
    </form>
  </dialog>
</template>
