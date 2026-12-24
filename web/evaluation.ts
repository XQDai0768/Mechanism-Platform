export interface Case {
  id: string
  data: Record<string, unknown>
  files?: Record<string, string>
  expected: unknown
}

export interface Dataset {
  source: string
  field?: string
  positive?: unknown[]
  item_key?: string
  item_label?: string
  cases: Case[]
}

interface Counts {
  total: number
  correct: number
  positives: number
  hits: number
}

interface Detail extends Counts {
  run_id: number
  actual: unknown
  elapsed_ms: number
  error: string | null
}

interface Result extends Counts {
  key: string
  accuracy: number
  recall: number | null
  errors: number
  mean_ms: number
  details: Detail[]
}

export interface Report {
  id: number
  created: string
  dataset: Dataset
  results: Result[]
}

export function downloadJSON(name: string, data: unknown) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}))
  link.download = name + '.json'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}

// A network chunk may contain part of a line, or several complete progress events.
export async function evaluate(path: string, form: FormData, progress: (done: number, label: string) => void) {
  const response = await fetch('/api/models' + path, { method: 'POST', body: form })
  if (!response.ok) throw new Error((await response.json()).detail || '无法开始测试')
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  while (true) {
    const {done, value} = await reader.read()
    if (done) throw new Error('测试连接中断，请查看历史报告和运行记录')
    const lines = (pending + value).split('\n')
    pending = lines.pop()!
    for (const line of lines) {
      const event = JSON.parse(line)
      if (event.error) throw new Error(event.error)
      if (event.report) return event.report as Report
      progress(event.done, event.key + ' · ' + event.case)
    }
  }
}
