<script setup lang="ts">
import { ref } from 'vue'
import { ShieldCheck, X, Search, Trash2, RefreshCw } from 'lucide-vue-next'
import { api, message } from './catalog'

interface Account { username: string; nickname: string; enabled: boolean }
interface Log { id: number; actor: string; created: string; action: string; target: string; ok: number }
interface Storage { total: number; files: number; bytes: number; keys: string[] }
interface Plan { count: number; files: number; bytes: number; protected: number; cutoff: string; confirmation: string }

const tabs = ['账号权限', '操作日志', '记录清理']
const dialog = ref<HTMLDialogElement>()
const tab = ref(0)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const users = ref<Account[]>([])
const registration = ref(false)
const rows = ref<Log[]>([])
const more = ref(false)
const actor = ref('')
const keyword = ref('')
const usage = ref<Storage>()
const scope = ref({ days: 90, actor: '', key: '' })
const plan = ref<Plan>()
const confirmed = ref(false)
const admin = (path: string, method = 'GET', body?: unknown) => api('/api/admin/' + path, method, body)
function size(bytes: number) {
  if (bytes < 1024) return bytes + ' B'
  const unit = Math.min(3, Math.floor(Math.log2(bytes) / 10))
  return +(bytes / 1024 ** unit).toFixed(2) + ' ' + ['B', 'KiB', 'MiB', 'GiB'][unit]
}

