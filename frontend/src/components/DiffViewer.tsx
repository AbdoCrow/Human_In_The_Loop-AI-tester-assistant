import { useState } from 'react'
import type { DiffLine } from '../phase2Types'
import { toSideBySide } from '../utils/diff'

interface DiffViewerProps {
  lines: DiffLine[]
  fromLabel: string
  toLabel: string
  /** Show the Unified / Side-by-side toggle. */
  allowSideBySide?: boolean
}

const markers = { context: ' ', added: '+', removed: '−' } as const

function lineNumber(value: number | null) {
  return <span className="diff-line-no">{value ?? ''}</span>
}

/** Colour-coded text diff: green added, red removed, grey context. */
export function DiffViewer({ lines, fromLabel, toLabel, allowSideBySide = true }: DiffViewerProps) {
  const [mode, setMode] = useState<'unified' | 'split'>('unified')
  const added = lines.filter((line) => line.kind === 'added').length
  const removed = lines.filter((line) => line.kind === 'removed').length

  return (
    <div className="diff-viewer">
      <div className="diff-toolbar">
        <span className="diff-labels">
          <strong>{fromLabel}</strong> → <strong>{toLabel}</strong>
          <span className="diff-stat diff-stat-added">+{added}</span>
          <span className="diff-stat diff-stat-removed">−{removed}</span>
        </span>
        {allowSideBySide && (
          <div className="segmented" role="group" aria-label="Diff layout">
            <button type="button" aria-pressed={mode === 'unified'} onClick={() => setMode('unified')}>
              Unified
            </button>
            <button type="button" aria-pressed={mode === 'split'} onClick={() => setMode('split')}>
              Side by side
            </button>
          </div>
        )}
      </div>

      {added + removed === 0 ? (
        <p className="diff-empty">These versions are identical.</p>
      ) : mode === 'unified' || !allowSideBySide ? (
        <pre className="diff-code" aria-label={`Changes from ${fromLabel} to ${toLabel}`}>
          {lines.map((line, index) => (
            <span key={index} className={`diff-line diff-${line.kind}`}>
              {lineNumber(line.old_line_no)}
              {lineNumber(line.new_line_no)}
              <span className="diff-marker" aria-hidden="true">{markers[line.kind]}</span>
              <span className="diff-text">{line.text || ' '}</span>
              {line.kind !== 'context' && (
                <span className="sr-only">{line.kind === 'added' ? ' (added)' : ' (removed)'}</span>
              )}
            </span>
          ))}
        </pre>
      ) : (
        <div className="diff-split" aria-label={`Side-by-side changes from ${fromLabel} to ${toLabel}`}>
          <pre className="diff-code">
            {toSideBySide(lines).map((row, index) => (
              <span key={index} className={`diff-line ${row.left ? `diff-${row.left.kind}` : 'diff-filler'}`}>
                {lineNumber(row.left?.old_line_no ?? null)}
                <span className="diff-text">{row.left?.text || ' '}</span>
              </span>
            ))}
          </pre>
          <pre className="diff-code">
            {toSideBySide(lines).map((row, index) => (
              <span key={index} className={`diff-line ${row.right ? `diff-${row.right.kind}` : 'diff-filler'}`}>
                {lineNumber(row.right?.new_line_no ?? null)}
                <span className="diff-text">{row.right?.text || ' '}</span>
              </span>
            ))}
          </pre>
        </div>
      )}
    </div>
  )
}
