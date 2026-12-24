<script setup lang="ts">
import { computed } from 'vue'
import { fileUrl, type Card, type Run, type RunFile } from './catalog'

const props = defineProps<{ card: Card; run: Pick<Run, 'id' | 'files'>; side: RunFile['side'] }>()
const files = computed(() => {
  const fields = props.side === 'input' ? props.card.inputs : props.card.outputs
  return props.run.files?.filter(f => f.side === props.side).map(f => ({
    ...f, url: fileUrl(props.card, props.run.id, f),
    label: fields.find(field => field.name === f.field)?.label ?? f.field,
  }))
})
</script>

<template>
  <div v-for="file in files" :key="file.field" class="attachment">
    <a v-if="file.media.startsWith('image/')" :href="file.url" target="_blank" rel="noopener" title="查看原图">
      <img :src="file.url" :alt="file.label" loading="lazy">
    </a>
    <div class="row">
      <span>{{ file.label }} · {{ file.name }}</span>
      <small>{{ Math.ceil(file.size / 1024) }} KiB</small>
      <a class="push" :href="file.url + '?download=true'" download :aria-label="'下载' + file.label">下载</a>
    </div>
  </div>
</template>
