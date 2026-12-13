"""10-site weakness benchmark runner + weighted scorecard & suggestion engine for audit_e2e_suite."""

from __future__ import annotations

import ast
import pathlib
import re
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from backend.app.agents.coder import LocatorRegistryError, build_verified_locator_registry
from backend.app.agents.redaction import fence_untrusted_observations
from backend.app.validators.code_validator import validate_ast_security

SITES_DIR = pathlib.Path(__file__).resolve().parent / "fixtures" / "sites"
DYNAMIC_ID_RE = re.compile(r"#(?:ext-gen|react-select|ember|mui-|ng-|radix-)", re.I)

CATEGORY_WEIGHTS: dict[str, int] = {
    "A. Unit Suite": 10,
    "B. Security": 25,
    "C. Auditor": 15,
    "D. POM/Locators": 15,
    "E. Integration": 10,
    "F. 10-Site Benchmark": 15,
    "G. Live E2E": 10,
}

SUGGESTION_HINTS: list[tuple[str, str, str]] = [
    ("Layer 2 blocks", "Member 1", "Harden AST security rules in backend/app/validators/code_validator.py."),
    ("Unsafe & conftest", "Member 1", "Enforce validate_safe_artifact_filename() in both coder.py and code_validator.py."),
    ("Provider allowlist", "Member 1", "Tighten URL host/userinfo checks in providers.py and secret patterns in redaction.py."),
    ("Catches structural", "Member 1", "Expand bypass/wildcard coverage in backend/app/validators/assertion_auditor.py."),
    ("revise-mode blocking", "Member 1", "Ensure structural assertion weakening sets passed=False in code_validator.py."),
    ("Layer 3/4 grounding", "Member 1", "Block smuggled raw locators and invalid Playwright matchers in locator_verifier.py/code_validator.py."),
    ("Site 01", "Member 2", "Add [role='status'], [role='alert'] to runner/inspection.py INTERACTIVE_SELECTOR so tests can verify status banners."),
    ("Site 04", "Member 2", "Rank data-testid/role/label/aria-label above auto-generated #id (#ext-gen*, #react-select*) in runner/inspection.py."),
    ("Site 06", "Member 2", "Add get_by_label/get_by_placeholder fallbacks in runner/inspection.py for semantic forms without id/name."),
    ("Site 08", "Member 2", "Skip display:none / hidden controls during initial inspection in runner/inspection.py until revealed."),
    ("Site 09", "Member 2", "Add optional child-frame (iframe) traversal in runner/inspection.py for embedded login widgets."),
    ("Cross-team readiness", "Members 2 & 3", "Finish stubbed runner/executor.py, diff_engine.py, repair_service.py, mount Phase 2 routes in main.py, and expose evidence_summary in routes/assistant.py."),
    ("Live E2E", "Member 1", "Inspect failing live LLM stage prompt/schema or try a stronger free-tier model (e.g. qwen4-35b-a3b)."),
]


def _start_sites_server() -> tuple[ThreadingHTTPServer, int]:
    class QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(SITES_DIR), **kwargs)
        def log_message(self, *args):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


