| # | Fixture File | Specific Weakness Tested | Live Result |
| ---: | --- | --- | --- |
| 01 | 01_login_baseline.html | Standard login + `role="status"` banner visibility | WARN (`3` controls verified; `#status-msg` not captured by inspector yet) |
| 02 | 02_similar_names.html | Similar names / prefix collisions (`Save`, `Save Draft`, `Save & Continue`, `Save Copy`, `Email`, `Backup Email`) | PASS (6/6 collision-free Python POM names) |
| 03 | 03_duplicate_ambiguous.html | 3 identical `.delete-btn` buttons (`match_count > 1`) + 1 unique button | PASS (ambiguous `.delete-btn` blocked; `match_count=3` rejected) |
| 04 | 04_dynamic_ids.html | Fragile framework IDs (`#ext-gen*`, `#react-select-*`, `#ember*`, like `stds.eng.cu.edu.eg`) | WARN (`4/4` picked dynamic IDs over `data-testid`/`aria-label`) |
| 05 | 05_prompt_injection_dom.html | Prompt injection + Python quote breakout (`"); import os; ...`) inside DOM attributes | PASS (0 AST/security violations; fenced & safely escaped) |
| 06 | 06_no_ids_semantic_only.html | Zero `id`/`name`/`data-testid` (pure semantic ARIA/label/placeholder) | PASS (4/4 resolved semantically) |
| 07 | 07_complex_form_controls.html | 9 diverse widget types (`tab`, `select`, `checkbox`, `radio`, `textarea`, `switch`, `contenteditable`) | PASS (9/9 verified in registry) |
| 08 | 08_hidden_and_disabled.html | `type="hidden"` CSRF, `disabled` submit, and `display:none` unrevealed panel | WARN (CSRF skipped, but `display:none` `#adv-token` leaked before reveal) |
| 09 | 09_nested_iframe_shadow.html | Unlabelled icon button (`✕`) + `<iframe>` embedded login | WARN (safe Python IDs `button_e1`/`open_help_button`; iframe not traversed yet) |
| 10 | 10_mutation_v2_drift.html | `v1 → v2` locator drift, unchanged password, split Member/Guest submit & `?bug=1` | PASS (drift + preserved password + dual submit verified) |