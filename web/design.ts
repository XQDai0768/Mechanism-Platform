import {api, isAttachment, keyOf, types, type Card, type Parameter} from './catalog.ts'

export interface Point {x: number; y: number}
export interface Block extends Point {
  id: string
  key: string
  parents: string[]
  mapping: Record<string, string>
}
export type Input = Parameter & {value: string}
export interface Design {
  base?: string
  scope: string
  name: string
  source: string
  nodes: Block[]
  inputs: Input[]
  outputs: {path: string; alias: string}[]
}
export interface Trial {
  workflow: {name: string; nodes: {id: string; algorithm: string; inputs: Record<string,string>}[]; outputs: Record<string,string>}
  source: string
  data: Record<string,unknown>
}
export interface Draft {id:string; revision:string; name:string; owner:string; updated:string}
export interface Published {
  card: Card
  workflow: Trial['workflow']
  cards: Record<string,Card>
  positions: Record<string,Point>
}
export function reopen({card,workflow,positions}:Published) {
  const d = emptyDesign()
  const sample = card.sample
  d.name = card.name
  d.scope = card.scope
  d.base = keyOf(card)
  d.source = sample?.source??''
  d.inputs = card.inputs.map(field=>{
    const v=isAttachment(field)||!sample?'':sample.data[field.name]
    return {...field,value:typeof v==='string'?v:JSON.stringify(v,null,2)}
  })
  for (const spec of workflow.nodes) {
    const parents = [...new Set(Object.values(spec.inputs).map(origin))]
    d.nodes.push({...block(spec.id,spec.algorithm,0,0),parents,mapping:spec.inputs})
  }
  arrange(d)
  for (const n of d.nodes) Object.assign(n,positions[n.id])
  d.outputs = Object.entries(workflow.outputs).map(([alias,path])=>({alias,path}))
  return d
}
export type Library = Map<string,Card>
export const identifier = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/
const block = (id:string, key:string, x:number, y:number): Block => ({id,key,x,y,parents:[],mapping:{}})

export function emptyDesign(): Design {
  return {name:'未命名算法', scope:'', source:'', nodes:[block('input','',0,0),block('output','',820,0)], inputs:[], outputs:[]}
}
export function addBlock(d: Design, card: Card, at:Point) {
  const node = block(nextId(d),keyOf(card),at.x,at.y)
  d.nodes.push(node)
  return node
}
function nextId(d:Design) {
  const ids = new Set(d.nodes.map(n=>n.id))
  let i=1
  while (ids.has('N'+i)) i++
  return 'N'+i
}
export function duplicateBlock(d:Design, node:Block) {
  if (!node.key || d.nodes.length>=66) return
  // Keep incoming bindings independent. Never reroute existing consumers.
  const copy = {...node, id:nextId(d), parents:[...node.parents], mapping:{...node.mapping}}
  do { copy.y+=205 } while (d.nodes.some(n=>Math.abs(n.x-copy.x)<170 && Math.abs(n.y-copy.y)<185))
  d.nodes.push(copy)
  return copy
}

export function fields(node:Block, lib:Library) {
  return lib.get(node.key)?.inputs.filter(p => !p.name.includes('.')) ?? []
}
export function sources(d:Design, lib:Library) {
  return d.nodes.flatMap(n => {
    const outputs = n.id === 'input' ? d.inputs : lib.get(n.key)?.outputs ?? []
    return outputs.map(field => ({id:n.id, path:n.id+'.'+field.name, field}))
  })
}
export type Source = ReturnType<typeof sources>[number]
export const origin = (path:string) => path.split('.')[0]
export function mismatch(from:Parameter, to:Parameter) {
  if (from.type !== to.type && !(from.type === 'integer' && to.type === 'number'))
    return '类型不符（'+types[from.type]+' → '+types[to.type]+'）'
  if (to.format && from.format !== to.format) return '格式不符（'+(from.format || '未限定')+' → '+to.format+'）'
  if (from.unit && to.unit && from.unit !== to.unit) return '单位不符（'+from.unit+' → '+to.unit+'）'
  if (!from.required && to.required) return '可选输出不能保证提供必需值'
  return ''
}
export function resolve(node:Block, field:Parameter, all:Source[]) {
  const possible = all.filter(s => node.parents.includes(s.id))
  const manual = node.mapping[field.name]
  const same = possible.filter(s => s.field.name === field.name)
  const matches = same.filter(s => !mismatch(s.field, field))
  const chosen = manual ? possible.find(s => s.path === manual) : matches.length === 1 ? matches[0] : undefined
  let reason = ''
  if (!chosen) {
    if (manual) reason = '原来源已失效'
    else if (matches.length > 1) reason = '有多个同名来源，请指定'
    else if (same.length && field.required) reason = mismatch(same[0].field,field)
    else if (field.required) reason = '缺少必需输入'
  } else reason = mismatch(chosen.field,field)
  return {path:chosen?.path ?? '', reason, manual:!!manual, ambiguous:!manual && matches.length>1}
}

