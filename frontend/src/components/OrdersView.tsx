import { useEffect, useState } from 'react'
import { CheckCircle2, Clock, FastForward, Package, RefreshCw, XCircle } from 'lucide-react'
import { api } from '../api'
import type { Order } from '../types'

const STEPS = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']

export function OrdersView() {
  const [orders, setOrders] = useState<Order[]>([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')

  const load = async () => {
    try {
      const res = await api.listOrders()
      setOrders(res.orders)
      setErr('')
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to load orders')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    const id = setInterval(load, 5000) // live auto-advance polling
    return () => clearInterval(id)
  }, [])

  const handleAdvance = async (id: string) => {
    await api.advanceOrder(id)
    load()
  }

  const handleCancel = async (id: string) => {
    try {
      await api.cancelOrder(id)
      load()
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Cannot cancel')
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-bold text-slate-900">Your Orders</h2>
          <p className="text-xs text-slate-500">Auto-simulates every 15s (PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED)</p>
        </div>
        <button
          type="button"
          onClick={load}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {err && <div className="rounded-xl bg-red-50 px-4 py-2 text-sm text-red-700">{err}</div>}

      {!loading && orders.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-12 text-center shadow-sm">
          <Package className="mx-auto mb-3 h-10 w-10 text-slate-200" />
          <p className="text-sm font-semibold text-slate-600">No orders yet</p>
          <p className="mt-1 text-xs text-slate-400">Place your first order via Genie Chat or Restaurants!</p>
        </div>
      ) : (
        <div className="space-y-4">
          {orders.map((o) => {
            const currentIdx = STEPS.indexOf(o.status)
            return (
              <div key={o.id} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-bold text-slate-900">{o.id}</span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                          o.status === 'DELIVERED'
                            ? 'bg-emerald-100 text-emerald-700'
                            : o.status === 'CANCELLED'
                            ? 'bg-red-100 text-red-700'
                            : 'bg-orange-100 text-orange-700'
                        }`}
                      >
                        {o.status.replace(/_/g, ' ')}
                      </span>
                    </div>
                    <p className="mt-1 text-sm font-semibold text-slate-700">{o.restaurant_name}</p>
                    <p className="text-xs text-slate-500">
                      Deliver to: {o.delivery_address} · ETA {o.eta_minutes}m
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-lg font-extrabold text-slate-900">₹{o.total.toFixed(2)}</p>
                    <p className="text-[11px] text-slate-400">
                      Sub ₹{o.subtotal.toFixed(0)} + GST ₹{o.gst.toFixed(0)} + Del ₹{o.delivery_fee.toFixed(0)}
                    </p>
                  </div>
                </div>

                {/* Progress timeline */}
                {o.status !== 'CANCELLED' && (
                  <div className="mt-4 grid grid-cols-5 gap-2">
                    {STEPS.map((st, idx) => (
                      <div key={st} className="space-y-1">
                        <div
                          className={`h-2 rounded-full transition ${
                            idx <= currentIdx ? 'bg-orange-500' : 'bg-slate-100'
                          }`}
                        />
                        <p
                          className={`flex items-center gap-1 text-[10px] font-semibold ${
                            idx <= currentIdx ? 'text-orange-700' : 'text-slate-400'
                          }`}
                        >
                          {idx <= currentIdx ? <CheckCircle2 className="h-3 w-3" /> : <Clock className="h-3 w-3" />}
                          {st.replace(/_/g, ' ')}
                        </p>
                      </div>
                    ))}
                  </div>
                )}

                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                  <p className="text-xs text-slate-600">
                    {o.items.map((it) => `${it.quantity}× ${it.name}`).join(', ')}
                  </p>
                  <div className="flex gap-2">
                    {o.status === 'PLACED' && (
                      <button
                        type="button"
                        onClick={() => handleCancel(o.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
                      >
                        <XCircle className="h-3.5 w-3.5" /> Cancel
                      </button>
                    )}
                    {o.status !== 'DELIVERED' && o.status !== 'CANCELLED' && (
                      <button
                        type="button"
                        onClick={() => handleAdvance(o.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-orange-200 bg-orange-50 px-2.5 py-1 text-xs font-semibold text-orange-700 hover:bg-orange-100"
                      >
                        <FastForward className="h-3.5 w-3.5" /> Advance Status
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
