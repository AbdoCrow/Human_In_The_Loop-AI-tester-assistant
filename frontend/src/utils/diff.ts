import type { DiffLine } from '../phase2Types'

/**
 * Turns unified-diff text (as in `proposed_unified_diff`) into numbered lines
 * for `DiffViewer`. Header lines (`---`, `+++`) are skipped; `@@` hunk headers
 * reset the line counters.
 */
export function parseUnifiedDiff(text: string): DiffLine[] {
  const lines: DiffLine[] = []
  let oldLine = 1
  let newLine = 1

  for (const raw of text.split('\n')) {
    if (raw.startsWith('---') || raw.startsWith('+++')) continue
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw)
    if (hunk) {
      oldLine = Number(hunk[1])
      newLine = Number(hunk[2])
      continue
    }
    if (raw.startsWith('+')) {
      lines.push({ kind: 'added', old_line_no: null, new_line_no: newLine++, text: raw.slice(1) })
    } else if (raw.startsWith('-')) {
      lines.push({ kind: 'removed', old_line_no: oldLine++, new_line_no: null, text: raw.slice(1) })
    } else if (raw.startsWith(' ')) {
      lines.push({ kind: 'context', old_line_no: oldLine++, new_line_no: newLine++, text: raw.slice(1) })
    }
  }
  return lines
}

export interface SideBySideRow {
  left: DiffLine | null
  right: DiffLine | null
}

/** Pairs removed/added runs so changed lines sit next to each other. */
export function toSideBySide(lines: DiffLine[]): SideBySideRow[] {
  const rows: SideBySideRow[] = []
  let index = 0
  while (index < lines.length) {
    const line = lines[index]
    if (line.kind === 'context') {
      rows.push({ left: line, right: line })
      index += 1
      continue
    }
    const removed: DiffLine[] = []
    const added: DiffLine[] = []
    while (index < lines.length && lines[index].kind !== 'context') {
      ;(lines[index].kind === 'removed' ? removed : added).push(lines[index])
      index += 1
    }
    for (let row = 0; row < Math.max(removed.length, added.length); row += 1) {
      rows.push({ left: removed[row] ?? null, right: added[row] ?? null })
    }
  }
  return rows
}