async function perform(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try { await fn() }
  catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

function resetPlan() {
  plan.value = undefined
  confirmed.value = false
  error.value = notice.value = ''
}
async function logs(append = false) {
  const params = new URLSearchParams({actor: actor.value, keyword: keyword.value.trim()})
  if (append) params.set('before', String(rows.value[rows.value.length-1].id))
  const page = await admin('activity?' + params)
  rows.value = append ? rows.value.concat(page.items) : page.items
  more.value = page.more
}
function show(index: number) {
  if (busy.value) return
  if (!dialog.value?.open) {
    dialog.value?.showModal()
    actor.value = keyword.value = ''
    scope.value = { days: 90, actor: '', key: '' }
  }
  if (index===0) users.value = []
  if (index===1) rows.value = []
  if (index===2) usage.value = undefined
  tab.value = index
  resetPlan()
  perform(async () => {
    if (index === 0) {
      const data = await admin('accounts')
      users.value = data.users
      registration.value = data.registration
    } else if (index === 1) await logs()
    else usage.value = await admin('storage')
  })
}
function toggle(account?: Account) {
  perform(async () => {
    const enabled = !(account ? account.enabled : registration.value)
    const path = account ? 'accounts/' + account.username + '/upload' : 'registration'
    await admin(path, 'PUT', {enabled})
    if (account) account.enabled = enabled
    else registration.value = enabled
    notice.value = '设置已保存'
  })
}
function cleanup(remove = false) {
  perform(async () => {
    const confirmation = remove && confirmed.value ? plan.value?.confirmation : undefined
    resetPlan()
    const result = await admin('cleanup', 'POST', {...scope.value, confirmation})
    if (!confirmation) { plan.value = result; return }
    notice.value = '已清理 ' + result.count + ' 条运行记录和 ' + result.files + ' 个附件'
    scope.value.key = ''
    usage.value = await admin('storage')
  })
}
</script>

<template>
  <button class="admin-open" title="系统管理" aria-label="系统管理" @click="show(0)">
    <ShieldCheck :size="16"/><span>系统管理</span>
  </button>
  <dialog ref="dialog" aria-label="系统管理" class="admin-panel">
    <div class="dialog-title"><h2>系统管理</h2>
      <button class="icon" aria-label="关闭系统管理" @click="dialog?.close()"><X :size="20"/></button>
    </div>
    <nav>
      <button v-for="(label,i) in tabs" :key="label" :class="{chosen:tab===i}" :disabled="busy" @click="show(i)">{{ label }}</button>
      <button class="icon push" title="刷新当前页" :disabled="busy" @click="show(tab)"><RefreshCw :size="15"/></button>
    </nav>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="notice" class="notice" role="status">{{ notice }}</p>
    <article :key="tab" :aria-busy="busy">
      <template v-if="tab===0">
        <div class="row rule">
          <div><h3>开放注册</h3><small>新账号默认可调用和试运行，入库需管理员授权。</small></div>
          <button class="switch push" role="switch" aria-label="开放注册" :aria-checked="registration" :disabled="busy || !users.length" @click="toggle()"/>
        </div>
        <div class="row heading"><h3>入库权限</h3><small>控制新增登记、上传程序和发布组合。撤销后仍可维护已有条目。</small></div>
        <div v-for="u in users" :key="u.username" class="row person">
          <strong>{{ u.nickname }}</strong><small>{{ u.username }}</small>
          <small v-if="u.username==='admin'" class="push">管理员 · 始终允许</small>
          <template v-else>
            <small class="push">{{ u.enabled?'允许入库':'未授权' }}</small>
            <button class="switch" role="switch" :aria-label="u.username+' 入库权限'" :aria-checked="u.enabled"
              :disabled="busy" @click="toggle(u)"/>
          </template>
        </div>
      </template>
      <template v-else-if="tab===1">
        <form class="filters-log" @submit.prevent="perform(()=>logs())">
          <select aria-label="操作账号" v-model="actor" :disabled="busy" @change="perform(()=>logs())">
            <option value="">全部账号</option>
            <option v-for="u in users" :key="u.username" :value="u.username">{{ u.nickname }} · {{ u.username }}</option>
          </select>
          <input v-model="keyword" type="search" placeholder="搜索操作、版本标识或目标账号" :disabled="busy" @input="more=false">
          <button :disabled="busy"><Search :size="15"/>查询</button>
        </form>
        <div class="log labels" v-if="rows.length"><span>时间</span><span>操作账号</span><span>操作</span><span>对象及编号</span><span>结果</span></div>
        <div v-if="!rows.length" class="empty">{{ busy?'查询中…':'暂无相关操作' }}</div>
        <div v-for="item in rows" :key="item.id" class="log">
          <small>{{ new Date(item.created.replace(' ','T')+'Z').toLocaleString() }}</small>
          <strong>{{ item.actor }}</strong><span>{{ item.action }}</span><code>{{ item.target }}</code>
          <span :class="item.ok?'yes':'danger'">{{ item.ok?'成功':'失败' }}</span>
        </div>
        <button v-if="more" class="link" :disabled="busy" @click="perform(()=>logs(true))">加载更早的记录</button>
      </template>
      <template v-else-if="usage">
        <div class="metrics">
          <div><small>运行记录</small><b>{{ usage.total }} 条</b></div>
          <div><small>输入输出附件</small><b>{{ usage.files }} 个</b></div>
          <div><small>附件内容大小</small><b>{{ size(usage.bytes) }}</b></div>
        </div>
        <form class="scope" @submit.prevent="cleanup()" @input="resetPlan" @change="resetPlan">
          <label>保留天数<input type="number" v-model.number="scope.days" min="1" max="36500" required :disabled="busy"></label>
          <label>调用账号<select v-model="scope.actor" :disabled="busy">
            <option value="">全部账号</option>
            <option v-for="u in users" :key="u.username" :value="u.username">{{ u.nickname }} · {{ u.username }}</option>
          </select></label>
          <label>算法或模型版本<select v-model="scope.key" :disabled="busy">
            <option value="">全部版本</option>
            <option v-for="k in usage.keys" :key="k">{{ k }}</option>
          </select></label>
          <button :disabled="busy">预览清理范围</button>
        </form>
        <p>仅手动清理。批量报告引用和其他运行复用的记录会保留。未记录调用者的旧记录只在选择全部账号时参与清理。</p>
        <p>清理后的空间供数据库复用，磁盘文件大小可能不变。建议操作前先备份。</p>
        <div class="plan" v-if="plan">
          <h3>{{ plan.cutoff }} 00:00 UTC 之前可清理 {{ plan.count }} 条记录</h3>
          <p>包含 {{ plan.files }} 个附件（{{ size(plan.bytes) }}），已跳过 {{ plan.protected }} 条被引用记录。</p>
          <div v-if="plan.count" class="row">
            <label class="row"><input type="checkbox" v-model="confirmed">确认永久删除上述记录及附件</label>
            <button class="red push" :disabled="!confirmed || busy" @click="cleanup(true)"><Trash2 :size="15"/>确认清理</button>
          </div>
        </div>
      </template>
    </article>
  </dialog>
</template>

<style scoped>
.admin-open { background:transparent; color:#e0eafa; padding:0; border:0; gap:6px }
.admin-open:hover:not(:disabled) { background:transparent; color:white }
.admin-panel { color:#19273e; width:min(850px,95vw); height:min(620px,92vh); text-align:left }
.admin-panel[open] { display:flex; flex-direction:column }
nav { flex:none; border-top:0; gap:20px; padding:0 24px }
nav button { min-height:46px }
article { min-height:0; overflow:auto; font-size:13px; scrollbar-width:thin }
.error,.notice { margin:10px 24px 0; font-size:13px }
.notice { color:#057e62 }
.rule,.metrics,.plan { padding:16px; border-radius:10px; background:#f2f6fd }
.rule h3 { margin-bottom:6px }
.heading { margin:22px 0 8px; flex-wrap:wrap }
.person,.log { border-bottom:1px solid var(--line); padding:13px 4px }
.person strong { font-weight:500 }
.switch { flex:none; border-radius:16px; width:40px; min-height:23px; border:0; padding:3px; background:#97a6bd; justify-content:start }
.switch[aria-checked=true] { background:var(--blue); justify-content:end }
.switch:hover:not(:disabled) { background:#7688a7 }
.switch[aria-checked=true]:hover:not(:disabled) { background:#154bc9 }
.switch::after { content:''; width:17px; height:17px; border-radius:50%; background:white }
.log,.filters-log,.scope,.metrics { display:grid; gap:12px; align-items:center }
.log { grid-template-columns:1.65fr 1fr 1fr 2.5fr 36px }
.labels { color:var(--muted); font-size:12px; padding-block:10px }
.log code { font-size:12px }
.filters-log { grid-template-columns:1fr 1.7fr auto; margin-bottom:10px }
.scope { grid-template-columns:90px 1fr 1.2fr auto; align-items:end; margin:22px 0 14px }
.scope label { min-width:0 }
.scope select,.scope input { margin-top:6px }
.metrics { grid-template-columns:repeat(3,1fr) }
.metrics b { display:block; font-size:18px; margin-top:6px }
.plan { margin-top:20px; background:#fff6ed }
.plan p { margin:8px 0 }
.plan input[type=checkbox] { width:16px; min-height:16px; margin:0; accent-color:var(--blue) }
.plan label { cursor:pointer }
@media(max-width:750px) {
  .admin-open span { display:none }
  .filters-log,.scope,.log { grid-template-columns:1fr 1fr }
  .labels { display:none }
  .log code { grid-column:1/-1 }
  .admin-panel nav { gap:9px; padding:0 12px }
  .person,.plan .row { flex-wrap:wrap }
  article { padding:14px }
}
</style>
