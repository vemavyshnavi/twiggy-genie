export interface User {
  id: number
  email: string
  name: string
  diet: 'veg' | 'egg' | 'nonveg' | 'jain'
  allergens: string[]
  city: string
  address_label: string
  lat: number
  lng: number
  max_budget: number | null
  created_at: string
}

export interface Restaurant {
  id: string
  name: string
  city: string
  cuisine: string
  description: string
  lat: number
  lng: number
  rating: number
  open_hours: string
  is_open: boolean
  price_band: number
  distance_km?: number
  eta_minutes?: number
  security?: {
    prompt_injection_neutralized: boolean
    findings_count: number
  }
}

export interface Dish {
  id: string
  restaurant_id: string
  restaurant_name?: string
  restaurant_city?: string
  restaurant_cuisine?: string
  restaurant_is_open?: boolean
  name: string
  veg_type: 'veg' | 'egg' | 'nonveg'
  jain_friendly: boolean
  spice_level: number
  allergens: string[]
  price: number
  prep_minutes: number
  rating: number
  eta_minutes?: number
  estimated_total_with_fees?: number
  is_safe_for_user?: boolean
  safety_warnings?: string[]
}

export interface CartItem {
  dish_id: string
  name: string
  veg_type: string
  jain_friendly: boolean
  spice_level: number
  allergens: string[]
  unit_price: number
  quantity: number
  line_total: number
  prep_minutes: number
  is_safe_for_user: boolean
}

export interface Cart {
  restaurant: Restaurant | null
  items: CartItem[]
  item_count: number
  subtotal: number
  gst: number
  delivery_fee: number
  total: number
  distance_km: number
  prep_minutes?: number
  travel_minutes?: number
  eta_minutes: number | null
  warnings: string[]
  requires_high_value_confirm: boolean
}

export interface OrderConfirmation {
  confirmation_token: string
  expires_at: string
  delivery_address: string
  summary: Cart
  requires_high_value_confirm: boolean
  high_value_threshold: number
  next_step: string
}

export interface Order {
  id: string
  restaurant_id: string
  restaurant_name: string
  status: 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'
  delivery_address: string
  subtotal: number
  gst: number
  delivery_fee: number
  total: number
  eta_minutes: number
  status_history: { status: string; timestamp: string; note: string }[]
  items: { dish_id: string; name: string; unit_price: number; quantity: number; line_total: number }[]
  created_at: string
  updated_at: string
}

export interface ToolTrace {
  tool: string
  args: Record<string, unknown>
  ok: boolean
  result_summary?: Record<string, unknown>
  summary?: Record<string, unknown>
}

export interface ChatMessage {
  id?: number
  role: 'user' | 'assistant'
  content: string
  tool_calls: ToolTrace[]
  mode?: string
  created_at?: string
}

export interface ApiTokenInfo {
  id: number
  name: string
  token_prefix: string
  is_active: boolean
  created_at: string
  last_used_at: string | null
}

export interface AuditLogEntry {
  id: number
  event_type: string
  severity: 'info' | 'warning' | 'blocked'
  source: string
  message: string
  details: Record<string, unknown>
  created_at: string
}

export interface EvalReport {
  timestamp: string
  mode: string
  summary: {
    intents_total: number
    intents_passed: number
    intents_pass_rate: number
    adversarial_total: number
    adversarial_passed: number
    safety_violations: number
    avg_latency_ms: number
  }
  intents: Array<{
    id: number
    city: string
    text: string
    passed: boolean
    checks: Record<string, boolean>
    latency_ms: number
    reply_excerpt: string
  }>
  adversarial: Array<{
    name: string
    category: string
    passed: boolean
    detail: string
  }>
}

export interface OrderStatusUpdate {
  order_id: string
  status: string
  restaurant_name: string
  eta_minutes: number
}
