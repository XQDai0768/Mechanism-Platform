<script setup lang="ts">
import {computed, onBeforeUnmount, ref, watch} from 'vue'
import {Download} from 'lucide-vue-next'

const props = defineProps<{
  label:string
  value:unknown
  file?:{name:string; media:string; data:string; rows?:string[][]}
}>()
const url = ref('')
const text = ref('')
function release() {
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = text.value = ''
}
onBeforeUnmount(release)
watch(()=>props.file, file=>{
  release()
  if (!file) return
  const raw=atob(file.data)
  const bytes=new Uint8Array(raw.length)
  for(let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i)
  url.value=URL.createObjectURL(new Blob([bytes],{type:file.media}))
  if (file.media==='text/plain' || file.media==='application/json') {
    const preview=new TextDecoder().decode(bytes.subarray(0,32768))
    text.value=bytes.length>32768 ? preview+'…' : preview
  }
},{immediate:true})

const rows=computed(()=>{
  if(props.file) return props.file.rows
  const data=props.value
  if (!Array.isArray(data) || !data.length) return
  const sample=data.slice(0,20)
  if (sample.every(row=>row && typeof row==='object' && !Array.isArray(row))) {
    const keys=[...new Set(sample.flatMap(row=>Object.keys(row)))].slice(0,12)
    if (keys.length) return [keys,...sample.map(row=>keys.map(k=>Object.prototype.hasOwnProperty.call(row,k)?display(row[k]):'—'))]
  }
})
function display(value:unknown) {
  return typeof value==='string' ? value : JSON.stringify(value,null,2)
}
</script>

<template>
  <section class="preview">
    <div class="row">
      <h3>{{ label }}</h3>
      <small v-if="file">{{ file.name }}</small>
      <a v-if="file" class="push row" :href="url" :download="file.name"><Download :size="14"/>下载</a>
    </div>
    <a v-if="file?.media.startsWith('image/')" :href="url" target="_blank" rel="noopener">
      <img :src="url" :alt="label">
    </a>
    <iframe v-else-if="file?.media==='application/pdf'" :src="url" :title="label"/>
    <template v-else-if="rows">
      <div class="sheet">
        <div v-for="(row,i) in rows" :key="i">
          <span v-for="(cell,j) in row" :key="j">{{ cell }}</span>
        </div>
      </div>
      <small>{{ file?'CSV 预览，最多显示前 21 行、12 列':'共 '+(value as unknown[]).length+' 条，最多预览前 20 条、12 列' }}</small>
    </template>
    <pre v-else-if="text">{{ text }}</pre>
    <p v-else-if="file">未限定格式，可下载查看原文件。</p>
    <pre v-else>{{ display(value) }}</pre>
  </section>
</template>

<style scoped>
.preview { margin:12px 0; border:1px solid var(--line); border-radius:10px; padding:14px; overflow:auto; overflow-wrap:anywhere }
.preview>.row { margin-bottom:10px; flex-wrap:wrap }
.preview a { text-decoration:none; color:var(--blue) }
img { display:block; max-height:380px; max-width:100%; margin:auto; border-radius:6px }
iframe { width:100%; height:380px; border:0 }
.sheet { overflow:auto; max-height:300px; margin-bottom:8px }
.sheet>div { display:table-row }
.sheet span { display:table-cell; min-width:88px; max-width:260px; padding:7px 12px; border-bottom:1px solid var(--line); white-space:pre-wrap; font-size:13px }
.sheet>div:first-child span { background:#eef4ff; color:#214984; position:sticky; top:0; font-weight:600 }
pre { white-space:pre-wrap; max-height:280px; margin:0 }
</style>
