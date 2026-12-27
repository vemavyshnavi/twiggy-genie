import { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  MapPin,
  Mic,
  Minus,
  Plus,
  Send,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  Volume2,
  VolumeX,
  Wrench,
  X,
} from 'lucide-react'
import { api } from '../api'
import type { Cart, ChatMessage, Order, OrderConfirmation, OrderStatusUpdate, ToolTrace, User } from '../types'
import { canListen, canSpeak, speak, stopSpeaking, useMic } from '../voice'
import { SafeMarkdown } from './SafeMarkdown'

const QUICK_PROMPTS = [
  'order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian',
  'order from Spice House 7, whatever they recommend',
  'order 10 paneer biryanis for the office',
  'something nice',
  'make it two',
]

function ToolCallPill({ trace }: { trace: ToolTrace }) {
  const [open, setOpen] = useState(false)
  const summary = trace.summary || trace.result_summary || {}
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left hover:bg-slate-100"
      >
        <Wrench className="h-3 w-3 text-orange-500" />
        <span className="font-mono font-semibold text-slate-700">{trace.tool}</span>
        <span
          className={`ml-auto rounded px-1.5 py-0.5 text-[10px] font-semibold ${
            trace.ok ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'
          }`}
        >
          {trace.ok ? 'OK' : 'BLOCKED'}
        </span>
        {open ? <ChevronDown className="h-3 w-3 text-slate-400" /> : <ChevronRight className="h-3 w-3 text-slate-400" />}
      </button>
      {open && (
        <div className="space-y-1 border-t border-slate-200 bg-white px-2.5 py-2 font-mono text-[11px] text-slate-600">
          <div>
            <span className="font-semibold text-slate-500">args:</span>{' '}
            <span className="break-all">{JSON.stringify(trace.args)}</span>
          </div>
          <div>
            <span className="font-semibold text-slate-500">result:</span>{' '}
            <span className="break-all">{JSON.stringify(summary)}</span>
          </div>
        </div>
      )}
    </div>
  )
}

