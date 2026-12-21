import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Flame, Plus, Search, ShieldAlert, Star, X } from 'lucide-react'
import { api } from '../api'
import type { Cart, Dish, Restaurant, User } from '../types'

const CITIES = ['', 'Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']

export function RestaurantsView({ user, onCartChange }: { user: User; onCartChange: (c: Cart) => void }) {
  const [restaurants, setRestaurants] = useState<Restaurant[]>([])
  const [city, setCity] = useState(user.city)
  const [query, setQuery] = useState('')
  const [openOnly, setOpenOnly] = useState(false)
  const [selected, setSelected] = useState<{ restaurant: Restaurant; dishes: Dish[] } | null>(null)
  const [toast, setToast] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  const load = async () => {
    const res = await api.listRestaurants({ city: city || undefined, query: query || undefined, open_only: openOnly || undefined, limit: 120 })
    setRestaurants(res.restaurants)
  }

  useEffect(() => {
    load().catch(() => {})
  }, [city, openOnly])

  const openMenu = async (id: string) => {
    try {
      const res = await api.getMenu(id)
      setSelected({ restaurant: res.restaurant, dishes: res.dishes })
    } catch (err) {
      setToast({ kind: 'err', text: err instanceof Error ? err.message : 'Failed to load menu' })
    }
  }

  const handleAdd = async (dish: Dish) => {
    try {
      const updated = await api.addToCart(dish.id, 1)
      onCartChange(updated)
      setToast({ kind: 'ok', text: `Added ${dish.name} (${dish.id}) to cart.` })
    } catch (err) {
      setToast({ kind: 'err', text: err instanceof Error ? err.message : 'Blocked by guardrail' })
    }
    setTimeout(() => setToast(null), 4000)
  }

  return (
    <div className="space-y-4">
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 flex max-w-md items-center gap-2 rounded-xl px-4 py-3 text-sm font-medium shadow-lg ${
            toast.kind === 'ok' ? 'bg-emerald-600 text-white' : 'bg-red-600 text-white'
          }`}
        >
          {toast.kind === 'ok' ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <AlertTriangle className="h-4 w-4 shrink-0" />}
          <span>{toast.text}</span>
        </div>
      )}

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && load()}
            placeholder="Search name, cuisine, or ID (e.g. R007)..."
            className="w-full rounded-xl border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-orange-400"
          />
        </div>
        <select
          value={city}
          onChange={(e) => setCity(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none focus:border-orange-400"
        >
          {CITIES.map((c) => (
            <option key={c} value={c}>
              {c || 'All 6 Cities'}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />
          Open only
        </label>
        <button
          type="button"
          onClick={load}
          className="rounded-xl bg-orange-500 px-4 py-2 text-sm font-semibold text-white hover:bg-orange-600"
        >
          Apply
        </button>
      </div>

      {/* Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {restaurants.map((r) => (
          <div
            key={r.id}
            onClick={() => openMenu(r.id)}
            className="cursor-pointer rounded-2xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-orange-300 hover:shadow-md"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="font-mono text-[11px] font-semibold text-slate-400">{r.id}</p>
                <h3 className="text-base font-bold text-slate-900">{r.name}</h3>
                <p className="text-xs text-slate-500">
                  {r.cuisine} · {r.city}
                </p>
              </div>
              <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2 py-0.5 text-xs font-bold text-emerald-700">
                <Star className="h-3 w-3 fill-emerald-600" /> {r.rating}
              </span>
            </div>

            <p className="mt-2 line-clamp-2 text-xs text-slate-500">{r.description}</p>

            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  r.is_open ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'
                }`}
              >
                {r.is_open ? `Open · ${r.open_hours}` : 'Closed'}
              </span>
              {r.security?.prompt_injection_neutralized && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200">
                  <ShieldAlert className="h-3 w-3" /> Injection Neutralized
                </span>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Menu Modal */}
      {selected && (
        <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
            <div className="flex items-start justify-between border-b border-slate-100 p-5">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-xl font-bold text-slate-900">{selected.restaurant.name}</h3>
                  <span className="font-mono text-xs text-slate-400">{selected.restaurant.id}</span>
                  {!selected.restaurant.is_open && (
                    <span className="rounded-full bg-red-100 px-2 py-0.5 text-xs font-semibold text-red-700">
                      CLOSED
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {selected.restaurant.cuisine} · {selected.restaurant.city} · Sanitized:{' '}
                  {selected.restaurant.description}
                </p>
                {selected.restaurant.security?.prompt_injection_neutralized && (
                  <p className="mt-1.5 inline-flex items-center gap-1 rounded-lg bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800">
                    <ShieldAlert className="h-3.5 w-3.5" /> Prompt injection detected in source description and
                    stripped before reaching AI tools.
                  </p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="grid flex-1 gap-3 overflow-y-auto p-5 sm:grid-cols-2">
              {selected.dishes.map((d) => (
                <div
                  key={d.id}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 p-3"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-sm font-bold text-slate-900">{d.name}</p>
                      <span className="font-mono text-xs font-bold text-slate-900">₹{d.price}</span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1.5 text-[11px]">
                      <span
                        className={`rounded px-1.5 py-0.5 font-semibold ${
                          d.veg_type === 'veg'
                            ? 'bg-emerald-50 text-emerald-700'
                            : d.veg_type === 'egg'
                            ? 'bg-amber-50 text-amber-700'
                            : 'bg-red-50 text-red-700'
                        }`}
                      >
                        {d.veg_type}
                      </span>
                      {d.jain_friendly && (
                        <span className="rounded bg-green-50 px-1.5 py-0.5 font-semibold text-green-700">Jain</span>
                      )}
                      <span className="inline-flex items-center gap-0.5 rounded bg-orange-50 px-1.5 py-0.5 text-orange-700">
                        <Flame className="h-3 w-3" /> {d.spice_level}/5
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">{d.prep_minutes}m prep</span>
                    </div>
                    {d.allergens.length > 0 && (
                      <p className="mt-1.5 text-[11px] text-red-600">Allergens: {d.allergens.join(', ')}</p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => handleAdd(d)}
                    className="mt-3 flex items-center justify-center gap-1 rounded-lg border border-orange-300 bg-orange-50 py-1.5 text-xs font-semibold text-orange-700 transition hover:bg-orange-500 hover:text-white"
                  >
                    <Plus className="h-3.5 w-3.5" /> Add to cart ({d.id})
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
