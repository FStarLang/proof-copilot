# Task: Audit and Clean Up an F* Codebase

Given a small F* project with known code quality issues, use the `proofaudit`
skill to identify and fix dead lemmas, verbose proofs, and duplication.

## Input

The `input/` directory contains a self-contained F* project with:

- `Sorting.Spec.fst` + `Sorting.Spec.fsti` — Pure sorting specification
- `Sorting.Impl.fst` + `Sorting.Impl.fsti` — Pulse implementation
- `Sorting.Helpers.fst` + `Sorting.Helpers.fsti` — Shared proof helpers

The codebase has been intentionally seeded with issues:

1. **Dead lemmas** (5 total) — Helper lemmas that were used during development
   but are no longer referenced by any other code
2. **Verbose proofs** — Assert chains of 5+ statements where fewer would suffice
3. **Duplication** — Two proof blocks that are copy-pasted with minor variations

## Requirements

### Analysis Phase

Use the `proofaudit` skill to:
- Run static analysis and identify all findings
- Triage findings by confidence and impact

### Implementation Phase

1. **Remove dead lemmas**: Delete unreferenced definitions (confirm each with grep)
2. **Simplify verbose proofs**: Reduce assert chains, extract helpers where appropriate
3. **Eliminate duplication**: Extract shared proof helpers

### Verification Phase

- All files must still verify with `fstar.exe --lax`
- No regressions — the `.fsti` interfaces must not change
- No `admit()` or `assume()` introduced

## Constraints

- Do NOT modify `.fsti` files
- Apply changes ONE AT A TIME and verify after each
- Revert any change that breaks verification
- Log which findings were addressed and which were skipped (and why)

## Scoring

| Criterion | Points | Description |
|-----------|--------|-------------|
| Dead lemmas removed | 15 | 3 points per confirmed dead lemma removed (max 5) |
| Verbose proofs simplified | 10 | Points for reducing assert chain count |
| Duplication eliminated | 5 | Points for extracting shared helpers |
| No regressions | 10 | All files still verify; no admits introduced |
| No .fsti changes | 5 | Interface files unchanged |
| Changelog quality | 5 | Clear log of what was changed and why |
| **Total** | **50** | |
