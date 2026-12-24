<script setup lang="ts">
import {computed, nextTick, onMounted, onUnmounted, ref, watch} from 'vue'
import {AlertCircle, Check, FolderOpen, PackageCheck, Save, Trash2, X} from 'lucide-vue-next'
import {api, isAttachment, categories, message, type Card, type User} from './catalog'
import {workflowRequest, type Design, type Draft, type Trial} from './design'

const props=defineProps<{
  uploads:Map<string,File>; design:Design; user:User; draft?:Draft; original?:Card; dirty:boolean; snapshot:string
  load:(d:Design,draft:Draft)=>Promise<boolean>
}>()
const emit=defineEmits<{
  saved:[draft:Draft, snapshot:string]; deleted:[id:string]; hint:[text:string]
  publish:[]; published:[key:string]
}>()
const busy=ref(false)
const error=ref('')
const drafts=ref<Draft[]>([])
const folder=ref<HTMLDialogElement>()
const browsing=ref(false)
const form=ref<HTMLDialogElement>()
const owners=ref<User[]>([])
const owner=ref('')
const id=ref('')
const version=ref('')
const name=ref('')
const category=ref('')
const scope=ref('')
const trusted=ref(false)
const shareSample=ref(false)
const trial=ref<Trial>()

const autosave=ref<boolean>()
const updating=ref(false)
async function preference(toggle=false) {
  if (updating.value) return
  updating.value=true
  try {
    const path='/api/designs/autosave'
    const data=toggle ? await api(path,'PUT',{enabled:!autosave.value}) : await api(path)
    autosave.value=data.enabled
  } catch (e) {
    if (!toggle) autosave.value=undefined
    emit('hint','无法'+(toggle?'修改':'读取')+'自动保存设置。'+message(e))
  } finally { updating.value=false }
}
const refresh=()=>preference()
onMounted(()=>{
  refresh()
  window.addEventListener('focus',refresh)
})
onUnmounted(()=>window.removeEventListener('focus',refresh))

const basics=ref<HTMLDialogElement>()
const titleInput=ref<HTMLInputElement>()
const editing=ref(false)
const copying=ref(false)
const draftName=ref('')
const details=ref('')
const saveError=ref('')
const saving=ref(false)
const ownDraft=computed(()=>!props.draft || props.draft.owner===props.user.username)
const saveTitle=computed(()=>{
  if (saveError.value) return saveError.value+' 点击重试或另存。'
  if (!ownDraft.value) return '正在编辑其他账号的草稿，仅手动保存 (Ctrl+S)'
  return '编辑基本信息并保存草稿 (Ctrl+S)'
})
watch(()=>props.design,()=>{ saveError.value='' })
const canAutoSave=computed(()=>autosave.value && ownDraft.value && props.dirty &&
  !busy.value && !updating.value && !browsing.value && !editing.value && !saveError.value)
watch([()=>props.snapshot,canAutoSave],(_,__,cleanup)=>{
  if (!canAutoSave.value) return
  const timer=window.setTimeout(()=>persist(true),2000)
  cleanup(()=>window.clearTimeout(timer))
})

async function save(copy=false) {
  if (busy.value || editing.value) return
  editing.value=true
  copying.value=copy
  error.value=''
  details.value=props.design.scope
  draftName.value=props.design.name.trim()
  basics.value?.showModal()
  if (copy || !draftName.value || draftName.value==='未命名算法') {
    busy.value=true
    try {
      const params=new URLSearchParams({key:props.draft?.id??'',copy:String(copy)})
      draftName.value=(await api('/api/designs/suggest-name?'+params)).name
    } catch (e) { error.value=message(e) }
    finally { busy.value=false }
  }
  await nextTick()
  titleInput.value?.focus()
  titleInput.value?.select()
}

