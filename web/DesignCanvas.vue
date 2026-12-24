<script setup lang="ts">
import {computed, onMounted, onUnmounted, ref, watch} from 'vue'
import {ArrowRightFromLine, ArrowRightToLine, Binary, Box, Fullscreen, Minimize, Maximize, Minus, Plus, X, AlertCircle} from 'lucide-vue-next'
import {types, versionLabel} from './catalog'
import {connections, type Point, type Design, type Library, type Block} from './design'

const props = defineProps<{design:Design; lib:Library; issues:Map<string,string[]>; selected:string; expanded:boolean}>()
const emit = defineEmits<{
  fullscreen:[]; select:[id:string]; connect:[from:string,to:string]; disconnect:[from:string,to:string]
  add:[key:string, at:Point]; change:[]; hint:[text:string]
}>()
const board = ref<HTMLElement>()
const offset = ref({x:0,y:0})
const scale = ref(1)
let automatic = true
const cursor = ref<Point>()
const linking = ref('')
const edge = ref('')
const blocks = computed(() => props.design.nodes)
const world = (p:Point) => ({x:(p.x-offset.value.x)/scale.value,y:(p.y-offset.value.y)/scale.value})
const screen = (p:Point) => ({x:p.x*scale.value+offset.value.x,y:p.y*scale.value+offset.value.y})
function at(e:MouseEvent) {
  const b = board.value!.getBoundingClientRect()
  return {x:e.clientX-b.left,y:e.clientY-b.top}
}
function center() {
  return {x:board.value!.clientWidth/2,y:board.value!.clientHeight/2}
}
function zoom(value:number, point=center()) {
  automatic=false
  const old = world(point)
  scale.value = Math.min(1.8,Math.max(.2,value))
  offset.value = {x:point.x-old.x*scale.value,y:point.y-old.y*scale.value}
}
function fit() {
  if (!board.value?.clientWidth || !board.value.clientHeight) return
  const mid = center()
  const xs = blocks.value.map(n=>n.x), ys=blocks.value.map(n=>n.y)
  const left = Math.min(...xs), top = Math.min(...ys)
  const w = Math.max(...xs)-left, h = Math.max(...ys)-top
  // Reserve the field panel's 36% before opening it, so selection never changes zoom.
  const available=board.value.parentElement!.clientHeight
  const height=available-Math.min(available*.36,346)
  scale.value = Math.max(.2,Math.min(1.15,(mid.x*2-24)/(w+190),(height-16)/(h+180)))
  offset.value = {x:mid.x-(left+w/2)*scale.value,y:mid.y-(top+h/2+30)*scale.value}
  automatic=true
}
function afterCopy() {
  board.value?.focus({preventScroll:true})
  resetSelection()
}
function resetSelection() {
  cancel()
  if (automatic) fit()
}
defineExpose({fit, afterCopy, resetSelection, center:()=>world(center()), keepView:()=>{automatic=false}})
// Only a workspace resize should trigger a fresh fit, not opening the inspector.
const resize = new ResizeObserver(fit)
onMounted(()=>resize.observe(board.value!.parentElement!))
onUnmounted(()=>resize.disconnect())
watch(()=>props.design,cancel)
watch(()=>props.selected, (id,previous)=>{
  if (!board.value?.clientWidth) return
  if (automatic && Boolean(id)!==Boolean(previous)) {
    const ys=blocks.value.map(n=>n.y)
    offset.value.y=center().y-((Math.min(...ys)+Math.max(...ys))/2+30)*scale.value
  }
  const node=blocks.value.find(n=>n.id===id)
  if (!node) return
  const {clientWidth:w,clientHeight:h}=board.value
  const {x,y}=screen(node)
  const padX=Math.min(98*scale.value,w/2)
  const padY=Math.min(64*scale.value,h/2)
  const bottom=Math.max(padY,h-125*scale.value)
  offset.value.x+=Math.max(padX,Math.min(x,w-padX))-x
  offset.value.y+=Math.max(padY,Math.min(y,bottom))-y
},{flush:'post'})

