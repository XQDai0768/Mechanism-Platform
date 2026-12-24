<script setup lang="ts">
import {computed, nextTick, onUnmounted, ref} from 'vue'
import {Binary, Box, CheckCircle2, FilePlus2, GripVertical, LayoutDashboard, LibraryBig,
  PanelLeft, Pencil, Play, Redo2, RefreshCw, Search, Undo2, Workflow as FlowIcon, X} from 'lucide-vue-next'
import {api, isAttachment, keyOf, message, versionLabel, type Entry, type User} from './catalog'
import {addBlock, arrange, duplicateBlock, connect, disconnect, emptyDesign, inspect, removeBlock, reopen, toTrial, workflowRequest,
  type Point, type Trial, type Draft, type Design, type Published} from './design'
import DesignCanvas from './DesignCanvas.vue'
import DesignFields from './DesignFields.vue'
import DesignStorage from './DesignStorage.vue'
import Workflow from './Workflow.vue'

const props = defineProps<{entries:Entry[]; user:User; loading:boolean; failure:string}>()
const emit=defineEmits<{refresh:[]; published:[key:string]}>()
const storage=ref<InstanceType<typeof DesignStorage>>()
const draft=ref<Draft>()
const original=ref<Published>()
const available = computed(()=>props.entries.filter(e=>e.executable))
const lib = computed(()=>{
  const result=new Map(available.value.map(e=>[keyOf(e.card),e.card]))
  for (const [key,card] of Object.entries(original.value?.cards??{})) result.set(key,card)
  return result
})
const compact = window.matchMedia('(max-width:900px)')
const hidden = ref(compact.matches)
function resizeLibrary() { hidden.value=compact.matches }
compact.addEventListener('change',resizeLibrary)
onUnmounted(()=>compact.removeEventListener('change',resizeLibrary))
const search = ref('')
const kind = ref('全部')
const matches = computed(()=>available.value.filter(({card,owner})=>
  [card.name,card.id,card.type,owner.nickname,...card.tags??[]].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))
const list = (k:string)=>matches.value.filter(e=>k==='全部'||e.card.kind===k)
const canvas = ref<InstanceType<typeof DesignCanvas>>()
const design = ref(emptyDesign())
const uploads = new Map<string,File>()
const saved=ref(JSON.stringify(design.value))
const snapshot=computed(()=>JSON.stringify(design.value))
const dirty=computed(()=>saved.value!==snapshot.value)
const selected = ref('')
const current = computed(()=>design.value.nodes.find(n=>n.id===selected.value))
const issues = computed(()=>inspect(design.value,lib.value))
const trial = ref<Trial>()
const checking = ref(false)
const hint = ref('')
let timer:number
function notify(text:string) {
  clearTimeout(timer)
  hint.value = text
  timer = window.setTimeout(()=>hint.value='',5000)
}
onUnmounted(()=>clearTimeout(timer))