export function GenieChatView({
  user,
  cart,
  onCartChange,
  onUserUpdate,
  onOrderPlaced,
}: {
  user: User
  cart: Cart
  onCartChange: (c: Cart) => void
  onUserUpdate: (u: User) => void
  onOrderPlaced: (order: Order) => void
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [liveTools, setLiveTools] = useState<ToolTrace[]>([])
  const [chatMode, setChatMode] = useState<{ mode: string; model: string }>({ mode: 'local_fallback', model: '' })
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)
  const [confirmation, setConfirmation] = useState<OrderConfirmation | null>(null)
  // A preview from chat stays inside the chat, so the user can still type "yes".
  const [previewInChat, setPreviewInChat] = useState(false)
  const [highValueChecked, setHighValueChecked] = useState(false)
  const [confirmingOrder, setConfirmingOrder] = useState(false)
  const [addressOverride, setAddressOverride] = useState(user.address_label)
  const [orderUpdates, setOrderUpdates] = useState<OrderStatusUpdate[]>([]) // latest status of each order
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const stop = new AbortController()
    let retry: ReturnType<typeof setTimeout>
    const watch = async () => {
      let status = 0
      try {
        status = await api.watchOrders((ev) => {
          if (ev.type !== 'order_status') return
          const update = ev as unknown as OrderStatusUpdate
          setOrderUpdates((prev) => {
            // The same status arrives again after a reconnect; keeping the list as it is avoids a needless scroll.
            const known = prev.find((o) => o.order_id === update.order_id)
            if (known?.status === update.status) return prev
            return known ? prev.map((o) => (o === known ? update : o)) : [...prev, update]
          })
        }, stop.signal)
      } catch {
        // a dropped connection: try again below
      }
      if (!stop.signal.aborted && status !== 401) retry = setTimeout(watch, 5000)
    }
    watch()
    return () => {
      stop.abort()
      clearTimeout(retry)
    }
  }, [])

  useEffect(() => {
    setAddressOverride(user.address_label)
  }, [user.address_label])

  useEffect(() => {
    api.chatStatus().then((s) => setChatMode({ mode: s.mode, model: s.model })).catch(() => {})
    api.chatHistory().then((r) => setMessages(r.messages)).catch(() => {})
  }, [])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, liveTools, sending, confirmation, orderUpdates])

  const showToast = (kind: 'ok' | 'err', text: string) => {
    setToast({ kind, text })
    setTimeout(() => setToast(null), 4500)
  }

  const typedBeforeMic = useRef('')
  const mic = useMic(
    (heard) => setInput(`${typedBeforeMic.current} ${heard}`.trim()),
    (problem) => showToast('err', problem)
  )
  const [readAloud, setReadAloud] = useState(false)
  const readAloudNow = useRef(false) // the toggle may change while a reply is on its way

  useEffect(() => stopSpeaking, [])

  const handleMic = () => {
    stopSpeaking() // so the mic does not hear Genie
    typedBeforeMic.current = input
    mic.toggle()
  }

  const handleReadAloud = () => {
    const on = !readAloud
    setReadAloud(on)
    readAloudNow.current = on
    if (on) speak('I will read my replies aloud.') // some browsers allow later speech only after a click like this
    else stopSpeaking()
  }

  const sendMessage = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim()
    if (!text || sending) return
    mic.cancel()
    stopSpeaking()
    setInput('')
    setSending(true)
    setLiveTools([])
    setConfirmation(null)
    setMessages((prev) => [...prev, { role: 'user', content: text, tool_calls: [] }])

    const collectedTools: ToolTrace[] = []
    try {
      await api.streamChat(text, (ev) => {
        if (ev.type === 'tool_call') {
          setLiveTools((prev) => [
            ...prev,
            { tool: String(ev.tool), args: (ev.args as Record<string, unknown>) || {}, ok: true },
          ])
        } else if (ev.type === 'tool_result') {
          const tr: ToolTrace = {
            tool: String(ev.tool),
            args: {},
            ok: Boolean(ev.ok),
            summary: (ev.summary as Record<string, unknown>) || {},
          }
          collectedTools.push(tr)
          setLiveTools((prev) => {
            const copy = [...prev]
            for (let i = copy.length - 1; i >= 0; i--) {
              if (copy[i].tool === tr.tool) {
                copy[i] = { ...copy[i], ok: tr.ok, summary: tr.summary }
                break
              }
            }
            return copy
          })
        } else if (ev.type === 'message') {
          if (readAloudNow.current) speak(String(ev.content))
          setMessages((prev) => [
            ...prev,
            {
              role: 'assistant',
              content: String(ev.content),
              tool_calls: collectedTools.map((t, idx) => ({
                ...t,
                args: liveTools[idx]?.args || t.args,
              })),
              mode: String(ev.mode || ''),
            },
          ])
        } else if (ev.type === 'order_preview' && ev.confirmation) {
          setHighValueChecked(false)
          setPreviewInChat(true)
          setConfirmation(ev.confirmation as OrderConfirmation)
        } else if (ev.type === 'order_placed' && ev.order) {
          showToast('ok', `Order ${(ev.order as Order).id} placed successfully!`)
        } else if (ev.type === 'profile_update' && ev.user) {
          onUserUpdate(ev.user as User)
        } else if (ev.type === 'cart_update' && ev.cart) {
          onCartChange(ev.cart as Cart)
        }
      })
      // Refresh authoritative history so args & tool results match DB
      const hist = await api.chatHistory()
      setMessages(hist.messages)
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : 'Chat error')
    } finally {
      setSending(false)
      setLiveTools([])
    }
  }

  const handleClearChat = async () => {
    await api.clearChatHistory()
    setMessages([])
  }

  const handleQtyChange = async (dishId: string, qty: number) => {
    try {
      const updated = await api.updateCartItem(dishId, qty)
      onCartChange(updated)
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : 'Failed to update cart')
    }
  }

  const handlePrepare = async () => {
    try {
      const conf = await api.prepareOrder(addressOverride)
      setHighValueChecked(false)
      setPreviewInChat(false)
      setConfirmation(conf)
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : 'Cannot prepare order')
    }
  }

  const handleConfirmOrder = async () => {
    if (!confirmation) return
    setConfirmingOrder(true)
    try {
      const approval = await api.approveOrder(
        confirmation.confirmation_token,
        confirmation.requires_high_value_confirm ? highValueChecked : false
      )
      const order = await api.confirmOrder(
        confirmation.confirmation_token,
        approval.approval_token,
        confirmation.requires_high_value_confirm ? highValueChecked : false
      )
      setConfirmation(null)
      onCartChange(await api.getCart())
      onOrderPlaced(order)
      showToast('ok', `Order ${order.id} placed successfully!`)
    } catch (err) {
      showToast('err', err instanceof Error ? err.message : 'Order confirmation failed')
    } finally {
      setConfirmingOrder(false)
    }
  }

  const previewCard = confirmation && (
    <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-lg">
      <div className="flex items-start justify-between">
        <div>
          <h3 className="text-lg font-bold text-slate-900">Confirm Your Order</h3>
          <p className="text-xs text-slate-500">
            Single-use token: <code>{confirmation.confirmation_token.slice(0, 16)}…</code>
          </p>
        </div>
        <button
          type="button"
          onClick={() => setConfirmation(null)}
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-4 space-y-2 rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm">
        <div className="flex items-center gap-2 text-xs text-slate-600">
          <MapPin className="h-3.5 w-3.5 text-orange-500" />
          <span>{confirmation.delivery_address}</span>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-600">
          <Clock className="h-3.5 w-3.5 text-orange-500" />
          <span>Estimated arrival: {confirmation.summary.eta_minutes} minutes</span>
        </div>
        <div className="border-t border-slate-200 pt-2 text-xs">
          {confirmation.summary.items.map((it) => (
            <div key={it.dish_id} className="flex justify-between py-0.5">
              <span>
                {it.quantity}× {it.name}
              </span>
              <span>₹{it.line_total.toFixed(2)}</span>
            </div>
          ))}
        </div>
        <div className="flex justify-between border-t border-slate-200 pt-2 font-bold text-slate-900">
          <span>Total payable (incl. GST + delivery)</span>
          <span>₹{confirmation.summary.total.toFixed(2)}</span>
        </div>
      </div>

      {confirmation.requires_high_value_confirm && (
        <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
          <input
            type="checkbox"
            checked={highValueChecked}
            onChange={(e) => setHighValueChecked(e.target.checked)}
            className="mt-0.5"
          />
          <span>
            <b>High-value spend safeguard:</b> This order exceeds ₹{confirmation.high_value_threshold}. I
            explicitly confirm the total of <b>₹{confirmation.summary.total.toFixed(2)}</b> and delivery address.
          </span>
        </label>
      )}

      <div className="mt-5 flex gap-2">
        <button
          type="button"
          onClick={() => setConfirmation(null)}
          className="flex-1 rounded-xl border border-slate-200 py-2.5 text-sm font-semibold text-slate-600 hover:bg-slate-50"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={confirmingOrder || (confirmation.requires_high_value_confirm && !highValueChecked)}
          onClick={handleConfirmOrder}
          className="flex-1 rounded-xl bg-emerald-600 py-2.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-40"
        >
          {confirmingOrder ? 'Placing...' : 'Approve & Place Order'}
        </button>
      </div>
    </div>
  )

  return (
    <div className="grid h-[calc(100vh-5rem)] gap-4 lg:grid-cols-12">
      {/* Toast notification */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 flex items-center gap-2 rounded-xl px-4 py-3 text-sm font-medium shadow-lg ${
            toast.kind === 'ok' ? 'bg-emerald-600 text-white' : 'bg-red-600 text-white'
          }`}
        >
          {toast.kind === 'ok' ? <CheckCircle2 className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
          <span>{toast.text}</span>
        </div>
      )}

      {/* Left: Streaming Genie Chat */}
      <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:col-span-8">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-orange-100 text-orange-600">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900">Genie Assistant</h2>
              <p className="text-[11px] text-slate-500">
                Uses the same MCP tools at <code>/mcp</code> · Diet: <b>{user.diet}</b> · Blocked allergens:{' '}
                <b>{user.allergens.length ? user.allergens.join(', ') : 'none'}</b>
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                chatMode.mode === 'gemini'
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200'
                  : 'bg-amber-50 text-amber-700 ring-1 ring-amber-200'
              }`}
            >
              {chatMode.mode === 'gemini' ? `Gemini · ${chatMode.model}` : 'Basic mode'}
            </span>
            <button
              type="button"
              onClick={handleReadAloud}
              disabled={!canSpeak}
              aria-pressed={readAloud}
              aria-label="Read replies aloud"
              title={canSpeak ? 'Read replies aloud' : 'This browser cannot read replies aloud'}
              className={`flex h-8 w-8 items-center justify-center rounded-lg border transition disabled:opacity-40 ${
                readAloud
                  ? 'border-orange-300 bg-orange-50 text-orange-600'
                  : 'border-slate-200 text-slate-500 hover:bg-slate-50'
              }`}
            >
              {readAloud ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}
            </button>
            {messages.length > 0 && (
              <button
                type="button"
                onClick={handleClearChat}
                className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-500 hover:bg-slate-50 hover:text-slate-800"
              >
                New chat
              </button>
            )}
          </div>
        </div>

        {/* Messages */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {messages.length === 0 && (
            <div className="mx-auto max-w-lg py-8 text-center">
              <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-orange-50 text-orange-500">
                <Sparkles className="h-6 w-6" />
              </div>
              <h3 className="text-lg font-bold text-slate-900">What are you craving, {user.name.split(' ')[0]}?</h3>
              <p className="mt-1 text-sm text-slate-500">
                Try a natural request or test our allergen, budget, high-value, and prompt-injection guardrails:
              </p>
              <div className="mt-5 flex flex-wrap justify-center gap-2">
                {QUICK_PROMPTS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => sendMessage(p)}
                    className="rounded-xl border border-orange-200 bg-orange-50/70 px-3 py-2 text-left text-xs font-medium text-orange-800 transition hover:bg-orange-100"
                  >
                    “{p}”
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m, idx) => (
            <div key={m.id ?? idx} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 ${
                  m.role === 'user'
                    ? 'bg-orange-500 text-sm text-white shadow-sm'
                    : 'border border-slate-100 bg-slate-50/70 text-slate-800'
                }`}
              >
                {m.role === 'assistant' && m.tool_calls && m.tool_calls.length > 0 && (
                  <div className="mb-2.5 space-y-1.5">
                    {m.tool_calls.map((t, i) => (
                      <ToolCallPill key={i} trace={t} />
                    ))}
                  </div>
                )}
                {m.role === 'user' ? <p>{m.content}</p> : <SafeMarkdown text={m.content} />}
              </div>
            </div>
          ))}

          {sending && (
            <div className="flex justify-start">
              <div className="max-w-[85%] space-y-2 rounded-2xl border border-slate-100 bg-slate-50 px-4 py-3">
                {liveTools.map((t, i) => (
                  <ToolCallPill key={i} trace={t} />
                ))}
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-orange-500" />
                  Genie is checking safe menus & MCP tools...
                </div>
              </div>
            </div>
          )}
          {orderUpdates.map((o) => (
            <div key={o.order_id} className="flex justify-start" role="status">
              <div className="max-w-[85%] rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
                Order <b>{o.order_id}</b> from {o.restaurant_name} is <b>{o.status.replace(/_/g, ' ').toLowerCase()}</b>
                {o.status === 'DELIVERED' || o.status === 'CANCELLED' ? '.' : ` (estimated ${o.eta_minutes} minutes).`}
              </div>
            </div>
          ))}

          {previewInChat && previewCard}
          <div ref={endRef} />
        </div>

        {/* Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault()
            sendMessage()
          }}
          className="border-t border-slate-100 bg-white p-3"
        >
          <div className="flex items-center gap-2 rounded-2xl border border-slate-200 bg-slate-50 px-3 py-2 focus-within:border-orange-400 focus-within:bg-white focus-within:ring-2 focus-within:ring-orange-100">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={`Ask Genie in ${user.city}... (e.g. "spicy veg under 300 in 30 mins")`}
              className="min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
            <button
              type="button"
              onClick={handleMic}
              disabled={!canListen || sending}
              aria-pressed={mic.listening}
              aria-label={mic.listening ? 'Stop listening' : 'Speak your message'}
              title={canListen ? 'Speak, check the text, then press send' : 'This browser does not support voice input'}
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl transition disabled:opacity-40 ${
                mic.listening ? 'animate-pulse bg-red-500 text-white' : 'text-slate-500 hover:bg-slate-200'
              }`}
            >
              <Mic className="h-4 w-4" />
            </button>
            <button
              type="submit"
              aria-label="Send"
              disabled={sending || !input.trim()}
              className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-500 text-white transition hover:bg-orange-600 disabled:opacity-40"
            >
              <Send className="h-4 w-4" />
            </button>
          </div>
          {(!canListen || !canSpeak || mic.listening) && (
            <p role="status" className="mt-1.5 px-2 text-xs text-slate-500">
              {mic.listening
                ? 'Listening… Check the text, then press send.'
                : !canListen && !canSpeak
                  ? 'This browser does not support voice. Typing works as usual.'
                  : !canListen
                    ? 'This browser does not support voice input. Typing works as usual.'
                    : 'This browser cannot read replies aloud. Typing works as usual.'}
            </p>
          )}
        </form>
      </div>

      {/* Right: Live Cart Panel */}
      <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:col-span-4">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <div className="flex items-center gap-2">
            <ShoppingBag className="h-4 w-4 text-orange-500" />
            <h3 className="text-sm font-bold text-slate-900">Live Cart</h3>
            {cart.item_count > 0 && (
              <span className="rounded-full bg-orange-100 px-2 py-0.5 text-[11px] font-bold text-orange-700">
                {cart.item_count}
              </span>
            )}
          </div>
          {cart.items.length > 0 && (
            <button
              type="button"
              onClick={async () => onCartChange(await api.clearCart())}
              className="flex items-center gap-1 text-xs text-slate-400 hover:text-red-600"
            >
              <Trash2 className="h-3.5 w-3.5" />
              Clear
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {cart.items.length === 0 ? (
            <div className="py-12 text-center">
              <ShoppingBag className="mx-auto mb-2 h-8 w-8 text-slate-200" />
              <p className="text-sm font-medium text-slate-500">Your cart is empty</p>
              <p className="mt-1 text-xs text-slate-400">Add items via Genie chat or the Restaurants tab.</p>
            </div>
          ) : (
            <div className="space-y-4">
              {cart.restaurant && (
                <div className="rounded-xl border border-slate-100 bg-slate-50 p-3">
                  <p className="text-sm font-bold text-slate-900">{cart.restaurant.name}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    <span>{cart.restaurant.cuisine}</span>
                    <span>•</span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" /> {cart.eta_minutes} min ETA
                    </span>
                    <span>•</span>
                    <span>{cart.distance_km} km</span>
                  </div>
                </div>
              )}

              {cart.warnings.length > 0 && (
                <div className="space-y-1 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
                  {cart.warnings.map((w, i) => (
                    <div key={i} className="flex items-start gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="space-y-2.5">
                {cart.items.map((it) => (
                  <div
                    key={it.dish_id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-slate-100 p-2.5"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-slate-900">{it.name}</p>
                      <p className="text-xs text-slate-500">
                        <code>{it.dish_id}</code> · ₹{it.unit_price.toFixed(0)} × {it.quantity} = ₹
                        {it.line_total.toFixed(0)}
                      </p>
                    </div>
                    <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-1 py-0.5">
                      <button
                        type="button"
                        onClick={() => handleQtyChange(it.dish_id, it.quantity - 1)}
                        className="rounded p-1 text-slate-500 hover:bg-slate-100"
                      >
                        <Minus className="h-3 w-3" />
                      </button>
                      <span className="w-5 text-center text-xs font-bold">{it.quantity}</span>
                      <button
                        type="button"
                        onClick={() => handleQtyChange(it.dish_id, it.quantity + 1)}
                        className="rounded p-1 text-slate-500 hover:bg-slate-100"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {cart.items.length > 0 && (
          <div className="space-y-3 border-t border-slate-100 bg-slate-50/70 p-4">
            <div className="space-y-1 text-xs text-slate-600">
              <div className="flex justify-between">
                <span>Subtotal</span>
                <span>₹{cart.subtotal.toFixed(2)}</span>
              </div>
              <div className="flex justify-between">
                <span>GST (5%)</span>
                <span>₹{cart.gst.toFixed(2)}</span>
              </div>
              <div className="flex justify-between">
                <span>Delivery fee ({cart.distance_km} km)</span>
                <span>₹{cart.delivery_fee.toFixed(2)}</span>
              </div>
              <div className="flex justify-between border-t border-slate-200 pt-1.5 text-sm font-bold text-slate-900">
                <span>Total payable</span>
                <span>₹{cart.total.toFixed(2)}</span>
              </div>
            </div>
            <button
              type="button"
              onClick={handlePrepare}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-500 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-600"
            >
              <ShieldCheck className="h-4 w-4" />
              Review & Prepare Order
            </button>
          </div>
        )}
      </div>

      {/* Preview opened from the cart button */}
      {confirmation && !previewInChat && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
          {previewCard}
        </div>
      )}
    </div>
  )
}
