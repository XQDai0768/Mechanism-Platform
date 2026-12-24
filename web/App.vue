<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  ArrowLeft, Box, Boxes, ChevronDown, ChevronLeft, ChevronRight, Binary,
  Layers3, ListFilter, PanelLeft, Plus, RefreshCw, Search, Trash2, UserRound,
} from 'lucide-vue-next'
import { api, categories, kinds, keyOf, message, request, versionLabel, statusOf, type Action, type User, type Entry, type Kind, type Mode, type Transfer } from './catalog'
import AdminPanel from './AdminPanel.vue'
import Editor from './Editor.vue'
import Detail from './Detail.vue'
import Designer from './Designer.vue'

const props = defineProps<{ user: User }>()
defineEmits<{ account: [] }>()
const canUpload = ref(props.user.admin)
const viewer = computed(() => ({...props.user, can_upload: canUpload.value}))
async function refreshAccess() {
  if (props.user.admin) return
  try { canUpload.value = (await api('/api/auth/access')).can_upload }
  catch (e) { canUpload.value = false; notify(message(e)) }
}
const entries = ref<Entry[]>([])
const trash = ref(false)
const selected = ref('')
const query = ref('')
const application = ref('')
const kind = ref<Kind | ''>('')
const category = ref('')
const loading = ref(false)
const failure = ref('')
const notice = ref('')
const mode = ref<Mode>()
const designer = ref<InstanceType<typeof Designer>>()
const detail = ref<InstanceType<typeof Detail>>()
const applications = ref<string[]>([])
const otherApplications = computed(() => applications.value.filter(name => name !== props.user.nickname))
const browsing = ref(false)
const list = ref<HTMLElement>()
const pageSize = ref(5)
const page = ref(1)
const matches = computed(() => entries.value.filter(({card, owner}) => {
  const text = [owner.nickname, owner.username, card.name, keyOf(card), card.type, card.scope, card.reference,
    ...(card.tags ?? [])].join(' ')
  return text.toLowerCase().includes(query.value.trim().toLowerCase()) &&
    (!application.value || owner.nickname === application.value)
}))
const kindOptions = ['', ...kinds] as const
function byKind(value: Kind | '') {
  return value ? matches.value.filter(e => e.card.kind === value) : matches.value
}
const filtered = computed(() => {
  const items = byKind(kind.value)
  return category.value ? items.filter(e => e.card.type === category.value) : items
})
const current = computed<Entry | undefined>(previous => {
  if (filtered.value.length) {
    return filtered.value.find(e => keyOf(e.card) === selected.value) ?? filtered.value[0]
  }
  // Keep the open form and search box in place when a query has no matches.
  return previous && entries.value.includes(previous) ? previous : undefined
})
const pageCount = computed(() => Math.ceil(filtered.value.length / pageSize.value))
const pageItems = computed(() => filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

// Browsing pages keeps the current run form intact. Opening a version locates its page.
function locateCurrent() {
  const index = current.value ? filtered.value.indexOf(current.value) : 0
  page.value = Math.floor(Math.max(0, index) / pageSize.value) + 1
}
watch(current, locateCurrent)
watch(page, () => list.value?.scrollTo(0, 0))
const resizeList = new ResizeObserver(([{contentRect}]) => {
  if (!contentRect.height) return
  // A standard row is 56px high, with a 2px gap between rows.
  const size = Math.max(1, Math.min(10, Math.floor((contentRect.height + 2) / 58)))
  if (size === pageSize.value) return
  const first = (page.value - 1) * pageSize.value
  const showingCurrent = current.value && pageItems.value.includes(current.value)
  pageSize.value = size
  if (showingCurrent) locateCurrent()
  else page.value = Math.floor(first / size) + 1
})
onUnmounted(() => resizeList.disconnect())
watch(kind, value => {
  if (value === '模型') category.value = ''
})
watch([query, application, category, kind], () => {
  selected.value = ''
  page.value = 1
}, { flush: 'sync' })

const versions = computed(() => entries.value.filter(e => e.card.id === current.value?.card.id))

function summary(item: Entry) {
  return [!application.value && item.owner.nickname, item.card.type, versionLabel(item.card.version),
    !item.executable && statusOf(item)].filter(Boolean).join(' · ')
}

function resetFilters() {
  kind.value = ''
  query.value = application.value = category.value = ''
}

function openItem(key: string) {
  selected.value = key
  browsing.value = false
}

function select(key: string) {
  if (!filtered.value.some(e => keyOf(e.card) === key)) resetFilters()
  openItem(key)
  locateCurrent()
}

async function transfer(item: Transfer) {
  if (!current.value || keyOf(current.value.card) !== item.target) select(item.target)
  await nextTick()
  if (!current.value?.executable || keyOf(current.value.card) !== item.target) {
    notify('目标版本不可用，请刷新目录')
    return
  }
  detail.value?.attach(item)
  notify('已带入结果，请核对参数后开始计算')
}

async function refresh() {
  loading.value = true
  const deleted = trash.value
  try {
    const [rows, names] = await Promise.all([request(deleted ? '?deleted=true' : ''), request('/applications')])
    if (deleted !== trash.value) return
    entries.value = rows
    if (!deleted) designEntries.value = rows
    applications.value = names
    failure.value = ''
    if (!applications.value.includes(application.value)) application.value = ''
  } catch (error) {
    if (deleted === trash.value) failure.value = message(error)
  } finally {
    if (deleted === trash.value) loading.value = false
  }
}

function switchView(deleted: boolean, key = '') {
  browsing.value = deleted
  trash.value = deleted
  resetFilters()
  entries.value = []
  selected.value = key
  return refresh()
}

let timer: number
function notify(text: string) {
  notice.value = text
  clearTimeout(timer)
  timer = window.setTimeout(() => notice.value = '', 2500)
}

async function stateChanged(key: string, action: Action) {
  if (action === 'restore') await switchView(false, key)
  else {
    selected.value = action === 'delete' ? '' : key
    await refresh()
  }
  notify({delete: '版本已移入回收站', restore: '版本已恢复', disable: '版本已停用', enable: '版本已启用'}[action])
}

async function changed(key: string, published = false) {
  mode.value = undefined
  await refresh()
  select(key)
  notify(published ? '样例验证通过，已注册' : '已保存')
}
watch(() => props.user.nickname, (name, previous) => {
  if (application.value === previous) application.value = name
  notify('昵称已更新')
  refresh()
})
const designing = ref(false)
const visited = ref(false)
const designEntries = ref<Entry[]>([])
async function editDesign(key:string) {
  visited.value=true
  await nextTick()
  try {
    if (await designer.value?.openVersion(key)) location.hash='design'
  } catch (error) { notify(message(error)) }
}
async function published(key:string) {
  location.hash='catalog'
  await changed(key, true)
}
function changePage() {
  designing.value = location.hash === '#design'
  if (designing.value) {
    visited.value = true
    if (trash.value) switchView(false)
  }
}
onMounted(() => {
  refreshAccess()
  window.addEventListener('focus',refreshAccess)
  resizeList.observe(list.value!)
  changePage()
  window.addEventListener('hashchange',changePage)
  refresh()
})
onUnmounted(()=>{
  window.removeEventListener('hashchange',changePage)
  window.removeEventListener('focus',refreshAccess)
})
</script>

<template>
  <div class="app-shell">
    <header class="top">
      <div class="wrap">
        <div class="brand"><Layers3 :size="30" stroke-width="2.3" />智能机理库</div>
        <div class="page-links">
          <a href="#catalog" @click="trash && !loading && switchView(false)" :aria-current="!designing?'page':undefined">算法与模型管理</a>
          <a href="#design" :aria-current="designing?'page':undefined">算法设计</a>
        </div>
        <span class="service"><i :class="{ offline: failure }"></i>{{ failure ? '连接异常' : loading ? '同步中' : '服务在线' }}</span>
        <AdminPanel v-if="user.admin"/>
        <button class="account" :title="user.nickname + '（' + user.username + '） · 账号设置与退出登录'" @click="$emit('account')">
          <UserRound :size="17"/><span>{{ user.nickname }}</span>{{ user.admin ? '管理员' : '' }}<ChevronDown :size="14"/>
        </button>
      </div>
    </header>
    <Designer ref="designer" :user="viewer" @published="published" v-if="visited" v-show="designing" :entries="designEntries" :loading="loading" :failure="failure" @refresh="refresh"/>
    <main v-show="!designing" class="wrap catalog" aria-label="算法与模型管理">
      <div v-if="failure" role="alert" class="error">{{ failure }} <button @click="refresh">重新连接</button></div>
      <button v-if="current" class="directory-switch" :aria-expanded="browsing" aria-controls="directory"
        @click="browsing = !browsing">
        <PanelLeft :size="16"/>{{ browsing ? '返回详情' : trash ? '回收站目录' : '切换算法或模型' }}
        <span class="counter">{{ filtered.length }}</span>
      </button>
      <div class="workspace" :class="{ browsing, vacant: !current }">
        <aside id="directory" class="panel directory" aria-label="资源目录">
          <div class="filters">
            <div v-if="trash" class="row trash-title">
              <Trash2 :size="17"/><h1>回收站</h1>
              <button class="link push" :disabled="loading" @click="switchView(false)"><ArrowLeft :size="15"/>返回目录</button>
            </div>
            <div class="row catalog-tools">
              <div class="row kinds" role="group" aria-label="入库类型">
                <button v-for="k in kindOptions" :key="k" :aria-pressed="kind === k" @click="kind = k">
                  {{ k || '全部' }}<span class="counter">{{ byKind(k).length }}</span>
                </button>
              </div>
              <button v-if="!trash && canUpload" class="primary push" @click="mode = 'create'"><Plus :size="16"/>新增入库</button>
            </div>
            <div class="selectors" :class="{wide: kind === '模型'}">
              <label class="search">
                <Search :size="16"/><input v-model="query" type="search" placeholder="搜索目录" aria-label="搜索目录" title="搜索名称、标识、应用或标签">
              </label>
              <label>
                <select v-model="application" aria-label="所属应用" :title="application || '全部应用'">
                  <option value="">全部应用</option>
                  <option :value="user.nickname">我的 · {{ user.nickname }}</option>
                  <option v-for="name in otherApplications" :key="name" :value="name">{{ name }}</option>
                </select>
                <ChevronDown :size="15"/>
              </label>
            </div>
            <div v-if="kind !== '模型'" class="categories" role="group" aria-label="算法用途分类">
              <button v-for="c in ['', ...categories]" :key="c" :aria-pressed="category === c"
                @click="category = c">{{ c || '不限' }}</button>
            </div>
          </div>
          <div ref="list" class="models">
            <button v-for="item in pageItems" :key="keyOf(item.card)" class="model"
              :class="{active: current === item}" :aria-pressed="current === item"
              @click="openItem(keyOf(item.card))">
              <span class="symbol" :class="{violet:item.card.kind==='模型'}">
                <component :is="item.card.kind==='模型'?Box:Binary" :size="22"/>
              </span>
              <span class="model-text">
                <strong :title="item.card.name">{{ item.card.name }}</strong>
                <small :title="summary(item)">
                  <b :class="{trained: item.card.kind === '模型'}">{{ item.card.composite?'组合算法':item.card.kind }}</b>
                  {{ summary(item) }}
                </small>
              </span>
              <ChevronRight class="chev" :size="16"/>
            </button>
            <div v-if="!filtered.length && !loading" class="empty" role="status">
              <ListFilter/>{{ !entries.length && trash ? '回收站为空' : '暂无符合条件的' + (kind || '算法或模型') }}
              <small v-if="current">已保留当前打开的条目</small>
              <button v-if="entries.length" class="link" @click="resetFilters">清除筛选</button>
            </div>
          </div>
          <div class="catalog-footer row">
            <button v-if="!trash" class="link" :disabled="loading" @click="switchView(true)"><Trash2 :size="15"/>回收站</button>
            <button class="icon" title="刷新目录" aria-label="刷新目录" :disabled="loading" @click="refresh"><RefreshCw :size="15"/></button>
            <div v-if="pageCount > 1" class="pager row push">
              <button aria-label="上一页" title="上一页" :disabled="page === 1" @click="page--"><ChevronLeft :size="16"/></button>
              <small aria-live="polite">{{ page }} / {{ pageCount }}</small>
              <button aria-label="下一页" title="下一页" :disabled="page === pageCount" @click="page++"><ChevronRight :size="16"/></button>
            </div>
          </div>
        </aside>
        <Detail v-if="current" :can-upload="canUpload" ref="detail" :key="current.revision" :entry="current" :versions="versions" :entries="entries" @transfer="transfer"
          @design="editDesign" @open="mode = $event" @select="select" @changed="stateChanged"/>
        <div v-else class="panel empty placeholder"><Boxes :size="36"/>{{ loading ? '读取目录中…' : trash && !entries.length ? '回收站为空' : !entries.length ? '目录为空，请先由有入库权限的账号添加算法或模型' : '暂无可显示的条目，请调整筛选条件' }}</div>
      </div>
    </main>
  </div>
  <Editor v-if="mode" :user="viewer" :mode="mode" :entry="current" :kind="kind" :category="category"
    @close="mode = undefined" @saved="changed"/>
  <div v-if="notice" class="toast" role="status">{{ notice }}</div>
</template>
