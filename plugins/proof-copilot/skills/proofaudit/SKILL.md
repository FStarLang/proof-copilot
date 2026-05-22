---
name: proofaudit
description: Audit an F* codebase for dead lemmas, verbose proofs, and duplication — then fix them
tools: Bash, Read, Edit, Write, Glob, Grep, Agent
---

## Invocation

This skill is used when:
- Auditing an F* or Pulse codebase for code quality issues
- Removing dead (unreferenced) lemmas or definitions
- Simplifying verbose proof patterns (long assert chains, excessive calc blocks)
- Eliminating duplicated proof blocks
- Cleaning up a codebase after refactoring

## Prerequisites

The `fstar-audit` Rust binary provides fast static analysis. Build it if not available:

```bash
# Clone and build (one-time)
if [ ! -f ./fstar-audit ]; then
  git clone https://github.com/FStarLang/fstar-audit /tmp/fstar-audit
  cd /tmp/fstar-audit && cargo build --release
  cp target/release/fstar-audit .
  cd -
fi
```

If `cargo` is not available or the build fails, the skill can fall back to manual
grep-based analysis (slower but functional).

## Workflow

### Phase 1: Prepass — Static Analysis

Run the prepass to identify all findings:

```bash
# Full analysis with JSON output
./fstar-audit prepass /path/to/repo --top N

# With F* compiler-verified dead definitions (higher precision)
./fstar-audit prepass /path/to/repo --top N --fstar-exe /path/to/fstar.exe
```

The prepass produces a JSON manifest with three finding types:

| Finding | Description | Confidence |
|---------|-------------|------------|
| `dead_lemma` | Top-level definition not exported via `.fsti` and unreferenced in repo | medium–high |
| `verbose_proof` | Chain of 5+ asserts, excessive calc blocks, manual witnesses | high |
| `duplication` | Repeated proof blocks (≥4 lines, ≥100 chars) | medium |

### Phase 2: Triage — Plan Changes

Review findings before acting:

```bash
# Get per-file targets with tier routing
./fstar-audit targets /path/to/repo --top N
```

For each file, decide what to address:
1. **Dead lemmas**: Safe to delete if not exported in `.fsti`
2. **Verbose proofs**: Simplify assert chains, extract helper lemmas
3. **Duplication**: Extract shared proof helpers

### Phase 3: Implement — One File at a Time

For each target file, apply changes incrementally:

1. Read the `.fsti` interface — never delete anything exported there
2. For each dead lemma:
   - Grep the repo to confirm it's truly unreferenced
   - Delete the definition
3. For each verbose proof:
   - Try removing redundant intermediate assertions
   - Extract repeated proof patterns into helper lemmas
   - Consider `calc` blocks for algebraic reasoning chains
4. After each change, verify:

```bash
fstar.exe --lax --admit_smt_queries true \
  $(find . -name '*.fst' -o -name '*.fsti' | xargs -n1 dirname | sort -u | sed 's/^/--include /') \
  <file.fst>
```

5. If verification fails, revert that change and move on

### Phase 4: Review — Verify and Iterate

After all changes:

```bash
# Verify all modified files
./fstar-audit verify /path/to/repo --fstar-exe /path/to/fstar.exe

# Re-run prepass to measure progress
./fstar-audit prepass /path/to/repo --top N
```

If verification failures remain:
1. Read the error output carefully
2. Identify the minimal fix — prefer surgical repair over wholesale revert
3. Use the `proofdebugging` skill if the error is complex
4. Use the `fstarverifier` skill for error interpretation

### Phase 5: Fleet Mode — Parallel Audit (optional)

For large codebases, spawn sub-agents to work in parallel. Each agent is scoped
to a single `.fst` file — safe because `.fsti` interfaces are immutable:

```
Launch sub-agents for each target file. Each agent:
1. Reads its assigned .fst file and its .fsti interface
2. Applies findings from the prepass
3. Verifies with fstar.exe --lax after each change
4. Reverts changes that break type-checking
```

Use the `Agent` tool to spawn sub-agents. Each sub-agent receives:
- The file path and its interface
- The findings for that file (from `./fstar-audit prompt <repo> <file> --role implement`)
- The verification command

## Rules

1. **Never modify `.fsti` files** — interfaces are the contract
2. **Never introduce `admit()` or `assume()`**
3. **Verify after every change** — one change at a time
4. **Revert on failure** — `git checkout -- <file>` if verification fails
5. **Log reverts** — note which finding was being addressed and why it failed
6. **Grep before deleting** — confirm the symbol is truly unreferenced
7. **Preserve semantics** — dead code removal is safe; proof simplification must not weaken guarantees

## Manual Fallback (without fstar-audit binary)

If the Rust binary is unavailable, perform the analysis manually:

```bash
# Find dead lemmas: definitions in .fst not in .fsti and not grep'd elsewhere
for f in *.fst; do
  fsti="${f}i"
  [ -f "$fsti" ] || continue
  grep -oP '^(let|val)\s+\K\w+' "$f" | while read sym; do
    grep -q "$sym" "$fsti" && continue      # exported
    count=$(grep -rl "$sym" . --include='*.fst' --include='*.fsti' | wc -l)
    [ "$count" -le 1 ] && echo "DEAD: $sym in $f"
  done
done

# Find long assert chains
grep -n 'assert\|assert_norm' *.fst | awk -F: '{print $1, $2}' | sort | uniq -c | sort -rn

# Find duplicated blocks
# (manual inspection required)
```
