export const kinds = ['算法', '模型'] as const
export type Kind = typeof kinds[number]
export const categories = ['训练', '推理', '识别', '匹配', '分析', '其他'] as const

export function versionLabel(version = '') {
  return /^v/i.test(version) ? version : 'v' + version
}

export const types = {
  number: '数值', integer: '整数', boolean: '布尔值',
  string: '字符串', object: '对象', array: '数组',
  image: '图片', file: '文件',
}

export const dependencyStatus = {
  ok: '依赖符合', failed: '依赖异常', manual: '依赖待确认', unknown: '未声明依赖',
}

export const formats = {
  image: {PNG: '.png', JPEG: '.jpg,.jpeg', WEBP: '.webp'},
  file: {PDF: '.pdf', CSV: '.csv', TXT: '.txt', JSON: '.json'},
}

export function isAttachment(field: Parameter) {
  return field.type === 'image' || field.type === 'file'
}

export function fileFormats(field: Parameter): Record<string, string> {
  return field.type === 'image' || field.type === 'file' ? formats[field.type] : {}
}

export function acceptFiles(field: Parameter) {
  const choices = fileFormats(field)
  return field.format ? choices[field.format] : field.type === 'image' ? Object.values(choices).join(',') : undefined
}

export function fileProblem(field: Parameter, file: File) {
  if (!file.size || file.size > 16 * 1024 * 1024) return '请选择非空文件，单个文件最大 16 MiB。'
  const accept = acceptFiles(field)
  if (accept && !accept.split(',').some(ext => file.name.toLowerCase().endsWith(ext)))
    return field.label + ' 需要 ' + (field.format || 'PNG / JPEG / WEBP') + ' 格式文件'
  return ''
}

export interface Parameter {
  name: string
  label: string
  type: keyof typeof types
  format?: string
  unit: string
  required: boolean
  description: string
  minimum?: number
  maximum?: number
}

export interface Card {
  id: string
  version: string
  name: string
  kind: Kind
  type?: string
  applications: string[]
  scope: string
  reference: string
  tags?: string[]
  documentation_url?: string
  inputs: Parameter[]
  outputs: Parameter[]
  sample?: { source: string; data: Record<string, unknown>; expected?: object; dataset?: object }
  dependencies?: string
  upstream_version?: string
  source_sha256?: string
  python_file?: string
  package?: boolean
  composite?: boolean
}

export interface User {
  username: string
  nickname: string
  admin: boolean
  can_upload?: boolean
}

export interface Entry {
  owner: {username: string | null; nickname: string}
  can_manage: boolean
  card: Card
  archived?: boolean
  bound: boolean
  disabled: boolean
  deleted: boolean
  executable: boolean
  revision: string
  updated: string
}

export interface RunFile {
  side: 'input' | 'output'
  field: string
  name: string
  media: string
  size: number
}

export interface Binding {
  model_key: string
  run_id: number
  output: string
  input: string
  merge_by?: string
  row?: number
}

export function bindingLabel(link: Binding) {
  const target = link.row ? link.input + ' 第 ' + link.row + ' 行 · ' + link.output : link.input
  const merge = link.merge_by ? '（按 ' + link.merge_by + ' 合并）' : ''
  return `${link.model_key} #${link.run_id} · ${link.output} → ${target}${merge}`
}

export interface Transfer {
  target: string
  binding: Binding
  value?: unknown
  file?: { name: string; media: string }
  synthetic: boolean
  useSample: boolean
}

export interface Run {
  actor?: string
  reuse?: Binding[]
  id: number
  files?: RunFile[]
  created: string
  source: string
  data: Record<string, unknown>
  status: 'ok' | 'error'
  elapsed_ms: number
  output: Record<string, unknown> | null
  error: string | null
  matches_expected: boolean | null
}

export type Mode = 'create' | 'edit' | 'version' | 'update'
export type Action = 'enable' | 'disable' | 'delete' | 'restore'
export function statusOf(entry: Entry) {
  if (entry.deleted) return '已删除'
  if (entry.disabled) return '已停用'
  return entry.executable ? '可执行' : '仅登记'
}
export const keyOf = (card: Card) => card.id + '@' + card.version
export const fileUrl = (card: Card, id: number, file: RunFile) =>
  '/api/models/' + keyOf(card) + '/runs/' + id + '/files/' + file.side + '/' + file.field

export async function request(path = '', method = 'GET', body?: unknown) {
  return api('/api/models' + path, method, body)
}

export async function api(path: string, method = 'GET', body?: unknown) {
  const response = await fetch(path, {
    method,
    headers: body instanceof FormData ? {} : { 'Content-Type': 'application/json' },
    body: body instanceof FormData ? body : JSON.stringify(body),
  })
  if (response.status === 401 && (path.startsWith('/api/admin/') || path === '/api/auth/access' || path.startsWith('/api/models') || path.startsWith('/api/workflows') || path.startsWith('/api/designs') || path === '/api/auth/users' || path === '/api/auth/nickname')) {
    window.dispatchEvent(new Event('session-expired'))
  }
  const result = await response.json()
  if (response.status === 401 && path === '/api/auth/me') return undefined
  if (!response.ok) throw new Error(result.detail || '请求失败')
  return result
}

export function message(error: unknown) {
  return error instanceof TypeError ? '无法连接机理库，请检查服务状态和网络连接。' : String(error).replace(/^Error: /, '')
}
