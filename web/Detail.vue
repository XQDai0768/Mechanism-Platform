<script setup lang="ts">
import { ref, watch } from 'vue'
import { ArrowDownToLine, ArrowUpFromLine, CheckCircle2, Download, FileArchive, FileJson, PackageOpen, PencilLine, Play, Plus, Trash2, Upload, Undo2, X } from 'lucide-vue-next'
import Stack from './Stack.vue'
import RunForm from './RunForm.vue'
import RunHistory from './RunHistory.vue'
import RunFiles from './RunFiles.vue'
import CallDocs from './CallDocs.vue'
import DependencyCheck from './DependencyCheck.vue'
import BatchTest from './BatchTest.vue'
import { keyOf, message, request, versionLabel, statusOf, types, type Action, type Entry, type Mode, type Parameter, type Run, type Transfer } from './catalog'
import ReuseDialog from './ReuseDialog.vue'

const props = defineProps<{ canUpload: boolean, entry: Entry, versions: Entry[], entries: Entry[] }>()
const emit = defineEmits<{ design:[key:string], open: [mode: Mode], select: [key: string], changed: [key: string, action: Action], transfer: [item: Transfer] }>()
const transfer = ref<{ run?: Run }>()
const {card, bound, executable, deleted, disabled, can_manage} = props.entry
const runTab = card.kind + '运行'
const tabs = ['参数定义', '样例数据']
if (!deleted && bound) tabs.push('调用文档')
if (!deleted) tabs.push(can_manage ? '版本管理' : '版本列表')
tabs.push('元数据')
if (bound) tabs.unshift('批量测试', '运行记录')
if (executable) tabs.unshift(runTab)
const tab = ref(tabs[0])
const content = ref<HTMLElement>()
watch(tab, () => content.value?.scrollTo(0, 0), {flush:'post'})
const form = ref<InstanceType<typeof RunForm>>()
const confirm = ref<HTMLDialogElement>()
const downloads = ref<HTMLDialogElement>()
const downloadError = ref('')
const formats = [
  {kind: 'export', label: '导出完整版本', icon: PackageOpen, hint: 'ZIP · 代码包、当前说明、参数和样例，可重新入库'},
  {kind: 'package', label: '下载' + card.kind + '包', icon: FileArchive, hint: card.package ? 'ZIP · 原始上传文件，保留源码、配置和权重' : 'ZIP · Python 入口、源码及配套文件'},
  {kind: 'description', label: '导出' + card.kind + '说明', icon: FileJson, hint: 'JSON · 基本信息及输入输出定义' + (bound ? '、样例和预期结果' : '')},
].filter(item => bound || item.kind === 'description')
const busy = ref(false)
const error = ref('')
const report = ref<Pick<Run, 'id' | 'files' | 'matches_expected' | 'output'> & {steps: {error?: string}[]}>()
const url = '/' + keyOf(card)
const groups = [
  {title: '输入参数', fields: card.inputs, icon: ArrowDownToLine},
  {title: '输出参数', fields: card.outputs, icon: ArrowUpFromLine},
]

function constraint(f: Parameter) {
  const bounds = []
  if (f.minimum != null) bounds.push('≥ ' + f.minimum)
  if (f.maximum != null) bounds.push('≤ ' + f.maximum)
  return [...bounds, f.description].filter(Boolean).join('，') || '—'
}

function reuse(run: Run) {
  form.value?.load(run)
  tab.value = runTab
}

function attach(item: Transfer) {
  tab.value = runTab
  form.value?.attach(item)
}
defineExpose({ attach })

