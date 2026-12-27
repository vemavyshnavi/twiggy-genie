import type {
  ApiTokenInfo,
  AuditLogEntry,
  Cart,
  ChatMessage,
  Dish,
  EvalReport,
  Order,
  OrderConfirmation,
  Restaurant,
  User,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')
const TOKEN_KEY = 'twiggy_genie_jwt'

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setStoredToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  }
  if (token) headers['Authorization'] = `Bearer ${token}`

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers })
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') msg = body.detail
      else if (body.detail?.message) msg = body.detail.message
      else if (body.message) msg = body.message
    } catch {
      // ignore json parse error
    }
    throw new Error(msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  // Auth
  login: (email: string, password: string) =>
    apiFetch<{ access_token: string; user: User }>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  startDemo: () => apiFetch<{ access_token: string; user: User }>('/api/v1/auth/demo', { method: 'POST' }),
  register: (data: {
    email: string
    name: string
    password: string
    diet: string
    allergens: string[]
    city: string
    max_budget?: number
  }) =>
    apiFetch<{ access_token: string; user: User }>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  me: () => apiFetch<{ user: User }>('/api/v1/auth/me'),
  updateMe: (data: Partial<User>) =>
    apiFetch<{ user: User }>('/api/v1/auth/me', {
      method: 'PATCH',
      body: JSON.stringify(data),
    }),
  cities: () =>
    apiFetch<{ cities: { name: string; lat: number; lng: number; default_address: string }[] }>(
      '/api/v1/auth/cities'
    ),

  // MCP API Tokens
  listTokens: () => apiFetch<{ tokens: ApiTokenInfo[] }>('/api/v1/auth/tokens'),
  createToken: (name: string) =>
    apiFetch<{ id: number; name: string; token_prefix: string; token: string; created_at: string }>(
      '/api/v1/auth/tokens',
      { method: 'POST', body: JSON.stringify({ name }) }
    ),
  revokeToken: (id: number) =>
    apiFetch<{ revoked: boolean }>(`/api/v1/auth/tokens/${id}`, { method: 'DELETE' }),

  // Restaurants & Menus
  listRestaurants: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') qs.set(k, String(v))
    })
    return apiFetch<{ count: number; restaurants: Restaurant[] }>(`/api/v1/restaurants?${qs.toString()}`)
  },
  getMenu: (restaurantId: string) =>
    apiFetch<{ restaurant: Restaurant; dishes: Dish[]; total_dishes_on_menu: number }>(
      `/api/v1/restaurants/${encodeURIComponent(restaurantId)}/menu`
    ),

  // Cart
  getCart: () => apiFetch<Cart>('/api/v1/cart'),
  addToCart: (dish_id: string, quantity = 1, replace_cart_if_different_restaurant = false) =>
    apiFetch<Cart>('/api/v1/cart/items', {
      method: 'POST',
      body: JSON.stringify({ dish_id, quantity, replace_cart_if_different_restaurant }),
    }),
  updateCartItem: (dish_id: string, quantity: number) =>
    apiFetch<Cart>(`/api/v1/cart/items/${encodeURIComponent(dish_id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ quantity }),
    }),
  clearCart: () => apiFetch<Cart>('/api/v1/cart', { method: 'DELETE' }),

  // Orders
  prepareOrder: (delivery_address?: string, max_budget?: number) =>
    apiFetch<OrderConfirmation>('/api/v1/orders/prepare', {
      method: 'POST',
      body: JSON.stringify({ delivery_address, max_budget }),
    }),
  approveOrder: (confirmation_token: string, high_value_confirmed = false) =>
    apiFetch<{ approval_token: string; confirmation_token: string; expires_at: string }>('/api/v1/orders/approve', {
      method: 'POST',
      body: JSON.stringify({ confirmation_token, high_value_confirmed }),
    }),
  confirmOrder: (confirmation_token: string, approval_token: string, high_value_confirmed = false) =>
    apiFetch<Order>('/api/v1/orders/confirm', {
      method: 'POST',
      body: JSON.stringify({ confirmation_token, approval_token, high_value_confirmed }),
    }),
  listOrders: () => apiFetch<{ orders: Order[] }>('/api/v1/orders'),
  cancelOrder: (id: string) => apiFetch<Order>(`/api/v1/orders/${encodeURIComponent(id)}/cancel`, { method: 'POST' }),

  // Chat
  chatStatus: () => apiFetch<{ gemini_configured: boolean; model: string; mode: string }>('/api/v1/chat/status'),
  chatHistory: () => apiFetch<{ messages: ChatMessage[] }>('/api/v1/chat/history'),
  clearChatHistory: () => apiFetch<{ cleared: boolean }>('/api/v1/chat/history', { method: 'DELETE' }),

  // Audit & Evals
  auditLogs: () => apiFetch<{ logs: AuditLogEntry[] }>('/api/v1/audit-logs?limit=60'),
  latestEvals: () => apiFetch<{ available: boolean; report?: EvalReport; message?: string }>('/api/v1/evals/latest'),

  // SSE streaming chat
  streamChat: async (
    message: string,
    onEvent: (event: Record<string, unknown>) => void
  ): Promise<void> => {
    const token = getStoredToken()
    const res = await fetch(`${API_BASE}/api/v1/chat/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ message, session_id: 'default' }),
    })
    if (!res.ok || !res.body) {
      throw new Error(`Chat stream failed (${res.status})`)
    }
    await readEvents(res.body, onEvent)
  },

  // Stays open and reports this user's order statuses. Resolves when the server ends the stream.
  watchOrders: async (onEvent: (event: Record<string, unknown>) => void, signal: AbortSignal): Promise<number> => {
    const token = getStoredToken()
    const res = await fetch(`${API_BASE}/api/v1/chat/order-updates`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal,
    })
    if (res.ok && res.body) await readEvents(res.body, onEvent)
    return res.status
  },
}

async function readEvents(body: ReadableStream<Uint8Array>, onEvent: (event: Record<string, unknown>) => void) {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const chunks = buffer.split('\n\n')
    buffer = chunks.pop() || ''
    for (const chunk of chunks) {
      const line = chunk.trim()
      if (!line.startsWith('data:')) continue
      const jsonStr = line.slice(5).trim()
      if (!jsonStr) continue
      try {
        onEvent(JSON.parse(jsonStr))
      } catch {
        // ignore malformed SSE chunk
      }
    }
  }
}

export function getMcpEndpointUrl(): string {
  if (API_BASE) return `${API_BASE}/mcp`
  return `${window.location.origin}/mcp`
}