const past = ref<string[]>([])
const future = ref<string[]>([])
function checkpoint() {
  record(JSON.stringify(design.value))
}
function record(snapshot:string) {
  if (snapshot !== past.value[past.value.length-1]) past.value.push(snapshot)
  if (past.value.length>30) past.value.shift()
  future.value = []
  for (const token of uploads.keys()) {
    if (!past.value.some(snapshot=>snapshot.includes(token))) uploads.delete(token)
  }
  hint.value = ''
}
function restore(from:string[],to:string[]) {
  const now = JSON.stringify(design.value)
  while (from.length && from[from.length-1]===now) from.pop()
  if (!from.length) return
  to.push(now)
  Object.assign(design.value,JSON.parse(from.pop()!))
  if (!current.value) selected.value=''
  canvas.value?.resetSelection()
  hint.value=''
}
function replace(next:Design,base?:Published,file?:Draft) {
  if (dirty.value && !confirm('当前画布有未保存的修改，仍要切换设计吗？')) return false
  search.value=selected.value=hint.value=''
  kind.value='全部'
  past.value=[]
  future.value=[]
  original.value=base
  draft.value=file
  uploads.clear()
  for (const f of next.inputs) if (isAttachment(f)) f.value=''
  design.value=next
  saved.value=JSON.stringify(next)
  nextTick(()=>canvas.value?.fit())
  return true
}
function start() {
  replace(emptyDesign())
}
const fetchVersion=(key:string):Promise<Published>=>api('/api/models/'+encodeURIComponent(key)+'/design')
async function openVersion(key:string) {
  const base=await fetchVersion(key)
  return replace(reopen(base),base)
}
async function openDraft(d:Design,file:Draft) {
  d.scope??=''
  return replace(d,d.base?await fetchVersion(d.base):undefined,file)
}
async function published(key:string) {
  // A publication is a new document. Keep its source draft untouched.
  draft.value=undefined
  saved.value=JSON.stringify(design.value)
  emit('published',key)
  try { await openVersion(key) } catch (e) { notify(message(e)) }
}
defineExpose({openVersion})
function beforeUnload(e:BeforeUnloadEvent) {
  if (dirty.value) { e.preventDefault(); e.returnValue=true }
}
window.addEventListener('beforeunload',beforeUnload)
onUnmounted(()=>window.removeEventListener('beforeunload',beforeUnload))
// Keep the tools and dialogs inside the fullscreen element. Some intranet browsers
// disable the Fullscreen API, so the same layout can fill just the page.
const workspace=ref<HTMLElement>()
const expanded=ref(false)
let wasHidden=false
function leaveFullscreen() {
  if (!expanded.value) return
  expanded.value=false
  hidden.value=wasHidden
  if (document.fullscreenElement===workspace.value) void document.exitFullscreen()
}
async function toggleFullscreen() {
  if (expanded.value) return leaveFullscreen()
  wasHidden=hidden.value
  expanded.value=hidden.value=true
  if (!document.fullscreenEnabled) return
  try { await workspace.value?.requestFullscreen() }
  catch { notify('浏览器限制了全屏，已切换到网页全屏') }
}
function onFullscreenChange() {
  if (!document.fullscreenElement) leaveFullscreen()
}
function exitOnEscape(e:KeyboardEvent) {
  if (e.key==='Escape' && !document.querySelector('dialog[open]')) leaveFullscreen()
}
document.addEventListener('fullscreenchange',onFullscreenChange)
window.addEventListener('keydown',exitOnEscape)
window.addEventListener('hashchange',leaveFullscreen)
onUnmounted(()=>{
  document.removeEventListener('fullscreenchange',onFullscreenChange)
  window.removeEventListener('keydown',exitOnEscape)
  window.removeEventListener('hashchange',leaveFullscreen)
})

function drag(e:DragEvent,key:string) {
  e.dataTransfer!.effectAllowed='copy'
  e.dataTransfer!.setData('application/x-mechanism',key)
}
function add(key:string,at=canvas.value!.center()) {
  const d=design.value
  if (d.nodes.length>=66) return notify('最多添加 64 个计算节点')
  checkpoint()
  while (d.nodes.some(n=>Math.abs(n.x-at.x)<145 && Math.abs(n.y-at.y)<165)) at.y+=185
  canvas.value?.keepView()
  selected.value=addBlock(d,lib.value.get(key)!,at).id
  if (compact.matches) hidden.value=true
}
function wire(from:string,to:string) {
  const previous = JSON.stringify(design.value)
  const error=connect(design.value,lib.value,from,to)
  if (error) return notify(error)
  if (previous !== JSON.stringify(design.value)) record(previous)
  hint.value=''
  selected.value=to
}
function duplicate() {
  if (!current.value?.key) return
  const previous=snapshot.value
  const copy=duplicateBlock(design.value,current.value)
  if (!copy) return notify('最多添加 64 个计算节点')
  record(previous)
  selected.value=copy.id
  canvas.value?.afterCopy()
}
function remove() {
  if (!current.value?.key) return
  checkpoint()
  removeBlock(design.value,selected.value)
  selected.value=''
}
function shortcuts(e:KeyboardEvent) {
  if ((e.target as HTMLElement).closest('dialog')) return
  if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='s') {
    e.preventDefault()
    storage.value?.save()
    return
  }
  if ((e.target as HTMLElement).closest('input,textarea,select')) return
  if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='d' && current.value?.key) {
    e.preventDefault()
    if (!e.repeat) duplicate()
    return
  }
  if (e.key==='Escape') selected.value=hint.value=''
  if (e.key==='Delete' && (e.target as HTMLElement).closest('.board,.inspector')) remove()
  if ((e.ctrlKey||e.metaKey) && ['z','y'].includes(e.key.toLowerCase())) {
    e.preventDefault()
    if (e.shiftKey||e.key==='y') restore(future.value,past.value)
    else restore(past.value,future.value)
  }
}
async function check(action:'check'|'run'|'publish') {
  const d=design.value
  if (!d.name.trim()) return notify('请在左上方填写算法名称')
  const problem = [...d.nodes.filter(n=>n.key),...d.nodes.filter(n=>!n.key)].find(n=>issues.value.has(n.id))
  if (problem) {
    selected.value=problem.id
    canvas.value?.fit()
    return notify(issues.value.get(problem.id)![0])
  }
  const missing = d.inputs.find(f=>isAttachment(f) && !uploads.has(f.value))
  if (missing) {
    selected.value='input'
    return notify('请重新选择文件 · '+missing.label)
  }
  const body=toTrial(d,lib.value)
  if (action==='publish') return storage.value?.publish(body)
  if (action==='run') {
    hint.value=''
    trial.value=body
    return
  }
  checking.value=true
  try {
    await workflowRequest('validate', d.base?'?base='+encodeURIComponent(d.base):'', body, d, uploads)
    notify('校验通过，可以试运行')
  } catch (e) { notify(message(e)) }
  finally { checking.value=false }
}
</script>