function kind(n:Block) {
  return n.key ? props.lib.get(n.key)?.kind === '模型' ? 'model-block':'algorithm' : n.id+'-block'
}
function title(n:Block) {
  return n.key ? props.lib.get(n.key)?.name ?? n.key : n.id==='input'?'用户输入':'最终输出'
}
// Node faces and SVG paths share the same center, width and board coordinates.
function width(n:Block) {
  return !n.key ? 78 : kind(n)==='model-block' ? 112 : 108
}
function position(n:Block) {
  const {x,y}=screen(n)
  return {left:x+'px',top:y+'px',width:width(n)+'px',transform:'translate(-50%,-50%) scale('+scale.value+')'}
}
function port(n:Block,side:number) {
  return screen({x:n.x+side*width(n)/2,y:n.y})
}
function path(a:Point,b:Point) {
  const bend = Math.max(50*scale.value,Math.abs(b.x-a.x)*.5)
  return 'M '+a.x+' '+a.y+' C '+(a.x+bend)+' '+a.y+' '+(b.x-bend)+' '+b.y+' '+b.x+' '+b.y
}
const mappings=computed(()=>connections(props.design,props.lib))
const links = computed(()=>{
  const index=new Map(blocks.value.map(n=>[n.id,n]))
  return mappings.value.map(link=>{
    const a=port(index.get(link.from)!,1), b=port(index.get(link.to)!,-1)
    const x=(a.x+b.x)/2, y=(a.y+b.y)/2
    return {...link,d:path(a,b),x,y}
  })
})
const picked=computed(()=>links.value.find(l=>l.id===edge.value))
watch(picked,link=>{ if (!link) edge.value='' })
function selectLink(id:string) {
  const toggle=edge.value!==id
  cancel()
  if (toggle) edge.value=id
  board.value?.focus({preventScroll:true})
}
function editMapping(to:string) {
  cancel()
  emit('select',to)
}
const draft = computed(()=>{
  const node = blocks.value.find(n=>n.id===linking.value)
  return node && cursor.value ? path(port(node,1),cursor.value) : ''
})
let drag: {mode:'pan'|'move'|'wire'; start:Point; initial:Point; node?:Block; moved:boolean}|undefined
function cancel() {
  drag=undefined
  cursor.value=undefined
  linking.value=edge.value=''
}
function begin(e:PointerEvent, mode:'pan'|'move'|'wire', node?:Block) {
  if (e.button!==0 || !e.isPrimary) return
  e.preventDefault()
  board.value?.focus({preventScroll:true})
  if (linking.value && mode==='move' && node) {
    emit('connect',linking.value,node.id)
    cancel()
    return
  }
  cancel()
  if (mode==='wire' && node) linking.value=node.id
  drag={mode,node,start:at(e),initial:{...(node??offset.value)},moved:false}
  board.value!.setPointerCapture(e.pointerId)
}
function move(e:PointerEvent) {
  if (!drag) return
  if (!(e.buttons & 1)) return cancel()
  const p=at(e), dx=p.x-drag.start.x, dy=p.y-drag.start.y
  if (!drag.moved && Math.hypot(dx,dy)<4) return
  if (!drag.moved && drag.mode==='move') emit('change')
  if (drag.mode!=='wire') automatic=false
  drag.moved=true
  if (drag.mode==='pan') offset.value={x:drag.initial.x+dx,y:drag.initial.y+dy}
  else if (drag.mode==='wire') cursor.value=p
  else Object.assign(drag.node!,{x:drag.initial.x+dx/scale.value,y:drag.initial.y+dy/scale.value})
}
function end(e:PointerEvent) {
  if (!drag) return
  const {mode,moved,node}=drag
  drag=undefined
  if (mode==='wire') {
    if (!moved) return emit('hint','点击目标节点完成连接，按 Esc 取消')
    const to=document.elementFromPoint(e.clientX,e.clientY)?.closest<HTMLElement>('[data-node]')?.dataset.node
    if (to) emit('connect',linking.value,to)
    else emit('hint','请将连线拖到目标节点上')
    cancel()
  } else if (!moved) emit('select',node?.id??'')
}
function drop(e:DragEvent) {
  cancel()
  const key=e.dataTransfer?.getData('application/x-mechanism')
  if (key && props.lib.has(key)) emit('add',key,world(at(e)))
}
function keydown(e:KeyboardEvent) {
  if (e.key==='Escape' && (edge.value || linking.value)) {
    e.stopPropagation()
    cancel()
  }
  if (e.key==='Delete' && edge.value) {
    const link=links.value.find(l=>l.id===edge.value)
    if (link) emit('disconnect',link.from,link.to)
    e.stopPropagation()
    cancel()
  }
}
</script>