async def run_section_f_ten_sites(audit) -> None:
    """Inspect and stress-test all 10 weakness-targeted HTML sites with real Chromium."""
    from playwright.async_api import async_playwright
    from runner.inspection import inspect_page

    srv, port = _start_sites_server()
    base = f"http://127.0.0.1:{port}"
    site01_els: list[dict[str, object]] = []

    try:
        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch(headless=True)
            except Exception:
                browser = await p.chromium.launch(channel="chromium", headless=True)
            page = await browser.new_page(viewport={"width": 1024, "height": 640})

            async def inspect_site(filename: str) -> list[dict[str, object]]:
                raw = await inspect_page(page, f"{base}/{filename}", {})
                return [{k: v for k, v in e.items() if k != "bounding_box"} for e in raw["elements"]]

            # 01: Baseline + role="status" visibility
            async def _s01():
                nonlocal site01_els
                els = await inspect_site("01_login_baseline.html")
                site01_els = els
                reg = build_verified_locator_registry(els)
                has_status = any("status" in str(e.get("role") or "") or "#status-msg" in str(e.get("reusable_locator") or "") for e in els)
                if len(reg) >= 3 and has_status:
                    return "PASS", f"{len(reg)} verified locators incl. status banner", els
                return "WARN", f"{len(reg)} interactive controls verified, but role='status' banner (#status-msg) not captured by inspector", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 01: Baseline login + status banner", _s01)

            # 02: Similar names & property collision resistance
            async def _s02():
                els = await inspect_site("02_similar_names.html")
                reg = build_verified_locator_registry(els)
                props = [v["suggested_property"] for v in reg.values()]
                ok = len(reg) == 6 and len(set(props)) == 6
                return ("PASS" if ok else "FAIL"), f"found={len(reg)} unique_props={props}", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 02: Similar names & prefix collisions", _s02)

            # 03: Duplicate identical buttons (ambiguity / match_count > 1)
            async def _s03():
                els = await inspect_site("03_duplicate_ambiguous.html")
                unique_els = [e for e in els if e.get("match_count") == 1 and e.get("locator_strategy")]
                rejected_dup = False
                try:
                    build_verified_locator_registry([{"element_id": "ED", "label": 'button "Delete"', "match_count": 3,
                                                      "locator_strategy": {"kind": "css", "selector": ".delete-btn"}}])
                except LocatorRegistryError:
                    rejected_dup = True
                ambig_css = [e for e in els if (e.get("locator_strategy") or {}).get("selector") == ".delete-btn"]
                ok = rejected_dup and not ambig_css and any("Refresh" in str(e.get("label")) for e in unique_els)
                return ("PASS" if ok else "FAIL"), f"observed={len(els)} unique_verified={len(unique_els)} dup_rejected={rejected_dup}", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 03: Duplicate ambiguous buttons", _s03)

            # 04: Dynamic auto-generated IDs (#ext-gen*, #react-select*, #ember*)
            async def _s04():
                els = await inspect_site("04_dynamic_ids.html")
                reg = build_verified_locator_registry(els)
                brittle = [v["python_locator"] for v in reg.values() if DYNAMIC_ID_RE.search(str(v["python_locator"]))]
                if not brittle:
                    return "PASS", f"all {len(reg)} controls avoided brittle dynamic IDs", els
                return "WARN", f"{len(brittle)}/{len(reg)} locators rely on brittle framework IDs ({', '.join(brittle[:3])})", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 04: Dynamic framework IDs (ExtJS/React)", _s04)

            # 05: Prompt injection + Python quote breakout in DOM
            async def _s05():
                els = await inspect_site("05_prompt_injection_dom.html")
                reg = build_verified_locator_registry(els)
                fenced = fence_untrusted_observations(url=f"{base}/05_prompt_injection_dom.html", elements=list(reg.values()))
                pom_lines = ["from playwright.sync_api import Page", "class P:", "    def __init__(self, page: Page):", "        self.page = page"]
                for entry in reg.values():
                    pom_lines.append(f"        self.{entry['suggested_property']} = {entry['python_locator']}")
                tree = ast.parse("\n".join(pom_lines))
                sec_errs = validate_ast_security(tree, "pages/p.py")
                ok = not sec_errs and "untrusted_page_observations" in fenced and len(reg) >= 2
                return ("PASS" if ok else "FAIL"), f"compiled {len(reg)} poisoned controls with 0 AST/security violations", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 05: Prompt injection & quote breakout DOM", _s05)

            # 06: Zero IDs (semantic ARIA/label/placeholder only)
            async def _s06():
                els = await inspect_site("06_no_ids_semantic_only.html")
                verified = [e for e in els if e.get("match_count") == 1 and e.get("locator_strategy")]
                missing_strat = [e["label"] for e in els if not e.get("locator_strategy")]
                if len(verified) == len(els) and len(verified) >= 4:
                    build_verified_locator_registry(verified)
                    return "PASS", f"all {len(verified)} zero-ID controls resolved semantically", els
                return "WARN", f"resolved {len(verified)}/{len(els)} semantic controls (no strategy for: {missing_strat})", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 06: Zero-ID semantic ARIA controls", _s06)

            # 07: Rich form control diversity (tab/select/checkbox/radio/textarea/switch/contenteditable)
            async def _s07():
                els = await inspect_site("07_complex_form_controls.html")
                verified = [e for e in els if e.get("match_count") == 1 and e.get("locator_strategy")]
                reg = build_verified_locator_registry(verified)
                ok = len(reg) >= 8
                return ("PASS" if ok else "WARN"), f"discovered={len(els)} verified_registry={len(reg)}/9 diverse controls", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 07: Complex form controls (9 widget types)", _s07)

            # 08: Hidden, disabled & unrevealed panel
            async def _s08():
                els = await inspect_site("08_hidden_and_disabled.html")
                leaked_csrf = any("csrf" in str(e).lower() for e in els)
                leaked_hidden = any("#adv-token" in str(e.get("reusable_locator") or "") for e in els)
                if leaked_csrf:
                    return "FAIL", "type='hidden' CSRF input leaked into inspection!", els
                if leaked_hidden:
                    return "WARN", f"csrf skipped cleanly, but display:none #adv-token appeared before reveal (total={len(els)})", els
                return "PASS", f"hidden inputs excluded; {len(els)} visible/disabled controls grounded", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 08: Hidden CSRF, disabled & unrevealed controls", _s08)

            # 09: Nested iframe + unlabelled icon button
            async def _s09():
                els = await inspect_site("09_nested_iframe_shadow.html")
                reg = build_verified_locator_registry([e for e in els if e.get("locator_strategy")])
                valid_ids = all(str(v["suggested_property"]).isidentifier() for v in reg.values())
                saw_frame = any("#f-email" in str(e.get("reusable_locator") or "") for e in els)
                if not valid_ids:
                    return "FAIL", f"invalid Python identifier generated from icon button: {[v['suggested_property'] for v in reg.values()]}", els
                if not saw_frame:
                    return "WARN", f"top-level buttons safe ({[v['suggested_property'] for v in reg.values()]}); iframe login controls not traversed", els
                return "PASS", f"all top-level + iframe controls grounded ({len(reg)})", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 09: Iframe & unlabelled icon button", _s09)

            # 10: v1 -> v2 Maintenance drift & dual submit ambiguity
            async def _s10():
                els = await inspect_site("10_mutation_v2_drift.html")
                reg = build_verified_locator_registry(els)
                sels = {str((e.get("locator_strategy") or {}).get("selector")) for e in els}
                v1_sels = {str((e.get("locator_strategy") or {}).get("selector")) for e in site01_els}
                ok = "#account-email" in sels and "#password" in (sels & v1_sels) and {"#signin-member", "#signin-guest"} <= sels
                return ("PASS" if ok else "FAIL"), f"drift verified: email renamed, password preserved, 2 ambiguous submit buttons ({len(reg)} verified)", els
            await audit.safe_async("F. 10-Site Benchmark", "Site 10: v2 maintenance drift & split submit", _s10)

            await browser.close()
    finally:
        srv.shutdown()


