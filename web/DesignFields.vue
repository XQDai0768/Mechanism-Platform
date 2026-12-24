<script setup lang="ts">
import {computed, ref} from 'vue'
import {Copy, X, Plus, Trash2, ListPlus, ArrowRight, CheckCircle2, AlertCircle} from 'lucide-vue-next'
import {acceptFiles, fileFormats, fileProblem, isAttachment, types, type Parameter} from './catalog'
import {ancestors, complete, fields, identifier, inputProblem, mismatch, missingInputs, resolve, selectOutput, sources,
  updateInput, type Design, type Input, type Library, type Block, type Source} from './design'

const props = defineProps<{uploads:Map<string,File>; design:Design; node:Block; lib:Library; problems:string[]}>()
const emit = defineEmits<{change:[]; remove:[]; duplicate:[]; close:[]; hint:[message:string]}>()
const d = computed(()=>props.design)
const card = computed(()=>props.lib.get(props.node.key))
const all = computed(()=>sources(d.value,props.lib))
const options = computed(()=>{
  const allowed = d.value.nodes.filter(n=>!ancestors(d.value,n.id).has(props.node.id))
  return all.value.filter(s=>allowed.some(n=>n.id===s.id))
})
const rows = computed(()=>fields(props.node,props.lib).map(f=>({field:f,...resolve(props.node,f,all.value)})))
const missing = computed(()=>missingInputs(d.value,props.lib))
const localMissing = computed(()=>missing.value.filter(row=>row.node.id===props.node.id))
const search = ref('')
const groups = computed(()=>d.value.nodes.map(n=>({
  id:n.id, label:n.id==='input'?'用户输入':n.id+' · '+props.lib.get(n.key)?.name,
  list:all.value.filter(s=>s.id===n.id && (s.field.label+' '+s.path).toLowerCase().includes(search.value.trim().toLowerCase()))
})).filter(group=>group.list.length))
const chosen = (s:Source) => d.value.outputs.find(o=>o.path===s.path)
function toggle(s:Source) {
  emit('change')
  selectOutput(d.value,s,!chosen(s))
}
function bind(f:Parameter,path:string) {
  emit('change')
  const n=props.node
  if (!path) { delete n.mapping[f.name]; return }
  const id=path.split('.')[0]
  if (!n.parents.includes(id)) n.parents.push(id)
  n.mapping[f.name]=path
}
function fill(list:ReturnType<typeof missingInputs>) {
  emit('change')
  for (const {node,field} of list) complete(d.value,node,field)
  emit('hint',props.node.id==='input'?'已补全缺少的字段，请填写测试值':'已连接到用户输入，点击绿色圆形节点填写测试值')
}

const inputEditor=ref<HTMLDialogElement>()
const draft=ref<Input>()
const editing=ref(-1)
const problem=ref('')
function edit(index=-1) {
  editing.value=index
  problem.value=''
  draft.value=index<0 ? {name:'',label:'',type:'number',unit:'',required:true,value:'',description:''} : {...d.value.inputs[index]}
  inputEditor.value?.showModal()
}
function changeType(f:Input) {
  delete f.minimum
  delete f.maximum
  delete f.format
  f.unit = f.value = ''
}
function pickFile(f:Input, event:Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  input.value=''
  const error=fileProblem(f,file)
  if (error) return emit('hint',error)
  const size = d.value.inputs.reduce((sum,input)=>sum+(input!==f ? props.uploads.get(input.value)?.size ?? 0 : 0),file.size)
  if (size>32*1024*1024) return emit('hint','文件合计不能超过 32 MiB')
  emit('change')
  f.value=crypto.getRandomValues(new Uint32Array(3)).join('-')
  props.uploads.set(f.value,file)
}
function saveInput() {
  const f=draft.value!
  if (isAttachment(f) && !f.format) { problem.value='请选择文件格式'; return }
  if (!identifier.test(f.name) || !f.label) { problem.value='请填写名称和标识，标识以字母或数字开头，可用下划线或短横线'; return }
  if (d.value.inputs.some((item,i)=>i!==editing.value && item.name===f.name)) {problem.value='输入标识已存在';return}
  emit('change')
  if (editing.value<0) d.value.inputs.push(f)
  else updateInput(d.value,editing.value,f,props.lib)
  inputEditor.value?.close()
}
function detail(f:Parameter) {
  const nested=card.value?.inputs.filter(p=>p.name.startsWith(f.name+'.')).map(p=>p.name)
  return [f.description,...(nested??[])].filter(Boolean).join(' · ')
}
</script>

