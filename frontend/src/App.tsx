import { useEffect, useState } from 'react'
import {
  LogOut,
  Package,
  ShieldCheck,
  Sparkles,
  Store,
  UserCog,
} from 'lucide-react'
import { api, getStoredToken, setStoredToken } from './api'
import { AuthScreen } from './components/AuthScreen'
import { GenieChatView } from './components/GenieChatView'
import { OrdersView } from './components/OrdersView'
import { ProfileMcpView } from './components/ProfileMcpView'
import { RestaurantsView } from './components/RestaurantsView'
import { SecurityEvalsView } from './components/SecurityEvalsView'
import type { Cart, User } from './types'

type Tab = 'chat' | 'restaurants' | 'orders' | 'mcp' | 'security'

const EMPTY_CART: Cart = {
  restaurant: null,
  items: [],
  item_count: 0,
  subtotal: 0,
  gst: 0,
  delivery_fee: 0,
  total: 0,
  distance_km: 0,
  eta_minutes: null,
  warnings: [],
  requires_high_value_confirm: false,
}

export function App() {
  const [user, setUser] = useState<User | null>(null)
  const [booting, setBooting] = useState(true)
  const [tab, setTab] = useState<Tab>('chat')
  const [cart, setCart] = useState<Cart>(EMPTY_CART)

  useEffect(() => {
    const token = getStoredToken()
    if (!token) {
      setBooting(false)
      return
    }
    api
      .me()
      .then((res) => {
        setUser(res.user)
        return api.getCart().then(setCart)
      })
      .catch(() => {
        setStoredToken(null)
      })
      .finally(() => setBooting(false))
  }, [])

  const handleAuth = async (u: User) => {
    setUser(u)
    try {
      setCart(await api.getCart())
    } catch {
      setCart(EMPTY_CART)
    }
  }

  const handleLogout = () => {
    setStoredToken(null)
    setUser(null)
    setCart(EMPTY_CART)
    setTab('chat')
  }

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Loading Twiggy Genie...
      </div>
    )
  }

  if (!user) return <AuthScreen onAuth={handleAuth} />

  const navItems: { id: Tab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'chat', label: 'Genie Chat', icon: <Sparkles className="h-4 w-4" />, badge: cart.item_count || undefined },
    { id: 'restaurants', label: 'Restaurants', icon: <Store className="h-4 w-4" /> },
    { id: 'orders', label: 'Orders', icon: <Package className="h-4 w-4" /> },
    { id: 'mcp', label: 'Profile & MCP', icon: <UserCog className="h-4 w-4" /> },
    { id: 'security', label: 'Security & Evals', icon: <ShieldCheck className="h-4 w-4" /> },
  ]

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Navbar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-3 px-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-orange-500 to-amber-500 text-white shadow-sm">
              <Sparkles className="h-4 w-4" />
            </div>
            <div className="leading-tight">
              <p className="text-sm font-extrabold tracking-tight text-slate-900">Twiggy Genie</p>
              <p className="text-[10px] font-medium text-slate-400">MCP Food AI</p>
            </div>
          </div>

          <nav className="flex items-center gap-1 overflow-x-auto">
            {navItems.map((n) => (
              <button
                key={n.id}
                type="button"
                onClick={() => setTab(n.id)}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  tab === n.id
                    ? 'bg-orange-500 text-white shadow-sm'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                {n.icon}
                <span className="hidden sm:inline">{n.label}</span>
                {n.badge ? (
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold ${
                      tab === n.id ? 'bg-white/25 text-white' : 'bg-orange-100 text-orange-700'
                    }`}
                  >
                    {n.badge}
                  </span>
                ) : null}
              </button>
            ))}
          </nav>

          <div className="flex items-center gap-2">
            <div className="hidden text-right leading-tight md:block">
              <p className="text-xs font-bold text-slate-800">{user.name}</p>
              <p className="text-[10px] text-slate-500">
                {user.city} · {user.diet}
                {user.allergens.length > 0 ? ` · no ${user.allergens.join('/')}` : ''}
              </p>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sign out"
              className="rounded-xl border border-slate-200 p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-4">
        {tab === 'chat' && (
          <GenieChatView
            user={user}
            cart={cart}
            onCartChange={setCart}
            onUserUpdate={setUser}
            onOrderPlaced={() => setTab('orders')}
          />
        )}
        {tab === 'restaurants' && <RestaurantsView user={user} onCartChange={setCart} />}
        {tab === 'orders' && <OrdersView />}
        {tab === 'mcp' && <ProfileMcpView user={user} onUserUpdate={setUser} />}
        {tab === 'security' && <SecurityEvalsView />}
      </main>
    </div>
  )
}

export default App