<template>
  <div class="board" ref="board" tabindex="0" aria-label="算法设计画布" :class="{wiring:linking}"
    :style="{backgroundPosition:offset.x+'px '+offset.y+'px'}"
    @pointerdown="begin($event,'pan')" @pointermove="move" @pointerup="end" @pointercancel="cancel" @lostpointercapture="drag && cancel()"
    @wheel.prevent="zoom(scale*Math.exp(-$event.deltaY*.001),at($event))" @dragover.prevent @drop.prevent="drop"
    @keydown="keydown">
    <svg class="wires" width="100%" height="100%">
      <defs><marker id="arrow" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="12" refX="15" refY="6" orient="auto"><path d="M0 0 L12 6 L0 12Z" fill="#809ac2"/></marker></defs>
      <g v-for="l in links" :key="l.id" :class="{picked:edge===l.id,active:selected===l.from||selected===l.to}"
        @pointerdown.stop.prevent="selectLink(l.id)">
        <path class="hit" :d="l.d"/><path class="line" :d="l.d" marker-end="url(#arrow)"/>
        <title>查看字段映射或断开连线</title>
      </g>
      <path v-if="draft" class="line draft" :d="draft"/>
    </svg>
    <template v-if="!linking && scale>=.55">
      <button v-for="l in links" :key="l.id" class="wire-label" :class="{attention:l.warning,picked:edge===l.id}"
        :style="{left:l.x+'px',top:l.y+'px'}" :aria-pressed="edge===l.id"
        :title="l.from+' → '+l.to+' · 点击查看字段映射'" @pointerdown.stop @click="selectLink(l.id)">
        {{ l.rows.length?l.rows.length+' 个字段':'待映射' }}
      </button>
    </template>
    <div v-for="n in blocks" :key="n.id" class="block" :data-node="n.id"
      :class="[kind(n),{selected:selected===n.id,invalid:issues.has(n.id),start:linking===n.id}]"
      :style="position(n)" @pointerdown.stop="begin($event,'move',n)">
      <button class="shape" :title="issues.get(n.id)?.join('\n') || title(n)" :aria-label="title(n)"
        @click="!$event.detail && emit('select',n.id)">
        <span class="face"></span>
        <component :is="n.id==='input'?ArrowRightFromLine:n.id==='output'?ArrowRightToLine:kind(n)==='model-block'?Box:Binary" :size="27"/>
      </button>
      <span v-if="n.id!=='input'" class="port in" title="输入端"></span>
      <button v-if="n.id!=='output'" class="port out" :aria-label="title(n)+' 输出端'" title="拖到目标节点，或点击后选择目标"
        @pointerdown.stop="begin($event,'wire',n)" @click="!$event.detail && (linking=n.id)"></button>
      <span v-if="issues.has(n.id)" class="warn" :title="issues.get(n.id)?.join('\n')">
        <AlertCircle :size="17"/>{{ issues.get(n.id)?.length }}
      </span>
      <div class="caption">
        <strong :title="title(n)">{{ title(n) }}</strong>
        <small v-if="n.key">{{ n.id }} · {{ lib.get(n.key)?.kind }} {{ versionLabel(lib.get(n.key)?.version) }}</small>
        <small v-else>{{ n.id==='input'?design.inputs.length:design.outputs.length }} 个字段</small>
      </div>
    </div>
    <section v-if="picked" class="link-info" :class="{right:picked.x<(board?.clientWidth??0)/2}" aria-label="连线字段" @pointerdown.stop @wheel.stop>
      <div class="row">
        <strong>字段映射 · {{ picked.rows.length }}</strong>
        <button class="icon push" title="关闭连线详情" @click="cancel"><X :size="16"/></button>
      </div>
      <div class="pair direction">
        <b>{{ picked.from==='input'?'用户输入':picked.from }}</b><span>→</span>
        <b>{{ picked.to==='output'?'最终输出':picked.to }}</b>
      </div>
      <div class="bindings">
        <p v-if="!picked.rows.length">尚未映射字段，请在目标节点选择输入来源。</p>
        <div v-for="r in picked.rows" :key="r.path+'>'+r.name" class="pair">
          <div>{{ r.source?.label||r.nameFrom }}<small>{{ r.nameFrom }}</small></div>
          <span>→</span>
          <div>{{ r.label||r.name||'未填写标识' }}<small v-if="r.label">{{ r.name }}</small></div>
          <small v-if="r.reason" class="problem">{{ r.reason }}</small>
          <small v-else-if="r.source" class="datatype">{{ r.source.format || types[r.source.type] }} {{ r.source.unit }}</small>
        </div>
      </div>
      <div class="row">
        <button class="link problem" @click="emit('disconnect',picked.from,picked.to);cancel()">断开连线</button>
        <button class="link push" @click="editMapping(picked.to)">编辑映射</button>
      </div>
    </section>
    <div v-if="blocks.length===2" class="empty-tip">从左侧拖入算法或模型，连接节点右侧的圆点</div>
    <div v-if="!selected && !picked" class="tips">点击节点或连线查看字段 · 从右侧圆点拖出连线 · 滚轮缩放</div>
    <div class="scale-tools" @pointerdown.stop>
      <button title="缩小" @click="zoom(scale/1.2)"><Minus :size="15"/></button>
      <button title="恢复 100%" @click="zoom(1)">{{ Math.round(scale*100) }}%</button>
      <button title="放大" @click="zoom(scale*1.2)"><Plus :size="15"/></button>
      <button title="适应画布" @click="fit"><Maximize :size="15"/></button>
      <button :title="expanded?'退出全屏 (Esc)':'画布全屏'" :aria-pressed="expanded" @click="emit('fullscreen')">
        <component :is="expanded?Minimize:Fullscreen" :size="16"/>{{ expanded?'退出':'全屏' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.board { flex:1; position:relative; min-height:0; overflow:hidden; overflow:clip; background:radial-gradient(#d7dfeb 1px,transparent 1px) #f7f9fd; background-size:20px 20px; touch-action:none; user-select:none; cursor:grab; outline:none }
.board:active { cursor:grabbing }
.wires { position:absolute; top:0; left:0; pointer-events:none; overflow:hidden }
.line,.hit { fill:none; stroke:#90a8cc; stroke-width:2 }
.hit { pointer-events:stroke; stroke:transparent; stroke-width:12; cursor:pointer }
.line { pointer-events:none }
.active .line, .picked .line, g:hover .line, .draft { stroke:#366bee; stroke-width:2.6 }
.draft { stroke-dasharray:6 4 }
.block { --tone:#3066de; --pale:#edf4ff; position:absolute; display:grid; place-items:center; height:106px; cursor:grab }
.block.model-block { --tone:#8051d5; --pale:#f3edff }
.block.input-block,.block.output-block { --tone:#05846e; --pale:#e2f8f2 }
.block.output-block { --tone:#d97814; --pale:#fff3df }
.shape { position:relative; width:100%; height:76px; border:0; color:var(--tone); padding:0; background:none; cursor:inherit }
.shape:hover:not(:disabled) { background:none; color:var(--tone) }
.face { position:absolute; width:76px; height:76px; background:linear-gradient(160deg,white,var(--pale)); border:2px solid var(--tone); border-radius:50%; box-shadow:0 4px 10px #16336410,inset 0 0 0 4px #ffffffa6 }
.shape svg { z-index:1 }
.algorithm .face { width:80px; height:80px; transform:rotate(45deg); border-radius:14px }
.model-block .face { width:112px; border-radius:14px }
.selected .face,.start .face,.block:hover .face { outline:5px solid #3066de20; outline:5px solid color-mix(in srgb,var(--tone) 13%,transparent); box-shadow:0 6px 14px #1d4bbf22 }
.invalid .face { border-color:#df5760 }
.port { position:absolute; top:50%; transform:translate(-50%,-50%); border-radius:50%; padding:0; min-height:0 }
.port { z-index:2; width:13px; height:13px; border:2px solid var(--tone); background:white }
.in { left:0 }
.out { left:100%; background:var(--tone); border-color:white; box-shadow:0 0 0 1px var(--tone); cursor:crosshair }
.out::after { content:''; position:absolute; inset:-5px }
.port.out:hover,.wiring .in { background:var(--tone); border-color:white; transform:translate(-50%,-50%) scale(1.35) }
.wiring .block { cursor:crosshair }
.warn { position:absolute; top:0; right:-6px; border-radius:20px; padding:3px 7px; background:#d9444f; color:white; display:flex; gap:3px; font-size:12px; font-weight:600 }
.caption { width:182px; text-align:center; position:absolute; top:109px; line-height:1.55; overflow-wrap:anywhere; text-wrap:balance }
.caption strong { display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; font-size:14px; font-weight:600 }
.caption small { color:#6b7e98 }
.wire-label { position:absolute; transform:translate(-50%,-50%); font-size:11px; min-height:21px; padding:1px 7px; border-radius:12px; color:#45658c; border-color:#c4d4eb }
.wire-label.attention { background:#fff6ef; color:#ae5114; border-color:#f2c49b }
.wire-label.picked { background:var(--blue); color:white }
.link-info { position:absolute; top:12px; left:14px; z-index:3; width:min(330px,calc(100% - 28px)); max-height:calc(100% - 24px); background:white; border:1px solid #d2def1; border-radius:12px; box-shadow:0 8px 25px #243e651c; padding:8px 14px 2px; cursor:auto; display:flex; flex-direction:column; font-size:13px; touch-action:pan-y; user-select:text }
.link-info.right { left:auto; right:14px; top:58px; max-height:calc(100% - 70px) }
.bindings { overflow:auto; overscroll-behavior:contain; border-bottom:1px solid var(--line) }
.bindings p { padding:9px 0 }
.pair { display:grid; grid-template-columns:minmax(0,1fr) 20px minmax(0,1fr); gap:3px 7px; padding:8px 0; align-items:center; overflow-wrap:anywhere; border-top:1px solid var(--line) }
.pair small { display:block; font-size:11px }
.pair span,.direction { color:#3765b3 }
.direction { border:0 }
.problem { color:#bd3b45 }
.pair>small { grid-column:1/-1 }
.tips { position:absolute; left:20px; bottom:24px; font-size:12px; color:#647994; pointer-events:none }
@media(max-width:900px) { .tips { display:none } }
.scale-tools { position:absolute; top:12px; right:14px; display:flex; padding:3px; background:white; border:1px solid var(--line); border-radius:10px; box-shadow:0 4px 12px #1832520d }
.scale-tools button:last-child { gap:5px; color:var(--blue); border-left:1px solid var(--line); border-radius:0 6px 6px 0 }
.scale-tools button { min-height:30px; border:none; padding:0 9px }
.empty-tip { position:absolute; left:50%; top:50%; transform:translate(-50%,-50%); width:42%; text-align:center; color:var(--muted); font-size:13px; pointer-events:none }
</style>