// Derive link labels from the same mappings that compile the workflow.
export function connections(d:Design, lib:Library) {
  const all = sources(d,lib)
  const byPath = new Map(all.map(s=>[s.path,s.field]))
  return d.nodes.flatMap(node=>{
    const final = node.id==='output'
    const parents = final ? [...new Set(d.outputs.map(o=>origin(o.path)))] : node.parents
    const mappings = final
      ? d.outputs.map(o=>({path:o.path, name:o.alias, label:'', reason:byPath.has(o.path)?'':'来源不可用'}))
      : fields(node,lib).map(f=>({...resolve(node,f,all),name:f.name,label:f.label}))
    return parents.map(from=>{
      const rows = mappings.filter(m=>origin(m.path)===from).map(m=>({
        ...m, source:byPath.get(m.path), nameFrom:m.path.slice(from.length+1),
      }))
      return {id:from+'>'+node.id, from, to:node.id, rows, warning:!rows.length || rows.some(r=>r.reason)}
    })
  })
}

export function ancestors(d:Design, id:string) {
  const seen = new Set<string>()
  const visit = (key:string) => {
    if (seen.has(key)) return
    seen.add(key)
    const parents = key === 'output' ? d.outputs.map(o => origin(o.path)) : d.nodes.find(n => n.id === key)?.parents
    parents?.forEach(visit)
  }
  visit(id)
  return seen
}
export function disconnect(d:Design, from:string, to:string) {
  if (to === 'output') d.outputs = d.outputs.filter(o => origin(o.path) !== from)
  const target = d.nodes.find(n => n.id === to)!
  target.parents = target.parents.filter(id => id !== from)
  for (const [name,path] of Object.entries(target.mapping)) {
    if (origin(path) === from) delete target.mapping[name]
  }
}
export function removeBlock(d:Design,id:string) {
  if (id === 'input' || id === 'output') return
  d.nodes = d.nodes.filter(n => n.id !== id)
  for (const n of d.nodes) disconnect(d,id,n.id)
}
function unique(base:string, names:string[]) {
  let name = base.slice(0,80)
  for (let i=2; names.includes(name); i++) name = base.slice(0,75)+'_'+i
  return name
}
export function selectOutput(d:Design, src:Source, on:boolean) {
  d.outputs = d.outputs.filter(o => o.path !== src.path)
  if (on) d.outputs.push({path:src.path, alias:unique(src.field.name.replaceAll('.','_'),d.outputs.map(o => o.alias))})
}
export function connect(d:Design, lib:Library, from:string, to:string) {
  if (from === to) return '节点不能连接自身'
  if (from === 'output' || to === 'input') return '请从右侧输出端连接到左侧输入端'
  if (ancestors(d,from).has(to)) return '这条连线会形成循环依赖'
  const target = d.nodes.find(n => n.id === to)!
  if (to === 'output') {
    const list = sources(d,lib).filter(s => s.id === from)
    if (!list.length) return '请先添加输入字段'
    for (const src of list) if (!d.outputs.some(o => o.path === src.path)) selectOutput(d,src,true)
  } else if (!target.parents.includes(from)) target.parents.push(from)
  return ''
}

export function complete(d:Design, node:Block, field:Parameter) {
  let input = d.inputs.find(f => f.name === field.name && !mismatch(f,field))
  if (!input) {
    input = {...field, required:true, name:unique(field.name,d.inputs.map(f => f.name)),value:''}
    d.inputs.push(input)
  }
  if (!node.parents.includes('input')) node.parents.push('input')
  node.mapping[field.name] = 'input.'+input.name
  return input
}
// Batch completion leaves explicit mappings and ambiguous sources for the user to review.
export function missingInputs(d:Design,lib:Library) {
  const all = sources(d,lib)
  return d.nodes.flatMap(node => fields(node,lib).filter(field => {
    const match = resolve(node,field,all)
    return field.required && !match.path && !match.manual && !match.ambiguous
  }).map(field=>({node,field})))
}
export function updateInput(d:Design, index:number, next?:Input, lib?:Library) {
  const old = 'input.'+d.inputs[index].name
  const all = lib && next && next.name!==d.inputs[index].name ? sources(d,lib) : []
  for (const n of d.nodes) {
    // Keep a previously automatic binding when the external field is renamed.
    if (lib && all.length) {
      const field = fields(n,lib).find(f=>f.name===d.inputs[index].name)
      if (field && resolve(n,field,all).path===old) n.mapping[field.name]=old
    }
    for (const [key,path] of Object.entries(n.mapping)) {
      if (path !== old) continue
      if (next) n.mapping[key] = 'input.'+next.name
      else delete n.mapping[key]
    }
  }
  d.inputs.splice(index,1,...(next ? [next] : []))
  if (!next) d.outputs = d.outputs.filter(o => o.path !== old)
  else for (const o of d.outputs) if (o.path === old) o.path = 'input.'+next.name
}