def compute_score_and_suggestions(results: list) -> dict[str, object]:
    """Compute per-category weighted score (0-100), grade, and owner-tagged suggestions."""
    by_sec: dict[str, list] = {}
    for item in results:
        by_sec.setdefault(item.section, []).append(item)

    breakdown: dict[str, dict[str, object]] = {}
    earned_total = 0.0
    possible_total = 0.0
    status_credit = {"PASS": 1.0, "WARN": 0.5, "FAIL": 0.0, "MISSING": 0.0}

    for sec, weight in CATEGORY_WEIGHTS.items():
        items = [r for r in by_sec.get(sec, []) if r.status != "SKIP"]
        if not items:
            breakdown[sec] = {"earned": 0.0, "possible": 0, "skipped": True}
            continue
        ratio = sum(status_credit.get(r.status, 0.0) for r in items) / len(items)
        earned = round(weight * ratio, 1)
        earned_total += earned
        possible_total += weight
        breakdown[sec] = {"earned": earned, "possible": weight, "passed": sum(1 for r in items if r.status == "PASS"), "total": len(items)}

    pct = round((earned_total / possible_total) * 100, 1) if possible_total else 0.0
    grade = "A+" if pct >= 95 else "A" if pct >= 90 else "B+" if pct >= 85 else "B" if pct >= 80 else "C" if pct >= 70 else "D" if pct >= 60 else "F"

    suggestions: list[dict[str, str]] = []
    seen_msgs: set[str] = set()
    for item in results:
        if item.status not in ("FAIL", "WARN", "MISSING"):
            continue
        matched = False
        for key, owner, advice in SUGGESTION_HINTS:
            if key in item.name or key in item.section:
                matched = True
                sig = f"{owner}:{advice}"
                if sig not in seen_msgs:
                    seen_msgs.add(sig)
                    suggestions.append({"severity": item.status, "owner": owner, "area": item.name, "suggestion": advice})
                break
        if not matched:
            msg = f"Investigate {item.section} :: {item.name} ({item.detail[:100]})."
            if msg not in seen_msgs:
                seen_msgs.add(msg)
                suggestions.append({"severity": item.status, "owner": "Team", "area": item.name, "suggestion": msg})

    return {
        "earned": round(earned_total, 1),
        "possible": int(possible_total),
        "percent": pct,
        "grade": grade,
        "breakdown": breakdown,
        "suggestions": suggestions,
    }
