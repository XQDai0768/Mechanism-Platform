import { types, type Parameter } from './catalog'

export interface Field extends Parameter {
  key: string
  children: Field[]
}

export function fieldsFor(inputs: Parameter[], parent = ''): Field[] {
  const fields: Field[] = []
  for (const f of inputs) {
    const path = f.name.split('.')
    const key = path.pop()!
    if (path.join('.') === parent) {
      const children = f.type === 'object' ? fieldsFor(inputs, f.name) : []
      fields.push({ ...f, key, children })
    }
  }
  return fields
}

export function flatten(fields: Field[]): Field[] {
  return fields.flatMap(f => [f, ...flatten(f.children)])
}

type Values = Record<string, string | number>

export function fill(fields: Field[], data: Record<string, unknown>): Values {
  const values: Values = Object.create(null)
  for (const f of fields) {
    if (f.children.length) continue
    let value: unknown = data
    for (const key of f.name.split('.')) {
      value = (value as Record<string, unknown> | undefined)?.[key]
    }
    values[f.name] = value == null ? '' : typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
  }
  return values
}

function parse(f: Field, raw: string) {
  if (['string', 'image', 'file'].includes(f.type)) return raw
  if (f.type === 'boolean') return raw === 'true'
  if (f.type === 'integer' || f.type === 'number') {
    const value = Number(raw)
    if (!Number.isFinite(value) || (f.type === 'integer' && !Number.isSafeInteger(value)))
      throw new Error('请检查' + f.label + '的数值范围')
    return value
  }
  let value
  try { value = JSON.parse(raw) }
  catch { throw new Error(f.label + ' 的 JSON 格式有误，请检查引号和括号。') }
  if (!value || typeof value !== 'object' || Array.isArray(value) !== (f.type === 'array'))
    throw new Error(f.label + ' 需要一个 JSON ' + types[f.type])
  return value
}

export function collect(fields: Field[], values: Values): Record<string, unknown> {
  const data: Record<string, unknown> = Object.create(null)
  for (const f of fields) {
    if (f.children.length) {
      const group = collect(f.children, values)
      if (f.required || Object.keys(group).length) data[f.key] = group
    } else {
      const raw = String(values[f.name] ?? '')
      if (raw.trim()) data[f.key] = parse(f, raw)
    }
  }
  return data
}