export function inputValue(field:Input):unknown {
  const raw = field.value.trim()
  if (!raw) throw Error('未填写测试值')
  if (field.type === 'string') return field.value
  if (isAttachment(field)) return raw
  let v
  try { v = JSON.parse(raw) } catch { throw Error('请填写有效的'+types[field.type]) }
  if (typeof v === 'number' && Number.isFinite(v) &&
     (field.type === 'number' || (field.type === 'integer' && Number.isInteger(v)))) {
    if (field.minimum != null && v < field.minimum) throw Error('不能小于 '+field.minimum)
    if (field.maximum != null && v > field.maximum) throw Error('不能大于 '+field.maximum)
    return v
  }
  if (field.type === 'boolean' && typeof v === 'boolean') return v
  if (field.type === 'array' && Array.isArray(v)) return v
  if (field.type === 'object' && v && typeof v === 'object' && !Array.isArray(v)) return v
  throw Error('需要'+types[field.type]+'类型')
}
export function inputProblem(f:Input) {
  try { inputValue(f); return '' } catch (e) { return (e as Error).message }
}
export function inspect(d:Design,lib:Library) {
  const all = sources(d,lib)
  const used = ancestors(d,'output')
  const issues = new Map<string,string[]>()
  for (const node of d.nodes) {
    const problems:string[] = []
    if (node.id === 'input') {
      if (!d.source.trim() && d.nodes.length>2) problems.push('请填写测试数据来源')
      for (const f of d.inputs) {
        const reason = inputProblem(f)
        if (reason) problems.push(f.label+' · '+reason)
      }
    } else if (node.id === 'output') {
      if (!d.outputs.length) problems.push('请勾选要保留的输出字段')
      if (d.nodes.length === 2) problems.push('请先添加算法或模型')
      for (const o of d.outputs) {
        if (!all.some(s => s.path === o.path)) problems.push(o.path+' 来源不可用')
        if (!identifier.test(o.alias)) problems.push('输出标识应以字母或数字开头，仅含字母、数字、下划线或短横线')
      }
      if (new Set(d.outputs.map(o => o.alias)).size !== d.outputs.length) problems.push('输出标识不能重复')
    } else {
      const card = lib.get(node.key)
      if (!card) problems.push('版本已停用、删除或不可用')
      else if ([...card.inputs,...card.outputs].some(f => isAttachment(f) && f.name.includes('.'))) problems.push('组合文件须为顶层字段')
      const bound = new Set<string>()
      for (const field of fields(node,lib)) {
        const {path,reason} = resolve(node,field,all)
        if (reason) problems.push(field.label+' · '+reason)
        if (path) bound.add(origin(path))
      }
      for (const id of node.parents) if (!bound.has(id)) problems.push((id==='input'?'用户输入':id)+' 的连线尚未映射字段')
      if (!used.has(node.id)) problems.push('尚未连接到最终输出')
    }
    if (problems.length) issues.set(node.id,problems)
  }
  return issues
}

export function toTrial(d:Design,lib:Library):Trial {
  const all = sources(d,lib)
  const nodes = d.nodes.filter(n => n.key).map(n => {
    const inputs = fields(n,lib).map(f => [f.name,resolve(n,f,all).path]).filter(pair => pair[1])
    return {id:n.id,algorithm:n.key,inputs:Object.fromEntries(inputs)}
  })
  return {
    workflow:{name:d.name.trim(),nodes,outputs:Object.fromEntries(d.outputs.map(o=>[o.alias,o.path]))},
    source:d.source.trim(), data:Object.fromEntries(d.inputs.filter(f=>!isAttachment(f)).map(f => [f.name,inputValue(f)])),
  }
}

export function inputFields(d: Design) {
  return d.inputs.map(({value, ...field}) => field)
}

export function workflowRequest(action: 'validate'|'run'|'publish', query: string, trial: Trial,
                                design: Design, uploads: Map<string, File>, metadata?: object) {
  const path = '/api/workflows/' + action
  const attachments = design.inputs.filter(isAttachment)
  const body = {trial, inputs: inputFields(design), ...metadata}
  if (!attachments.length) return api(path+query, 'POST', metadata ? body : trial)
  const form = new FormData()
  form.append('metadata', JSON.stringify(body))
  for (const f of attachments) {
    const file = uploads.get(f.value)
    if (!file) throw Error('请重新选择文件 · ' + f.label)
    form.append('input:'+f.name, file)
  }
  return api(path+'/files'+query, 'POST', form)
}

export function arrange(d:Design) {
  const depth = new Map([['input',0]])
  function level(id:string):number {
    if (!depth.has(id)) {
      const parents = d.nodes.find(n=>n.id===id)!.parents
      depth.set(id,1+Math.max(0,...parents.map(level)))
    }
    return depth.get(id)!
  }
  const groups:Block[][] = []
  for (const n of d.nodes.filter(n=>n.key)) (groups[level(n.id)] ??= []).push(n)
  groups.forEach((layer,i) => layer.forEach((n,j) => {
    n.x = 210*i
    n.y = (j-(layer.length-1)/2)*210
  }))
  Object.assign(d.nodes[0],{x:0,y:0})
  Object.assign(d.nodes[1],{x:210*Math.max(groups.length,3),y:0})
}
