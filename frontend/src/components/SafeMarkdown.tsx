import React from 'react'

/** Minimal, safe Markdown renderer for Genie messages (bold, code, bullets, newlines). */
export function SafeMarkdown({ text }: { text: string }) {
  const lines = text.split('\n')

  const renderInline = (line: string, keyPrefix: string) => {
    const parts = line.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g)
    return parts.map((part, idx) => {
      if (part.startsWith('**') && part.endsWith('**')) {
        return (
          <strong key={`${keyPrefix}-${idx}`} className="font-semibold text-slate-900">
            {part.slice(2, -2)}
          </strong>
        )
      }
      if (part.startsWith('`') && part.endsWith('`')) {
        return (
          <code
            key={`${keyPrefix}-${idx}`}
            className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[12px] text-orange-700"
          >
            {part.slice(1, -1)}
          </code>
        )
      }
      if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
        return (
          <em key={`${keyPrefix}-${idx}`} className="italic text-slate-600">
            {part.slice(1, -1)}
          </em>
        )
      }
      return <React.Fragment key={`${keyPrefix}-${idx}`}>{part}</React.Fragment>
    })
  }

  return (
    <div className="space-y-1.5 text-sm leading-relaxed text-slate-700">
      {lines.map((line, i) => {
        const trimmed = line.trim()
        if (!trimmed) return <div key={i} className="h-1" />
        if (trimmed.startsWith('- ') || trimmed.startsWith('• ')) {
          return (
            <div key={i} className="flex gap-2 pl-1">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-orange-500" />
              <span>{renderInline(trimmed.slice(2), `li-${i}`)}</span>
            </div>
          )
        }
        return <p key={i}>{renderInline(line, `p-${i}`)}</p>
      })}
    </div>
  )
}