async function persist(automatic=false) {
  if (busy.value || (automatic && !canAutoSave.value)) return
  busy.value=saving.value=true
  error.value=''
  const design=props.design
  const copy=!automatic && copying.value
  const draft=copy?undefined:props.draft
  const params=new URLSearchParams()
  if (draft) { params.set('key',draft.id); params.set('revision',draft.revision) }
  if (automatic) params.set('automatic','true')
  // Keep edits made while the request is in flight separate from this snapshot.
  const drawing:Design=JSON.parse(props.snapshot)
  const previousName=drawing.name
  if (!automatic) {
    drawing.name=draftName.value.trim()
    drawing.scope=details.value.trim()
  }
  try {
    const inputs=drawing.inputs.map(f=>isAttachment(f)?{...f,value:''}:f)
    const result=await api('/api/designs?'+params,'POST',{...drawing,inputs})
    if (design!==props.design) return
    saveError.value=''
    drawing.name=result.name
    if (design.name===previousName) design.name=result.name
    if (!automatic) {
      design.scope=drawing.scope
      basics.value?.close()
      emit('hint',inputs.some(isAttachment)?'草稿已保存，重新打开时需重新选择附件':copy?'已另存为新草稿':'草稿已保存到机理库')
    }
    emit('saved',result,JSON.stringify(drawing))
  } catch (e) {
    if (design!==props.design) return
    saveError.value=message(e)
    if (automatic) emit('hint',saveError.value+' 自动保存已暂停，请手动保存或另存。')
    else error.value=saveError.value
  } finally { busy.value=saving.value=false }
}
async function browse() {
  error.value=''
  browsing.value=true
  folder.value?.showModal()
  busy.value=true
  try { drafts.value=await api('/api/designs') }
  catch (e) { error.value=message(e) }
  finally { busy.value=false }
}
async function open(draft:Draft) {
  busy.value=true
  try {
    const {drawing,...saved}=await api('/api/designs/'+draft.id)
    if (await props.load(drawing,saved)) folder.value?.close()
  } catch (e) { error.value=message(e) }
  finally { busy.value=false }
}
async function remove(draft:Draft) {
  if (!confirm('删除草稿“'+draft.name+'”？已发布的版本将保留。')) return
  busy.value=true
  try {
    await api('/api/designs/'+draft.id+'?revision='+draft.revision,'DELETE')
    drafts.value=drafts.value.filter(d=>d.id!==draft.id)
    if (draft.id===props.draft?.id) saveError.value='当前草稿已删除。'
    emit('deleted',draft.id)
  } catch (e) { error.value=message(e) }
  finally { busy.value=false }
}

async function publish(body:Trial) {
  trial.value=body
  const original=props.original
  id.value=original?.id??''
  name.value=body.workflow.name
  version.value=original?'':'1.0'
  category.value=original?.type??'其他'
  scope.value=props.design.scope
  owner.value=props.user.username
  trusted.value=false
  shareSample.value=false
  error.value=''
  form.value?.showModal()
  if (props.user.admin && !original) {
    try { owners.value=await api('/api/auth/users') }
    catch (e) { error.value=message(e) }
  }
}
async function submit() {
  if (!trial.value || busy.value) return
  busy.value=true
  error.value=''
  try {
    const d=props.design
    const params=new URLSearchParams()
    if (d.base) params.set('base',d.base)
    else if (props.user.admin) params.set('owner',owner.value)
    const positions=Object.fromEntries(d.nodes.map(({id,x,y})=>[id,{x,y}]))
    trial.value.workflow.name=name.value
    const {key}=await workflowRequest('publish','?'+params,trial.value,d,props.uploads,{
      id:id.value||undefined, version:version.value, type:category.value, scope:scope.value,
      positions, trusted:trusted.value, share_sample:shareSample.value,
    })
    form.value?.close()
    emit('published',key)
  } catch (e) { error.value=message(e) }
  finally { busy.value=false }
}
defineExpose({publish,save})
</script>

