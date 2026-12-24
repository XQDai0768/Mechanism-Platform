<script setup lang="ts">
import { computed } from 'vue'
import { bindingLabel, type Card, type Run } from './catalog'
import RunFiles from './RunFiles.vue'

const props = defineProps<{ card: Card; run: Run; canForward?: boolean }>()
defineEmits<{ forward: [run: Run] }>()
const fields = computed(() => props.card.outputs.filter(f =>
  !['file', 'image'].includes(f.type) && Object.prototype.hasOwnProperty.call(props.run.output ?? {}, f.name)))
</script>

<template>
  <div class="result">
    <div class="row">
      <h3>{{ run.error ? '计算失败' : '计算结果' }}</h3>
      <small class="push">已保存 #{{ run.id }} · {{ run.elapsed_ms.toFixed(3) }} ms</small>
    </div>
    <div v-for="link in run.reuse" :key="bindingLabel(link)" class="binding">{{ bindingLabel(link) }}</div>
    <p v-if="run.error" class="error" role="alert">{{ run.error }}</p>
    <template v-if="run.output">
      <template v-for="field in fields" :key="field.name">
        <div v-if="typeof run.output[field.name] !== 'object'" class="metric">
          <span>{{ field.label }}</span>
          <strong v-if="typeof run.output[field.name] === 'number'">{{ run.output[field.name] }} {{ field.unit }}</strong>
          <small v-else>{{ run.output[field.name] }}</small>
        </div>
      </template>
      <RunFiles :card="card" :run="run" side="output"/>
      <button v-if="canForward && run.status === 'ok' && run.matches_expected !== false"
        type="button" class="link" @click="$emit('forward', run)">用于其他条目 →</button>
      <details :open="!run.files?.length && fields.every(f => typeof run.output?.[f.name] === 'object')">
        <summary>完整输出 JSON</summary><pre>{{ JSON.stringify(run.output, null, 2) }}</pre>
      </details>
    </template>
  </div>
</template>