<template>
  <section class="inspector">
    <button class="icon dismiss" title="收起面板" @click="emit('close')"><X :size="17"/></button>
    <template v-if="node.id==='input'">
      <div class="bar">
        <h3>用户输入 · {{ d.inputs.length }}</h3>
        <button class="link" @click="edit()"><Plus :size="15"/>添加字段</button>
        <button class="link" :disabled="!missing.length" title="补全整张画布缺少的必需输入，保留手动映射" @click="fill(missing)">
          <ListPlus :size="15"/>一键补全{{ missing.length?' ('+missing.length+')':'' }}
        </button>
        <label class="row push">来源<input v-model="d.source" aria-label="数据来源" maxlength="100" :class="{invalid:!d.source.trim()}" placeholder="填写测试数据来源" @focus="emit('change')"></label>
      </div>
      <div class="scroll">
        <p v-if="!d.inputs.length">点击“添加字段”，或在算法的必需参数旁点击 + 自动创建。</p>
        <div v-for="(f,i) in d.inputs" :key="f.name" class="input-row">
          <button class="link edit" :title="f.description" @click="edit(i)">{{ f.label }}<small>{{ f.name }}</small></button>
          <small>{{ f.format || types[f.type] }} {{ f.unit }}</small>
          <label v-if="isAttachment(f)" class="pick-file" :title="uploads.get(f.value)?.name">
            <input type="file" :accept="acceptFiles(f)" :aria-label="f.label+' 测试文件'" @change="pickFile(f,$event)">
            {{ uploads.get(f.value)?.name || '选择测试文件' }}
          </label>
          <select v-else-if="f.type==='boolean'" v-model="f.value" :aria-label="f.label+' 测试值'" @focus="emit('change')">
            <option value="">请选择</option><option>true</option><option>false</option>
          </select>
          <input v-else v-model="f.value" :aria-label="f.label+' 测试值'" placeholder="测试值" @focus="emit('change')">
          <small :class="{bad:inputProblem(f)}">{{ isAttachment(f) ? (uploads.has(f.value)?'已选择':'待选择文件') : inputProblem(f) || '已填写' }}</small>
          <button class="link" @click="edit(i)">编辑</button>
          <button class="icon" :title="'删除 '+f.label" @click="emit('change');updateInput(d,i)"><Trash2 :size="15"/></button>
        </div>
      </div>
    </template>
    <template v-else-if="node.id==='output'">
      <div class="bar">
        <h3>最终输出 · 已选 {{ d.outputs.length }} 项</h3>
        <input v-model="search" class="search-field" placeholder="搜索输出字段">
        <button class="link" :disabled="!d.outputs.length" @click="emit('change'); d.outputs=[]">清空选择</button>
        <small>勾选保留字段，可修改对外标识</small>
      </div>
      <div class="scroll">
        <p v-if="!groups.length">没有可选字段，请检查搜索词或先添加节点。</p>
        <div v-for="group in groups" :key="group.id" class="output-group">
          <h4>{{ group.label }}</h4>
          <div class="choices-grid">
            <div v-for="s in group.list" :key="s.path" class="choice">
              <label :title="s.path+' · '+s.field.description"><input type="checkbox" :checked="!!chosen(s)" @change="toggle(s)">{{ s.field.label }}<small v-if="s.field.format"> · {{ s.field.format }}</small></label>
              <input v-if="chosen(s)" v-model.trim="chosen(s)!.alias" :aria-label="s.path+' 输出标识'" @focus="emit('change')"
                :class="{invalid:!identifier.test(chosen(s)!.alias)||d.outputs.filter(o=>o.alias===chosen(s)!.alias).length>1}">
              <small v-else>{{ s.field.name }}</small>
            </div>
          </div>
        </div>
      </div>
    </template>
    <div v-else class="columns">
      <section>
        <div class="bar"><h3>输入字段</h3><small>* 必需</small>
          <button class="link push" :disabled="!localMissing.length" @click="fill(localMissing)"><ListPlus :size="16"/>补全必需参数</button>
        </div>
        <div class="scroll">
          <p v-if="!rows.length">此节点无需输入。</p>
          <div v-for="r in rows" :key="r.field.name" class="mapping">
            <div :title="detail(r.field)">
              <b v-if="r.field.required" class="bad">*</b>{{ r.field.label }}
              <small>{{ r.field.name }} · {{ r.field.format || types[r.field.type] }} {{ r.field.unit }}</small>
            </div>
            <div>
              <select :aria-label="r.field.label+' 来源'" :value="r.manual?r.path:''" :class="{invalid:r.reason}" @change="bind(r.field,($event.target as HTMLSelectElement).value)">
                <option value="">{{ !r.manual && r.path?'自动 · '+r.path:'自动匹配' }}</option>
                <option v-for="s in options" :key="s.path" :value="s.path">
                  {{ s.path }} · {{ s.field.label }} {{ mismatch(s.field,r.field) }}
                </option>
              </select>
              <small v-if="r.reason" class="bad">{{ r.reason }}</small>
            </div>
            <button v-if="!r.path || r.reason" class="add-field" :title="'添加到用户输入 · '+r.field.label" @click="fill([{node,field:r.field}])"><Plus :size="15"/></button>
            <CheckCircle2 v-else color="#059573" :size="16"/>
          </div>
        </div>
      </section>
      <section class="middle">
        <div class="bar"><h3>{{ node.id }} · {{ card?.kind }}</h3>
          <button class="link push" title="复制节点 (Ctrl+D)" :disabled="d.nodes.length>=66" @click="emit('duplicate')"><Copy :size="15"/>复制</button>
          <button class="icon" title="删除节点" @click="emit('remove')"><Trash2 :size="16"/></button>
        </div>
        <div class="scroll">
          <strong>{{ card?.name || node.key }}</strong>
          <small>{{ node.key }}</small>
          <div v-for="p in problems" :key="p" class="bad"><AlertCircle :size="13"/> {{ p }}</div>
          <p>{{ card?.scope }}</p>
        </div>
      </section>
      <section>
        <div class="bar"><h3>输出字段</h3><small>勾选保留至最终输出</small></div>
        <div class="scroll">
          <label class="out-row" v-for="s in all.filter(s=>s.id===node.id)" :key="s.path" :title="s.field.description">
            <input type="checkbox" :checked="!!chosen(s)" @change="toggle(s)">
            <div>{{ s.field.label }}<small>{{ s.field.name }} · {{ s.field.format || types[s.field.type] }} {{ s.field.unit }}</small></div>
            <ArrowRight class="push" :size="14" color="#8195b3"/>
          </label>
        </div>
      </section>
    </div>
    <dialog ref="inputEditor" aria-label="输入字段编辑">
      <form v-if="draft" @submit.prevent="saveInput">
        <div class="dialog-title"><h2>{{ editing<0?'添加输入字段':'编辑输入字段' }}</h2>
          <button type="button" class="icon" @click="inputEditor?.close()"><X :size="18"/></button>
        </div>
        <article>
          <div class="form-grid">
            <label>字段名称<input v-model.trim="draft.label" required maxlength="100" placeholder="如 转子质量"></label>
            <label>字段标识<input v-model.trim="draft.name" required maxlength="80" placeholder="如 mass_kg"></label>
            <label>数据类型<select v-model="draft.type" @change="changeType(draft)">
              <option v-for="(label,t) in types" :key="t" :value="t">{{ label }}</option>
            </select></label>
            <label v-if="isAttachment(draft)">文件格式<select v-model="draft.format" required @change="draft.value=''">
              <option :value="undefined" disabled>选择格式</option>
              <option v-for="(_,fmt) in fileFormats(draft)" :key="fmt" :value="fmt">{{ fmt }}</option>
            </select></label>
            <label v-else>单位<input v-model.trim="draft.unit" maxlength="32" placeholder="选填"></label>
            <p v-if="isAttachment(draft)" class="wide">保存字段后，在用户输入面板选择测试文件。单个文件最大 16 MiB，合计最大 32 MiB。</p>
            <label v-else class="wide">测试值<textarea v-model="draft.value" rows="6" placeholder="对象和数组请填写 JSON，布尔值填 true 或 false"/></label>
            <p class="wide">{{ draft.description }}</p>
          </div>
          <div v-if="problem" class="error">{{ problem }}</div>
        </article>
        <footer><button type="button" @click="inputEditor?.close()">取消</button><button class="primary">确定</button></footer>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.pick-file { overflow:hidden; position:relative; text-overflow:ellipsis; white-space:nowrap; padding:8px 10px; color:var(--blue); border:1px dashed #9ebbee; border-radius:6px; background:#f5f9ff }
.pick-file input { position:absolute; inset:0; opacity:0; cursor:pointer }
.pick-file:focus-within { outline:2px solid #83aefc }

.inspector { flex:none; height:36%; max-height:346px; position:relative; background:white; border-top:1px solid #d5dfed; box-shadow:0 -5px 18px #33466707; font-size:13px; min-width:0; overflow:auto }
.dismiss { position:absolute; top:9px; right:14px; z-index:1 }
.bar,.mapping,.out-row,.choice,.input-row,.choice label { display:flex; gap:10px; align-items:center }
.bar { height:47px; padding:0 18px; border-bottom:1px solid var(--line) }
.bar h3 { font-size:14px; white-space:nowrap }
.columns { display:grid; grid-template-columns:1.5fr 1fr 1fr; height:100%; min-width:810px }
.columns section { min-width:0 }
.middle { border-inline:1px solid var(--line); background:#fafbfe; line-height:1.8 }
.columns section:last-child .bar,.inspector>.bar { padding-right:45px }
.scroll { height:calc(100% - 47px); overflow:auto; padding:4px 16px 12px; overflow-wrap:anywhere }
.middle .bar { gap:4px; padding-inline:10px }
.middle .bar h3 { overflow:hidden; text-overflow:ellipsis }
.middle .scroll,p { padding-top:10px }
.mapping,.input-row,.out-row { min-height:51px; padding:7px 0; border-bottom:1px solid #edf1f6 }
.mapping,.input-row { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.2fr) 25px }
.input-row { grid-template-columns:1fr .6fr 2fr .75fr 48px 36px; min-width:650px }
.edit { display:block; text-align:left; white-space:normal; overflow-wrap:anywhere }
small { display:block; overflow-wrap:anywhere }
.bad { color:#cb394f; margin-right:3px }
.invalid { border-color:#de757c; background:#fff9f9 }
.add-field { padding:0; min-height:25px; color:var(--blue); background:#f2f6ff; border-color:#d6e3ff }
.scroll :is(input,select),.bar input { min-height:32px; padding:5px 7px; font-size:12px }
.bar input { width:255px }
.bar label { flex-wrap:nowrap; white-space:nowrap }
label { cursor:pointer }
.scroll input[type=checkbox] { width:15px; min-height:15px; flex-shrink:0; accent-color:var(--blue) }
.output-group h4 { margin:12px 0 7px; color:#577194 }
.choices-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); gap:8px 15px }
.choice { justify-content:space-between; border:1px solid var(--line); padding:6px 10px; border-radius:7px }
.choice>input { width:46% }
@media(max-width:1090px) {
  .columns { display:flex; flex-direction:column; min-width:0; height:auto }
  .middle { order:-1 }
  .middle .bar { padding-right:46px }
  .inspector .scroll { height:auto }
  .inspector>.bar { flex-wrap:wrap; height:auto; padding-block:6px; gap:4px }
  .bar input { width:160px }
  .inspector>.bar small { display:none }
  .input-row { min-width:0; grid-template-columns:1fr auto 42px 32px }
  .input-row :is(input,select,.pick-file) { grid-area:2/1/3/3 }
  .input-row small:nth-child(4) { grid-area:2/3/3/5 }
}
@media(max-width:540px) {
  .bar { padding-inline:10px }
  .bar .link { padding:0 3px; gap:3px }
  .bar .push { margin-left:0 }
  .mapping { gap:5px }
  .choices-grid { grid-template-columns:1fr }
}
</style>
