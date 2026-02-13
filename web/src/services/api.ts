export const api = {
  get: async <T>(url: string): Promise<T> => {
    const res = await fetch(url)
    return res.json()
  },
  post: async <T>(url: string, data: unknown): Promise<T> => {
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    })
    return res.json()
  },
  postForm: async <T>(url: string, data: Record<string, string | boolean | null>): Promise<T> => {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(data)) {
      if (value !== null && value !== undefined) {
        params.append(key, String(value))
      }
    }
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: params.toString()
    })
    return res.json()
  }
}

export type MessageEvent = {
  task_id?: string
  session_id?: string
  message_id?: string
  role?: string
  agent_name?: string
  content?: string
  message_type?: string
  done?: boolean
  correlation_id?: string
}

export async function addMessageEvent(event: MessageEvent): Promise<{ status: string; id: number }> {
  return api.postForm('/api/messages', {
    task_id: event.task_id || null,
    session_id: event.session_id || null,
    message_id: event.message_id || null,
    role: event.role || null,
    agent_name: event.agent_name || null,
    content: event.content || null,
    message_type: event.message_type || null,
    done: event.done || false,
    correlation_id: event.correlation_id || null,
  })
}

export async function listMessageEvents(limit: number = 500): Promise<{ events: MessageEvent[] }> {
  return api.get<{ events: MessageEvent[] }>(`/api/messages?limit=${limit}`)
}
