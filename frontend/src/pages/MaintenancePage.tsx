/**
 * Phase 2 Assisted Maintenance Page starter.
 *
 * Owner: Member 4 (Frontend User Interface, Diff/Telemetry & End-to-End Testing Lead)
 *
 * TODO(Member 4):
 * - Add "Rescan Target Website" action (with optional modified URL input for v2 testing).
 * - Render Locator Diff Table (`unchanged`, `locator_changed_clear`, `ambiguous`, `removed`)
 *   with similarity signal breakdown.
 * - Render interactive Ambiguity Resolver with clickable candidate cards when ambiguous.
 * - Render inline repair diff + explicit "Approve & Apply Repair" gate (separate from rerun approval).
 */

interface MaintenancePageProps {
  sessionId: string | null
}

export default function MaintenancePage({ sessionId }: MaintenancePageProps) {
  return (
    <section className="phase2-placeholder" aria-label="Assisted maintenance">
      <h2>Assisted Maintenance</h2>
      <p>
        TODO(Member 4): Build website rescan comparison, ambiguity candidate selector,
        and evidence-backed repair approval flow for session {sessionId ?? 'none'}.
      </p>
    </section>
  )
}