<template>
  <div class="designer" ref="workspace" :class="{expanded}" @keydown="shortcuts">
    <div class="toolbar row">
      <button class="icon" :title="hidden?'展开资源库':'收起资源库'" @click="hidden=!hidden"><PanelLeft :size="18"/></button>
      <FlowIcon :size="20" color="#245eea"/>
      <label class="name row">
        <input v-model="design.name" maxlength="100" aria-label="算法名称" placeholder="填写算法名称" @focus="checkpoint">
        <Pencil :size="13"/>
      </label>
      <small v-if="original" class="sample">副本 {{ versionLabel(original.card.version) }}</small>
      <button class="plain push" title="新建空白设计" @click="start()"><FilePlus2 :size="16"/>新建</button>
      <i/>
      <button class="icon" title="撤销 (Ctrl+Z)" :disabled="!past.length" @click="restore(past,future)"><Undo2 :size="17"/></button>
      <button class="icon" title="重做 (Ctrl+Y)" :disabled="!future.length" @click="restore(future,past)"><Redo2 :size="17"/></button>
      <button class="plain" title="自动布局" @click="checkpoint();arrange(design);canvas?.fit()"><LayoutDashboard :size="16"/><span>自动布局</span></button>
      <i/>
      <button :disabled="checking" title="校验流程，数字表示待处理节点数" @click="check('check')"><CheckCircle2 :size="16"/>校验<span v-if="issues.size" class="count">{{ issues.size }}</span></button>
      <button :disabled="checking" @click="check('run')"><Play :size="15"/>试运行</button>
      <DesignStorage :uploads="uploads" ref="storage" :user="user" :design="design" :dirty="dirty" :snapshot="snapshot" :draft="draft" :original="original?.card"
        :load="openDraft" @hint="notify" @saved="(d,s)=>{draft=d;saved=s}" @deleted="id=>{if(draft?.id===id){draft=undefined;saved=''}}"
        @publish="check('publish')" @published="published"/>
    </div>
    <div class="workbench">
      <div v-show="!hidden" class="library">
        <div class="row"><LibraryBig :size="18" color="#245eea"/><h3>算法与模型库</h3>
          <button class="icon push" title="刷新资源库" :disabled="loading" @click="$emit('refresh')"><RefreshCw :size="15"/></button>
        </div>
        <label class="filter"><Search :size="16"/><input v-model="search" type="search" placeholder="搜索名称、标识或应用"></label>
        <div class="tabs">
          <button v-for="k in ['全部','算法','模型']" :key="k" :aria-pressed="kind===k" @click="kind=k">{{ k }} {{ list(k).length }}</button>
        </div>
        <small>拖入画布或点击添加节点</small>
        <div class="assets">
          <p v-if="failure">{{ failure }}</p>
          <p v-else-if="!list(kind).length">{{ loading?'正在加载…':'没有匹配的可运行资源' }}</p>
          <button v-for="{card,owner} in list(kind)" :key="keyOf(card)" class="asset" draggable="true"
            :title="card.name+' · '+keyOf(card)+'\n'+card.scope" @dragstart="drag($event,keyOf(card))" @click="add(keyOf(card))">
            <span :class="card.kind==='模型'?'cube':'diamond'"><component :is="card.kind==='模型'?Box:Binary" :size="17"/></span>
            <span class="meta"><strong>{{ card.name }}</strong><small>{{ versionLabel(card.version) }} · {{ owner.nickname }}</small></span>
            <GripVertical :size="15" color="#9caec3"/>
          </button>
        </div>
      </div>
      <div class="stage">
        <DesignCanvas ref="canvas" :design="design" :lib="lib" :issues="issues" :selected="selected" :expanded="expanded" @fullscreen="toggleFullscreen"
          @change="checkpoint" @select="selected=$event" @add="add" @hint="notify" @connect="wire"
          @disconnect="(from,to)=>{checkpoint();disconnect(design,from,to)}"/>
        <div v-if="hint" class="hint row" role="status">{{ hint }}<button class="icon" title="关闭提示" @click="hint=''"><X :size="14"/></button></div>
        <DesignFields :uploads="uploads" v-if="current" :key="current.id" :design="design" :node="current" :lib="lib"
          :problems="issues.get(current.id)??[]" @change="checkpoint" @hint="notify" @close="selected=''" @remove="remove" @duplicate="duplicate"/>
      </div>
    </div>
    <Workflow :design="design" :uploads="uploads" v-if="trial" :initial="trial" :base="design.base" :pinned="original?.cards" :entries="entries" @close="trial=undefined"/>
  </div>
