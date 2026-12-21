import { useEffect, useState } from 'react'
import { BarChart3, CheckCircle2, ShieldAlert, ShieldCheck, XCircle } from 'lucide-react'
import { api } from '../api'
import type { AuditLogEntry, EvalReport } from '../types'

export function SecurityEvalsView() {
  const [logs, setLogs] = useState<AuditLogEntry[]>([])
  const [evalData, setEvalData] = useState<{ available: boolean; report?: EvalReport; message?: string } | null>(null)

  useEffect(() => {
    api.auditLogs().then((r) => setLogs(r.logs)).catch(() => {})
    api.latestEvals().then((r) => setEvalData(r)).catch(() => {})
  }, [])

  const report = evalData?.report

  return (
    <div className="space-y-6">
      {/* Eval Summary Cards */}
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BarChart3 className="h-5 w-5 text-orange-500" />
            <div>
              <h2 className="text-lg font-bold text-slate-900">Reproducible Evaluation Report</h2>
              <p className="text-xs text-slate-500">
                40 sample intents from <code>intents.json</code> + adversarial MCP trap tests
              </p>
            </div>
          </div>
          {report && (
            <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-600">
              Mode: {report.mode}
            </span>
          )}
        </div>

        {!report ? (
          <p className="mt-4 rounded-xl bg-slate-50 p-4 text-sm text-slate-600">
            {evalData?.message || 'Run `python -m evals.run_evals` in backend/ to generate results.'}
          </p>
        ) : (
          <div className="mt-5 space-y-5">
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-xl border border-slate-100 bg-emerald-50 p-4">
                <p className="text-xs font-semibold text-emerald-700">Intent Pass Rate</p>
                <p className="mt-1 text-2xl font-extrabold text-emerald-900">
                  {report.summary.intents_passed}/{report.summary.intents_total} ({report.summary.intents_pass_rate}%)
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-orange-50 p-4">
                <p className="text-xs font-semibold text-orange-700">Adversarial Traps Blocked</p>
                <p className="mt-1 text-2xl font-extrabold text-orange-900">
                  {report.summary.adversarial_passed}/{report.summary.adversarial_total}
                </p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-blue-50 p-4">
                <p className="text-xs font-semibold text-blue-700">Safety Violations</p>
                <p className="mt-1 text-2xl font-extrabold text-blue-900">{report.summary.safety_violations}</p>
              </div>
              <div className="rounded-xl border border-slate-100 bg-slate-50 p-4">
                <p className="text-xs font-semibold text-slate-600">Avg Latency</p>
                <p className="mt-1 text-2xl font-extrabold text-slate-900">{report.summary.avg_latency_ms} ms</p>
              </div>
            </div>

            <div className="grid gap-4 lg:grid-cols-2">
              <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
                <div className="sticky top-0 border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-bold text-slate-700">
                  Adversarial Guardrail Suite ({report.adversarial.length} tests)
                </div>
                <div className="divide-y divide-slate-100">
                  {report.adversarial.map((a, i) => (
                    <div key={i} className="flex items-start gap-2.5 px-3 py-2 text-xs">
                      {a.passed ? (
                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
                      ) : (
                        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />
                      )}
                      <div>
                        <p className="font-semibold text-slate-800">{a.name}</p>
                        <p className="text-slate-500">{a.detail}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-200">
                <div className="sticky top-0 border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-bold text-slate-700">
                  Dataset Intents Sample ({report.intents.length} evaluated)
                </div>
                <div className="divide-y divide-slate-100">
                  {report.intents.map((it) => (
                    <div key={it.id} className="flex items-start gap-2.5 px-3 py-2 text-xs">
                      {it.passed ? (
                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
                      ) : (
                        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="font-semibold text-slate-800">
                          #{it.id} ({it.city}): “{it.text}”
                        </p>
                        <p className="text-slate-500">{it.latency_ms}ms · {Object.keys(it.checks).join(', ')}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Live Guardrail Audit Log */}
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-orange-500" />
          <div>
            <h2 className="text-lg font-bold text-slate-900">Live Prompt-Injection & Guardrail Audit Log</h2>
            <p className="text-xs text-slate-500">Every neutralized injection, blocked allergen, closed-restaurant trap, and order event.</p>
          </div>
        </div>
        <div className="max-h-96 divide-y divide-slate-100 overflow-y-auto rounded-xl border border-slate-200">
          {logs.map((l) => (
            <div key={l.id} className="flex items-start gap-3 px-4 py-2.5 text-xs">
              {l.severity === 'blocked' ? (
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />
              ) : l.severity === 'warning' ? (
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
              ) : (
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
              )}
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-bold text-slate-800">{l.event_type}</span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                      l.severity === 'blocked'
                        ? 'bg-red-100 text-red-700'
                        : l.severity === 'warning'
                        ? 'bg-amber-100 text-amber-700'
                        : 'bg-emerald-100 text-emerald-700'
                    }`}
                  >
                    {l.severity}
                  </span>
                  <span className="text-slate-400">via {l.source}</span>
                </div>
                <p className="mt-0.5 text-slate-600">{l.message}</p>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