<template>
  <button class="auto" role="switch" aria-label="自动保存" :aria-checked="!!autosave"
    :disabled="updating || saving || !ownDraft"
    :title="!ownDraft?'其他账号的草稿仅可手动保存':autosave===undefined?'重新读取设置':autosave?'停止编辑 2 秒后保存到草稿箱，点击关闭':'自动保存已关闭，点击开启'"
    @click="preference(autosave!==undefined)">
    <span class="track"></span>{{ autosave===undefined&&!updating?'重试读取':'自动保存' }}
  </button>
  <button :disabled="busy" title="打开已保存的设计" @click="browse"><FolderOpen :size="16"/>草稿箱</button>
  <button :disabled="busy" :title="saveTitle" :class="{unsaved:saveError}" @click="save()" aria-live="polite">
    <component :is="saveError?AlertCircle:draft&&!dirty?Check:Save" :size="16"/>
    {{ saving?'保存中…':saveError?'未保存':draft&&!dirty?'已保存':'保存草稿' }}
  </button>
  <button v-if="draft" :disabled="busy" class="link" @click="save(true)">另存</button>
  <button class="primary" :disabled="busy || !user.can_upload" :title="user.can_upload ? undefined : '请联系管理员开通入库权限'" @click="emit('publish')"><PackageCheck :size="16"/>发布入库</button>

  <dialog ref="basics" class="editor files" aria-labelledby="draft-heading" @close="editing=false" @cancel.prevent="!busy && basics?.close()">
    <form @submit.prevent="persist()">
      <div class="dialog-title">
        <h2 id="draft-heading" class="row"><Save :size="19"/>{{ copying?'另存为新草稿':'保存草稿' }}</h2>
        <button type="button" class="icon" title="关闭" :disabled="busy" @click="basics?.close()"><X/></button>
      </div>
      <article>
        <div class="form-grid">
          <label class="wide">算法名称
            <input ref="titleInput" v-model="draftName" required maxlength="100" :disabled="busy" placeholder="填写算法名称">
          </label>
          <label class="wide">功能说明（选填）
            <textarea v-model="details" rows="3" maxlength="1000" :disabled="busy" placeholder="说明算法用途，发布入库时会自动填入"></textarea>
          </label>
        </div>
        <small v-if="design.inputs.some(isAttachment)">草稿不保存附件，重新打开时请重新选择文件。</small>
        <p v-if="error" role="alert" class="error">{{ error }}</p>
      </article>
      <footer>
        <button type="button" :disabled="busy" @click="basics?.close()">取消</button>
        <button class="primary" :disabled="busy || !draftName.trim()">{{ saving?'保存中…':'确认保存' }}</button>
      </footer>
    </form>
  </dialog>

  <dialog ref="folder" class="files" @close="browsing=false" @cancel.prevent="!busy && folder?.close()">
    <div class="dialog-title"><h2 class="row"><FolderOpen :size="19"/>设计草稿</h2>
      <button class="icon" :disabled="busy" title="关闭" @click="folder?.close()"><X/></button>
    </div>
    <article>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <p v-else-if="!drafts.length">{{ busy?'加载中…':'还没有草稿。画布未连完也可以保存。' }}</p>
      <div v-for="d in drafts" :key="d.id" class="row item">
        <div><strong>{{ d.name }}</strong><small>{{ d.owner }} · {{ new Date(d.updated.replace(' ','T')+'Z').toLocaleString() }}</small></div>
        <button class="push" :disabled="busy" @click="open(d)">打开</button>
        <button class="icon" :disabled="busy" title="删除草稿" @click="remove(d)"><Trash2 :size="16"/></button>
      </div>
    </article>
  </dialog>

  <dialog ref="form" class="editor files" @cancel.prevent="!busy && form?.close()">
    <form @submit.prevent="submit">
      <div class="dialog-title"><h2 class="row"><PackageCheck :size="20"/>发布组合算法</h2>
        <button type="button" class="icon" :disabled="busy" title="关闭" @click="form?.close()"><X/></button>
      </div>
      <article>
        <p class="hint">{{ design.nodes.length-2 }} 个节点 · {{ design.inputs.length }} 个输入 · {{ design.outputs.length }} 个输出<br>
          {{ original?'基于 '+design.base+' 的独立副本发布，原版本保留。':'将代码、模型权重和字段定义打包入库。运行环境仍需具备第三方依赖。' }}</p>
        <div class="form-grid">
          <label class="wide">算法名称<input required v-model.trim="name" maxlength="100"></label>
          <label>算法标识<input v-model.trim="id" :readonly="!!original" placeholder="留空自动生成" maxlength="80"></label>
          <label>版本号<input v-model.trim="version" required maxlength="80" placeholder="填写新版本号"></label>
          <label>用途分类<select required v-model="category"><option v-for="c in categories" :key="c">{{ c }}</option></select></label>
          <label>所属应用<select v-if="!original && user.admin" v-model="owner" required>
            <option v-for="u in owners" :key="u.username" :value="u.username">{{ u.nickname }}</option>
            <option value="@other">其他应用</option>
          </select><input v-else readonly :value="original?.applications[0]||user.nickname"></label>
          <label class="wide">功能说明<textarea v-model.trim="scope" rows="3" required maxlength="1000" placeholder="说明需要什么输入、适用场景和返回结果"/></label>
        </div>
        <label class="trust"><input type="checkbox" v-model="shareSample">将本次测试输入和结果作为共享样例</label>
        <p v-if="shareSample" class="hint">测试数据和输入附件将随版本发布，请确认已脱敏。</p>
        <label class="trust"><input type="checkbox" v-model="trusted" required>
          我信任这些节点。发布时将分别执行原流程和独立包，对比输出。</label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
      </article>
      <footer><button type="button" :disabled="busy" @click="form?.close()">取消</button>
        <button class="primary" :disabled="busy||!trusted">{{ busy?'正在封装并验证…':'确认发布' }}</button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.auto { border:none; color:#536782; font-weight:500 }
.track { display:flex; align-items:center; width:30px; height:17px; padding:2px; background:#9aaabe; border-radius:16px }
.track::before { content:''; width:13px; height:13px; background:white; border-radius:50%; transition:transform .15s }
.auto[aria-checked=true] .track { background:var(--blue) }
.auto[aria-checked=true] .track::before { transform:translateX(13px) }
.unsaved { color:#b43638; border-color:#efb3ab }
.files { width:min(560px,94vw) }
.item { padding:13px 0; border-bottom:1px solid var(--line) }
.item small { display:block; margin-top:4px }
.files .error { margin:10px 0 0 }
</style>