</template>

<style scoped>
.designer,.stage,.library { display:flex; flex-direction:column; min-width:0 }
.designer { flex:1; min-height:0; overflow:hidden; background:white }
.designer.expanded { position:fixed; inset:0; z-index:20 }
.toolbar { padding:11px 18px; border-bottom:1px solid #d8e1ef; gap:6px; flex-wrap:wrap }
.toolbar :deep(>button:not(.icon)) { padding:0 10px; gap:6px }
.toolbar .name { flex:1; max-width:320px }
.toolbar .name input { min-width:0 }
.toolbar i { width:0; background:none; border-radius:0; height:20px; border-left:1px solid var(--line); margin:0 5px }
.toolbar .plain { border:0; padding:0 7px }
.toolbar button:disabled { opacity:.38 }
.name { min-width:105px; color:var(--muted); gap:4px }
.name input { width:auto; max-width:min(24em,100%); field-sizing:content; border:1px solid transparent; padding:5px; font-size:16px; font-weight:600; color:#162c4c; text-overflow:ellipsis }
.name:hover input,.name input:focus { border-color:#c6d8f8 }
.sample,.count { background:#eff4ff; color:#365fc8; padding:3px 8px; border-radius:5px; white-space:nowrap }
.count { background:#ffecee; color:#c73545; font-size:12px; border-radius:20px }
.workbench { display:flex; flex:1; min-height:0; position:relative }
.stage { flex:1; min-height:0; position:relative }
.library { min-height:0; width:282px; border-right:1px solid #dce4ef; padding:17px 16px 0; gap:13px; background:white }
.filter { position:relative }
.filter svg { position:absolute; top:11px; left:11px; color:#798ca6 }
.filter input { padding-left:34px; font-size:13px; height:38px }
.tabs { display:flex; border-radius:8px; padding:3px; background:#f1f4fa }
.tabs button { flex:1; color:#62728c; border:0; min-height:30px; padding:0; background:transparent }
.tabs [aria-pressed=true] { color:var(--blue); background:white; font-weight:600; box-shadow:0 1px 4px #1837681a }
.assets { min-height:0; overflow:auto; margin:0 -15px; padding:0 13px 12px; scrollbar-width:thin }
.asset { text-align:left; width:100%; margin-bottom:9px; padding:12px 8px 12px 14px; gap:12px; border:1px solid var(--line); cursor:grab; border-radius:10px }
.asset:active { cursor:grabbing }
.meta { flex:1; min-width:0 }
.meta strong { text-wrap:pretty }
.meta strong,.meta small { display:block; white-space:normal; overflow-wrap:anywhere; line-height:1.55 }
.meta small { margin-top:4px; font-size:11px }
.diamond,.cube { display:grid; place-items:center; width:28px; height:28px; background:#edf4ff; color:#2862e0; border-radius:7px; transform:rotate(45deg) }
.diamond svg { transform:rotate(-45deg) }
.cube { color:#8651cb; background:#f3edff; transform:none }
.hint { position:absolute; z-index:3; top:14px; left:50%; transform:translateX(-50%); max-width:95%; width:max-content; background:#203455; color:white; box-shadow:0 5px 13px #17285418; padding:6px 8px 6px 15px; border-radius:9px; font-size:13px; overflow-wrap:anywhere }
.hint button { color:#cbdcfb }
@media(max-width:1380px) {
  .toolbar .sample { display:none }
}
@media(max-width:1250px) {
  .library { width:245px }
  .toolbar { padding:10px 12px; gap:5px }
  .toolbar .sample,.plain span { display:none }
}
@media(max-width:1060px) {
  .toolbar .name { min-width:calc(100% - 90px); max-width:none }
  .toolbar .push { margin-left:0 }
}
@media(max-width:900px) {
  .library { position:absolute; inset:0 auto 0 0; z-index:4; box-shadow:5px 0 16px #11224513 }
  .toolbar { flex-wrap:wrap }
}
@media(max-width:680px) {
  .name { flex:1; min-width:70% }
  .toolbar i { display:none }
  .toolbar { gap:2px }
  .toolbar button { padding:0 6px; gap:3px }
}
</style>
