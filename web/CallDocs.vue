<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Check, Copy, Download } from 'lucide-vue-next'
import { keyOf, message, request, type Entry } from './catalog'

interface Example {
  url: string
  media: string
  body: string
  python: string
  powershell: string
}
interface Guide {
  examples: Example[]
  expected: string | null
  request: string
  upload: string
  usage: string
  response: string[]
}

const { entry } = defineProps<{ entry: Entry }>()
defineEmits<{ parameters: [] }>()
const path = '/' + keyOf(entry.card) + '/docs?revision=' + entry.revision
const guide = ref<Guide>()
const error = ref('')
const index = ref(0)
const example = computed(() => guide.value?.examples[index.value])
const languages = { python: 'Python', powershell: 'PowerShell 7', body: '请求 JSON' }
const language = ref<keyof typeof languages>('python')
const copied = ref('')

onMounted(async () => {
  try { guide.value = await request(path) }
  catch (e) { error.value = message(e) }
})

async function copy(code: string) {
  try {
    await navigator.clipboard.writeText(code)
    copied.value = code
    window.setTimeout(() => { copied.value = '' }, 2000)
  } catch { error.value = '浏览器无法写入剪贴板，请选中代码后手动复制。' }
}
</script>

<template>
  <section class="call-docs">
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template v-if="guide && example">
      <div class="row">
        <h3>调用接口</h3>
        <button class="link" @click="$emit('parameters')">查看参数定义</button>
        <a class="push" :href="'/api/models' + path + '&download=true'" download><Download :size="15"/>下载 Markdown</a>
      </div>
      <p v-if="entry.disabled" class="hint">此版本已停用，启用后才能调用。</p>
      <div v-if="guide.examples.length > 1" class="method">
        <button v-for="(item, i) in guide.examples" :key="item.url" :aria-pressed="i === index" @click="index = i">
          {{ i ? '上传本地文件' : '使用包内样例' }}
        </button>
      </div>
      <div class="row endpoint">
        <strong>POST</strong><code>{{ example.url }}</code>
        <small>{{ example.media }}</small>
      </div>
      <p>{{ example.media==='multipart/form-data' ? guide.upload : guide.request }}</p>
      <div class="row code-actions">
        <div class="method">
          <button v-for="(title, key) in languages" :key="key" :aria-pressed="key === language" @click="language = key">
            {{ key === 'body' && example.media==='multipart/form-data' ? 'metadata' : title }}
          </button>
        </div>
        <button class="link push" @click="copy(example[language])">
          <Check v-if="copied === example[language]" :size="15"/><Copy v-else :size="15"/>
          {{ copied === example[language] ? '已复制' : '复制示例' }}
        </button>
      </div>
      <pre class="snippet"><code>{{ example[language] }}</code></pre>
      <small>{{ guide.usage }}</small>
      <h3>响应与错误处理</h3>
      <p v-for="note in guide.response" :key="note">{{ note }}</p>
      <details v-if="guide.expected">
        <summary>样例预期输出 · output</summary>
        <pre>{{ guide.expected }}</pre>
      </details>
    </template>
    <p v-else-if="!error">正在生成调用文档…</p>
  </section>
</template>
