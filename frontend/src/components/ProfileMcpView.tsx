import { useEffect, useState } from 'react'
import { Check, Copy, KeyRound, Save, Trash2 } from 'lucide-react'
import { api, getMcpEndpointUrl } from '../api'
import type { ApiTokenInfo, User } from '../types'

const ALLERGEN_OPTIONS = ['peanut', 'tree_nut', 'dairy', 'gluten', 'soy', 'egg', 'shellfish']
const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']

export function ProfileMcpView({ user, onUserUpdate }: { user: User; onUserUpdate: (u: User) => void }) {
  const [diet, setDiet] = useState(user.diet)
  const [allergens, setAllergens] = useState<string[]>(user.allergens)
  const [city, setCity] = useState(user.city)
  const [address, setAddress] = useState(user.address_label)
  const [budget, setBudget] = useState(user.max_budget ? String(user.max_budget) : '')
  const [savedMsg, setSavedMsg] = useState('')
  const [tokens, setTokens] = useState<ApiTokenInfo[]>([])
  const [newTokenName, setNewTokenName] = useState('Claude Desktop')
  const [justCreated, setJustCreated] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  const mcpUrl = getMcpEndpointUrl()

  useEffect(() => {
    api.listTokens().then((r) => setTokens(r.tokens)).catch(() => {})
  }, [])

  const toggleAllergen = (a: string) =>
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]))

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const res = await api.updateMe({
        diet,
        allergens,
        city,
        address_label: address,
        max_budget: budget ? Number(budget) : 0,
      })
      onUserUpdate(res.user)
      setSavedMsg('Profile saved! Guardrails & MCP tools now use your updated constraints.')
      setTimeout(() => setSavedMsg(''), 3500)
    } catch (err) {
      setSavedMsg(err instanceof Error ? err.message : 'Save failed')
    }
  }

  const handleCreateToken = async () => {
    const res = await api.createToken(newTokenName.trim() || 'MCP Client')
    setJustCreated(res.token)
    setTokens((prev) => [
      {
        id: res.id,
        name: res.name,
        token_prefix: res.token_prefix,
        is_active: true,
        created_at: res.created_at,
        last_used_at: null,
      },
      ...prev,
    ])
  }

  const handleRevoke = async (id: number) => {
    await api.revokeToken(id)
    setTokens((prev) => prev.map((t) => (t.id === id ? { ...t, is_active: false } : t)))
  }

  const copyText = (key: string, text: string) => {
    navigator.clipboard.writeText(text)
    setCopied(key)
    setTimeout(() => setCopied(null), 2000)
  }

  const sampleToken = justCreated || 'YOUR_MCP_TOKEN_HERE'
  const claudeSnippet = JSON.stringify(
    {
      mcpServers: {
        'twiggy-genie': {
          url: mcpUrl,
          headers: {
            Authorization: `Bearer ${sampleToken}`,
          },
        },
      },
    },
    null,
    2
  )

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      {/* Dietary profile */}
      <form onSubmit={handleSave} className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div>
          <h2 className="text-lg font-bold text-slate-900">Dietary Profile & Address</h2>
          <p className="text-xs text-slate-500">Enforced deterministically across both Genie Chat and external MCP clients.</p>
        </div>

        {savedMsg && <div className="rounded-xl bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-700">{savedMsg}</div>}

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">Diet</label>
            <select
              value={diet}
              onChange={(e) => setDiet(e.target.value as User['diet'])}
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            >
              <option value="veg">Vegetarian</option>
              <option value="jain">Jain (strict)</option>
              <option value="egg">Eggetarian</option>
              <option value="nonveg">Non-Veg</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600">City</label>
            <select
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
            >
              {CITIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">Delivery Address</label>
          <input
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-semibold text-slate-600">Saved Budget Limit (₹ total per order, optional)</label>
          <input
            type="number"
            min={0}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="e.g. 400"
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-semibold text-slate-600">Blocked Allergens</label>
          <div className="flex flex-wrap gap-2">
            {ALLERGEN_OPTIONS.map((a) => (
              <button
                type="button"
                key={a}
                onClick={() => toggleAllergen(a)}
                className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${
                  allergens.includes(a)
                    ? 'border-red-400 bg-red-50 text-red-700'
                    : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300'
                }`}
              >
                {a.replace('_', ' ')}
              </button>
            ))}
          </div>
        </div>

        <button
          type="submit"
          className="inline-flex items-center gap-2 rounded-xl bg-orange-500 px-4 py-2.5 text-sm font-semibold text-white hover:bg-orange-600"
        >
          <Save className="h-4 w-4" /> Save Preferences
        </button>
      </form>

      {/* MCP Tokens & Setup */}
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div>
          <h2 className="text-lg font-bold text-slate-900">Remote MCP Server Setup</h2>
          <p className="text-xs text-slate-500">
            Connect Claude Desktop, Cursor, MCP Inspector, or any Streamable HTTP client to your isolated Twiggy account.
          </p>
        </div>

        <div className="flex items-center justify-between gap-2 rounded-xl bg-slate-900 px-3.5 py-2.5 text-xs text-white">
          <code className="truncate">{mcpUrl}</code>
          <button
            type="button"
            onClick={() => copyText('url', mcpUrl)}
            className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-white/15 px-2 py-1 hover:bg-white/25"
          >
            {copied === 'url' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} Copy
          </button>
        </div>

        <div className="flex gap-2">
          <input
            value={newTokenName}
            onChange={(e) => setNewTokenName(e.target.value)}
            placeholder="Token label (e.g. Claude Desktop)"
            className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-sm"
          />
          <button
            type="button"
            onClick={handleCreateToken}
            className="inline-flex items-center gap-1.5 rounded-xl bg-orange-500 px-4 py-2 text-xs font-semibold text-white hover:bg-orange-600"
          >
            <KeyRound className="h-3.5 w-3.5" /> New Key
          </button>
        </div>

        {justCreated && (
          <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-xs text-emerald-900">
            <p className="font-bold">Copy this key now (stored hashed — shown once!):</p>
            <div className="mt-1.5 flex items-center gap-2">
              <code className="flex-1 break-all rounded bg-white px-2 py-1 font-mono">{justCreated}</code>
              <button
                type="button"
                onClick={() => copyText('tok', justCreated)}
                className="rounded-lg bg-emerald-600 px-2.5 py-1 font-semibold text-white"
              >
                {copied === 'tok' ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}

        <div>
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-600">MCP Client Config (JSON)</span>
            <button
              type="button"
              onClick={() => copyText('json', claudeSnippet)}
              className="inline-flex items-center gap-1 text-xs font-semibold text-orange-600 hover:text-orange-700"
            >
              {copied === 'json' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} Copy JSON
            </button>
          </div>
          <pre className="overflow-x-auto rounded-xl bg-slate-900 p-3 font-mono text-[11px] text-emerald-300">
            {claudeSnippet}
          </pre>
        </div>

        <div className="space-y-2 border-t border-slate-100 pt-3">
          <p className="text-xs font-semibold text-slate-600">Your Personal API Keys</p>
          {tokens.length === 0 ? (
            <p className="text-xs text-slate-400">No keys created yet.</p>
          ) : (
            tokens.map((t) => (
              <div
                key={t.id}
                className="flex items-center justify-between rounded-xl border border-slate-100 px-3 py-2 text-xs"
              >
                <div>
                  <span className="font-semibold text-slate-800">{t.name}</span>{' '}
                  <code className="text-slate-400">{t.token_prefix}…</code>
                </div>
                {t.is_active ? (
                  <button
                    type="button"
                    onClick={() => handleRevoke(t.id)}
                    className="inline-flex items-center gap-1 text-red-600 hover:text-red-700"
                  >
                    <Trash2 className="h-3 w-3" /> Revoke
                  </button>
                ) : (
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] text-slate-400">Revoked</span>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