async function checkSample() {
  tab.value = '样例数据'
  error.value = ''
  report.value = undefined
  busy.value = true
  try {
    report.value = await request(url + '/sample', 'POST')
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

async function download(kind: string) {
  busy.value = true
  downloadError.value = ''
  try {
    const response = await fetch('/api/models' + url + '/download?kind=' + kind + '&revision=' + props.entry.revision)
    if (response.status === 401) window.dispatchEvent(new Event('session-expired'))
    if (!response.ok) throw new Error((await response.json()).detail || '下载失败')
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await response.blob())
    link.download = keyOf(card) + '-' + kind + (kind === 'description' ? '.json' : '.zip')
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 30000)
    downloads.value?.close()
  } catch (e) { downloadError.value = message(e) }
  finally { busy.value = false }
}

async function changeState(action: Action) {
  busy.value = true
  error.value = ''
  try {
    const revision = '?revision=' + props.entry.revision
    if (action === 'delete') await request(url + revision, 'DELETE')
    else await request(url + '/state' + revision + '&action=' + action, 'PUT')
    emit('changed', keyOf(card), action)
  } catch (e) { error.value = message(e) }
  finally {
    busy.value = false
    confirm.value?.close()
  }
}
</script>

<template>
  <section class="panel overview" aria-label="基础信息与操作">
    <div class="intro">
      <Stack/>
      <div class="row">
        <span class="version">{{ card.composite ? '组合算法' : card.kind }} · {{ versionLabel(card.version) }}</span>
        <span class="status" :class="{ muted: !executable }"><i></i>{{ statusOf(entry) }}</span>
      </div>
      <h2 :title="card.name">{{ card.name }}</h2>
      <div class="identity">
        <span :title="entry.owner.username || undefined">{{ entry.owner.nickname }}</span>
        <span v-if="card.type">{{ card.type }}</span>
        <button class="link" title="查看完整说明和元数据" @click="tab = '元数据'">详情</button>
      </div>
      <p :title="card.scope">{{ card.scope }}</p>
    </div>
    <div v-if="deleted" class="actions restore">
      <button class="primary" :disabled="busy" @click="changeState('restore')"><Undo2 :size="16"/>恢复版本</button>
      <small>恢复后{{ disabled ? '仍为停用状态' : bound ? '可以运行' : '仅登记信息' }}</small>
    </div>
    <div v-else class="actions">
      <button v-if="executable" :disabled="busy" @click="checkSample"><Play :size="15"/>{{ busy ? '运行中…' : '样例自检' }}</button>
      <button v-if="disabled && can_manage" class="primary" :disabled="busy" @click="changeState('enable')">启用版本</button>
      <button v-if="card.composite && can_manage" @click="emit('design',keyOf(card))"><PencilLine :size="15"/>编辑设计</button>
      <button v-else-if="bound && can_manage && canUpload" @click="emit('open', 'update')"><Upload :size="15"/>更新{{ card.kind }}</button>
      <button v-if="can_manage" @click="emit('open', 'edit')"><PencilLine :size="15"/>编辑信息</button>
      <button :disabled="busy" @click="downloadError = ''; downloads?.showModal()"><Download :size="15"/>下载与导出</button>
      <button v-if="!bound && can_manage" class="danger" @click="confirm?.showModal()"><Trash2 :size="15"/>删除版本</button>
    </div>
  </section>
  <section class="panel detail" :aria-label="card.name">
    <nav aria-label="条目功能">
      <button v-for="name in tabs" :key="name" :class="{chosen: name===tab}" :aria-pressed="name===tab" @click="tab = name">{{ name }}</button>
    </nav>
    <div ref="content" class="content" :aria-label="tab" role="region" tabindex="0">
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <RunForm v-if="executable" v-show="tab === runTab" ref="form" :card="card"
        @history="tab = '运行记录'" @transfer="transfer = { run: $event }"/>
      <ReuseDialog v-if="transfer && form" :current="card" :entries="entries" :run="transfer.run" :values="form.values"
        @close="transfer = undefined" @apply="transfer = undefined; emit('transfer', $event)"/>
      <BatchTest v-if="bound" v-show="tab === '批量测试'" :entry="entry" :versions="versions"/>
      <RunHistory v-if="tab === '运行记录'" :card="card" :can-reuse="executable" @reuse="reuse" @forward="transfer = { run: $event }"/>
      <CallDocs v-else-if="tab === '调用文档'" :entry="entry" @parameters="tab = '参数定义'"/>
      <template v-else-if="tab === '参数定义'">
        <section v-for="{title,fields,icon} in groups" :key="title" class="group">
          <div class="row"><component :is="icon" :size="18"/><h3>{{ title }}</h3><span class="counter">{{ fields.length }}</span></div>
          <div v-if="fields.length" class="table-wrap">
            <table>
              <thead><tr><th>参数名称</th><th>数据类型</th><th>单位</th><th>{{ title==='输入参数' ? '必填' : '必返' }}</th><th>说明与约束</th></tr></thead>
              <tbody>
                <tr v-for="f in fields" :key="f.name">
                  <td><strong>{{ f.label }}</strong><code>{{ f.name }}</code></td>
                  <td><span class="datatype" :title="types[f.type]">{{ f.format || f.type }}</span></td>
                  <td>{{ f.unit || '—' }}</td>
                  <td><span :class="f.required ? 'yes' : 'no'">{{ f.required ? '是' : '否' }}</span></td>
                  <td>{{ constraint(f) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else>此版本无需输入参数。</p>
        </section>
      </template>
      <template v-else-if="tab === '样例数据'">
        <template v-if="card.sample">
          <div v-if="report?.matches_expected" class="passed" role="status"><CheckCircle2 :size="18"/>自检通过，计算结果与预期一致</div>
          <div v-else-if="report" class="error" role="alert">自检未通过 {{ report.steps[report.steps.length-1]?.error || '输出与预期不符' }}</div>
          <small>{{ card.composite?'发布样例':'合成样例' }}　{{ card.sample.source }}</small>
          <div class="examples">
            <section>
              <h3>输入数据</h3>
              <pre>{{ JSON.stringify(card.sample.data, null, 2) }}</pre>
              <RunFiles v-if="report" :card="card" :run="report" side="input"/>
            </section>
            <section><h3>预期输出</h3><pre>{{ JSON.stringify(card.sample.expected, null, 2) }}</pre></section>
          </div>
          <template v-if="report">
            <h3>实际输出</h3>
            <RunFiles :card="card" :run="report" side="output"/>
            <pre>{{ JSON.stringify(report.output, null, 2) }}</pre>
          </template>
        </template>
        <p v-else>{{ deleted || !can_manage || !canUpload ? '此版本未绑定样例。' : '在“编辑信息”中选择“上传 ZIP 包”，通过样例验证后即可运行。' }}</p>
      </template>
      <template v-else-if="tab === '版本管理' || tab === '版本列表'">
        <div v-if="bound && can_manage" class="manage-version">
          <div>
            <h3>当前版本 · {{ versionLabel(card.version) }}</h3>
            <small>{{ card.python_file || card.kind }} · {{ disabled ? '已停用，仍可查看历史记录' : '停用后将暂停计算和自检' }}</small>
          </div>
          <button class="push" :disabled="busy" @click="changeState(disabled ? 'enable' : 'disable')">
            {{ disabled ? '重新启用' : '停用版本' }}
          </button>
          <button class="danger" :disabled="busy" @click="confirm?.showModal()"><Trash2 :size="15"/>删除版本</button>
        </div>
        <div class="row"><h3>全部版本</h3><button v-if="can_manage && canUpload" class="push" @click="card.composite?emit('design',keyOf(card)):emit('open','version')"><Plus :size="16"/>新建版本</button></div>
        <button v-for="item in versions" :key="item.revision" class="version-row"
          :disabled="item.revision === entry.revision" @click="emit('select',keyOf(item.card))">
          <strong>{{ versionLabel(item.card.version) }}</strong>{{ item.card.name }}
          <span class="push">{{ statusOf(item) }}</span>
          <span>{{ item.revision === entry.revision ? '当前' : '查看' }}</span>
        </button>
      </template>
      <dl v-else-if="tab === '元数据'">
        <dt>名称与标识</dt><dd>{{ card.name }} · <code>{{ keyOf(card) }}</code></dd>
        <dt>用途与适用范围</dt><dd>{{ card.scope }}</dd>
        <dt>入库类型</dt><dd>{{ card.kind }}</dd>
        <template v-if="card.type"><dt>用途分类</dt><dd>{{ card.type }}</dd></template>
        <dt>所属应用</dt><dd>{{ entry.owner.nickname }}<template v-if="entry.owner.username">（{{ entry.owner.username }}）</template></dd>
        <dt>标签</dt><dd>{{ card.tags?.join('、') || '未填写' }}</dd>
        <dt>接口文档</dt>
        <dd>
          <button v-if="bound && !deleted" class="link" @click="tab = '调用文档'">查看本版本调用示例</button>
          <a v-if="card.documentation_url" :href="card.documentation_url" rel="noopener noreferrer" target="_blank">{{ card.documentation_url }}</a>
          <span v-else-if="!bound">绑定实现后自动生成</span>
          <span v-else-if="deleted">恢复版本后查看</span>
        </dd>
        <dt>{{ card.kind }}来源</dt><dd>{{ card.reference || '未填写' }}</dd>
        <template v-if="card.python_file"><dt>{{ card.package ? 'Python ZIP 包' : 'Python 算法文件' }}</dt><dd>{{ card.python_file }} · evaluate(data, parameters)</dd></template>
        <dt>目录更新时间</dt><dd>{{ new Date(entry.updated.replace(' ', 'T') + 'Z').toLocaleString() }}</dd>
        <dt>运行依赖</dt>
        <dd>
          <div class="dependencies">{{ card.dependencies || '未填写' }}</div>
          <DependencyCheck v-if="!deleted" :text="card.dependencies"/>
        </dd>
        <template v-if="card.upstream_version"><dt>上游版本</dt><dd>{{ card.upstream_version }}</dd></template>
        <template v-if="card.source_sha256"><dt>{{ card.package ? '代码包' : '源码' }} SHA-256</dt><dd><code>{{ card.source_sha256 }}</code></dd></template>
      </dl>
    </div>
    <dialog ref="downloads" class="guide-box" @cancel.prevent="!busy && downloads?.close()">
      <div class="dialog-title">
        <h2>下载与导出</h2>
        <button class="icon" aria-label="关闭" :disabled="busy" @click="downloads?.close()"><X/></button>
      </div>
      <article>
        <h3>{{ card.name }} <span class="version">{{ versionLabel(card.version) }}</span></h3>
        <button v-for="item in formats" :key="item.kind" class="download-choice" :disabled="busy" @click="download(item.kind)">
          <component :is="item.icon" :size="21"/>
          <span>{{ item.label }}<small>{{ item.hint }}</small></span>
          <Download class="push" :size="15"/>
        </button>
        <p v-if="downloadError" class="error" role="alert">{{ downloadError }}</p>
        <small v-if="busy" role="status">正在准备下载文件…</small>
        <small v-else>{{ bound ? '不附加运行记录。分享前请检查包内文件和样例。' : '该版本仅登记了说明，暂无代码文件。' }}</small>
      </article>
    </dialog>
    <dialog ref="confirm" class="guide-box">
      <div class="dialog-title"><h2>删除版本</h2><button class="icon" aria-label="关闭" @click="confirm?.close()"><X/></button></div>
      <article>将“{{ card.name }}”的 {{ versionLabel(card.version) }} 移入回收站？此版本会从目录移除，无法运行。版本信息、文件和历史记录会保留，可随时恢复。其他版本不受影响。</article>
      <footer><button @click="confirm?.close()">取消</button><button class="red" :disabled="busy" @click="changeState('delete')">移入回收站</button></footer>
    </dialog>
  </section>
</template>
