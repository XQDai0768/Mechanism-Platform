<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Layers3, LogOut, X } from 'lucide-vue-next'
import App from './App.vue'
import Stack from './Stack.vue'
import { api, message, type User } from './catalog'

const user = ref<User>()
const username = ref('')
const nickname = ref('')
const password = ref('')
const displayName = ref('')
const current = ref('')
const confirm = ref('')
const registering = ref(false)
const registrationOpen = ref(false)
const canUpload = ref(false)
const busy = ref(false)
const ready = ref(false)
const error = ref('')
const account = ref<HTMLDialogElement>()
const sessions = new BroadcastChannel('mechanism-account')
sessions.onmessage = ({data}) => {
  if (user.value && data.type === 'nickname' && data.username === user.value.username) {
    user.value.nickname = data.nickname
    displayName.value = data.nickname
  } else location.reload()
}

function clear() {
  password.value = current.value = confirm.value = error.value = ''
}

function signOut(reason = '') {
  account.value?.close()
  user.value = undefined
  registering.value = false
  refreshRegistration()
  clear()
  error.value = reason
}

window.addEventListener('session-expired', () => signOut('登录已过期，请重新登录。'))

async function refreshRegistration() {
  try { registrationOpen.value = (await api('/api/auth/registration')).enabled }
  catch { registrationOpen.value = false }
}

onMounted(async () => {
  try { user.value = await api('/api/auth/me') }
  catch (e) { error.value = message(e) }
  finally { ready.value = true }
  if (!user.value) refreshRegistration()
})

async function openAccount() {
  clear()
  displayName.value = user.value!.nickname
  account.value?.showModal()
  try { canUpload.value = (await api('/api/auth/access')).can_upload }
  catch (e) { error.value = message(e) }
}

async function saveNickname() {
  if (busy.value || !displayName.value.trim()) return
  busy.value = true
  error.value = ''
  try {
    const updated: User = await api('/api/auth/nickname', 'PUT', {nickname: displayName.value.trim()})
    user.value = updated
    account.value?.close()
    sessions.postMessage({type: 'nickname', username: updated.username, nickname: updated.nickname})
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

async function submit() {
  if (busy.value) return
  if ((registering.value || user.value) && confirm.value !== password.value) {
    error.value = '两次填写的密码不一致。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const path = user.value ? 'password' : registering.value ? 'register' : 'login'
    const body = user.value ? {current: current.value, password: password.value} :
      {username: username.value, password: password.value, nickname: registering.value ? nickname.value : undefined}
    user.value = await api('/api/auth/' + path, 'POST', body)
    clear()
    account.value?.close()
    registering.value = false
    sessions.postMessage('changed')
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}

async function logout() {
  busy.value = true
  try {
    await api('/api/auth/logout', 'POST')
    signOut()
    sessions.postMessage('changed')
  } catch (e) { error.value = message(e) }
  finally { busy.value = false }
}
</script>

<template>
  <template v-if="user">
    <App :user="user" @account="openAccount"/>
    <dialog ref="account" aria-label="账号设置" @close="clear">
      <div class="dialog-title">
        <h2>账号设置</h2><button class="icon" aria-label="关闭" @click="account?.close()"><X :size="20"/></button>
      </div>
      <form class="profile" @submit.prevent="saveNickname">
        <div class="row">
          <label for="login-id">登录账号</label>
          <small class="push">{{ user.admin ? '管理员' : canUpload ? '已开通入库权限' : '入库需管理员授权' }}</small>
        </div>
        <input id="login-id" :value="user.username" autocomplete="username" readonly>
        <label for="display-name">昵称（所属应用）</label>
        <div class="row">
          <input id="display-name" v-model="displayName" autocomplete="nickname" required maxlength="50">
          <button class="primary" :disabled="busy || !displayName.trim() || displayName.trim() === user.nickname">保存昵称</button>
        </div>
      </form>
      <div v-if="error" class="error account-error" role="alert">{{ error }}</div>
      <form @submit.prevent="submit">
        <label>当前密码<input v-model="current" type="password" autocomplete="current-password" required maxlength="128"></label>
        <label>新密码<input v-model="password" type="password" autocomplete="new-password" required minlength="6" maxlength="128"></label>
        <label>确认新密码<input v-model="confirm" type="password" autocomplete="new-password" required maxlength="128"></label>
        <div class="row">
          <button type="button" :disabled="busy" @click="logout"><LogOut :size="16"/>退出登录</button>
          <button class="primary push" :disabled="busy">修改密码</button>
        </div>
      </form>
    </dialog>
  </template>
  <main v-else-if="ready" class="signin">
    <section class="panel">
      <div class="hero">
        <Stack/>
        <div class="brand"><Layers3 :size="29"/>智能机理库</div>
        <h1>{{ registering ? '注册账号' : '账号登录' }}</h1>
      </div>
      <form @submit.prevent="submit">
        <label v-if="registering">昵称（所属应用）<input v-model.trim="nickname" required maxlength="50" autocomplete="nickname" placeholder="请输入唯一的应用名称"></label>
        <label>账号<input v-model.trim="username" required autocomplete="username" maxlength="40"
          pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,39}" title="以字母或数字开头，可使用英文句点、下划线和连字符" placeholder="请输入账号"></label>
        <label>密码<input v-model="password" type="password" required :minlength="registering ? 6 : 1" maxlength="128"
          :autocomplete="registering ? 'new-password' : 'current-password'" :placeholder="registering ? '至少 6 位' : '请输入密码'"></label>
        <label v-if="registering">确认密码<input v-model="confirm" type="password" required autocomplete="new-password" maxlength="128" placeholder="再次输入密码"></label>
        <div v-if="error" role="alert" class="error">{{ error }}</div>
        <button class="primary" :disabled="busy">{{ busy ? '请稍候…' : registering ? '注册并登录' : '登录' }}</button>
        <small v-if="registering">注册后可调用算法和模型，新增入库请联系管理员授权。</small>
        <button v-if="registrationOpen || registering" class="link" type="button" :disabled="busy" @click="registering = !registering; clear()">{{ registering ? '已有账号，返回登录' : '没有账号？注册新账号' }}</button>
      </form>
    </section>
  </main>
</template>

<style scoped>
.signin { min-height: 100vh; min-height: 100dvh; display: grid; place-items: center; padding: 20px; background: radial-gradient(ellipse at top,#e1ecff,transparent 75%); }
.panel,dialog { width: min(420px,100%); overflow-wrap: anywhere; }
.panel { overflow: hidden; box-shadow: 0 14px 50px #0e306615; }
.hero { padding: 28px 32px 21px; border-bottom: 1px solid var(--line); }
.brand { color: #2354ac; font-size: 16px; gap: 8px; margin-bottom: 15px; }
form,label { display: grid; gap: 8px; }
form { padding: 24px 32px; gap: 17px; }
input,.primary { min-height: 42px; font-size: 14px; }
label { font-weight: 500; }
.profile { gap: 8px; border-bottom: 1px solid var(--line); }
.profile input[readonly] { color: var(--muted); background: #f4f6fa; margin-bottom: 9px; }
dialog .account-error { margin: 16px 32px 0; }
.error { margin: 0; }
.link { min-height: 24px; }
</style>
