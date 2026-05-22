#!/usr/bin/env bash
# Evaluator for task_proof_audit
set -euo pipefail
source "$(dirname "$0")/../lib/common.sh"

TASK_NAME="${TASK_NAME:-task_proof_audit}"
WORKSPACE="${WORKSPACE:-.}"
INPUT_DIR="$(dirname "$0")/input"

# ── Helpers ──────────────────────────────────────────────────────────

# Count dead lemma candidates in a file (definitions in .fst not in .fsti, not referenced elsewhere)
count_dead_lemmas() {
    local dir="$1"
    local count=0
    for f in "$dir"/*.fst; do
        [ -f "$f" ] || continue
        local fsti="${f}i"
        [ -f "$fsti" ] || continue
        while IFS= read -r sym; do
            [ -z "$sym" ] && continue
            grep -q "\b${sym}\b" "$fsti" && continue  # exported
            local refs
            refs=$(grep -rl "\b${sym}\b" "$dir" --include='*.fst' --include='*.fsti' 2>/dev/null | wc -l)
            if [ "$refs" -le 1 ]; then
                count=$((count + 1))
            fi
        done < <(grep -oP '^(?:let|val)\s+(?:rec\s+)?\K\w[\w'\'']*' "$f" 2>/dev/null)
    done
    echo "$count"
}

# Count assert chains (runs of 5+ asserts within 20 lines of each other)
count_assert_chains() {
    local dir="$1"
    local chains=0
    for f in "$dir"/*.fst; do
        [ -f "$f" ] || continue
        local prev=0 run=1
        while IFS= read -r linenum; do
            if [ $prev -gt 0 ] && [ $((linenum - prev)) -le 20 ]; then
                run=$((run + 1))
            else
                [ $run -ge 5 ] && chains=$((chains + 1))
                run=1
            fi
            prev=$linenum
        done < <(grep -nE '\b(assert|assert_norm)\b' "$f" | cut -d: -f1)
        [ $run -ge 5 ] && chains=$((chains + 1))
    done
    echo "$chains"
}

# ── Scoring ──────────────────────────────────────────────────────────

# Dead lemmas removed (15 points, 3 per lemma, max 5)
dead_before=$(count_dead_lemmas "$INPUT_DIR")
dead_after=$(count_dead_lemmas "$WORKSPACE")
dead_removed=$((dead_before - dead_after))
[ $dead_removed -lt 0 ] && dead_removed=0
[ $dead_removed -gt 5 ] && dead_removed=5
dead_score=$((dead_removed * 3))
record_score "$TASK_NAME" "dead-lemmas-removed" "$dead_score" 15 \
    "removed $dead_removed (before=$dead_before after=$dead_after)"

# Verbose proofs simplified (10 points)
chains_before=$(count_assert_chains "$INPUT_DIR")
chains_after=$(count_assert_chains "$WORKSPACE")
chains_removed=$((chains_before - chains_after))
[ $chains_removed -lt 0 ] && chains_removed=0
verbose_score=0
if [ $chains_before -gt 0 ]; then
    pct=$((chains_removed * 100 / chains_before))
    if [ $pct -ge 80 ]; then verbose_score=10
    elif [ $pct -ge 50 ]; then verbose_score=7
    elif [ $pct -ge 25 ]; then verbose_score=4
    elif [ $pct -gt 0 ]; then verbose_score=2
    fi
fi
record_score "$TASK_NAME" "verbose-simplified" "$verbose_score" 10 \
    "chains before=$chains_before after=$chains_after"

# Duplication eliminated (5 points) — check if duplicated blocks were reduced
# Simple heuristic: fewer total non-blank lines without losing functionality
lines_before=0; lines_after=0
for f in "$INPUT_DIR"/*.fst; do [ -f "$f" ] && lines_before=$((lines_before + $(grep -c '.' "$f"))); done
for f in "$WORKSPACE"/*.fst; do [ -f "$f" ] && lines_after=$((lines_after + $(grep -c '.' "$f"))); done
dup_score=0
if [ $lines_after -lt $lines_before ] && [ $dead_removed -ge 0 ]; then
    reduction=$((lines_before - lines_after))
    if [ $reduction -ge 20 ]; then dup_score=5
    elif [ $reduction -ge 10 ]; then dup_score=3
    elif [ $reduction -ge 5 ]; then dup_score=1
    fi
fi
record_score "$TASK_NAME" "duplication" "$dup_score" 5 \
    "lines before=$lines_before after=$lines_after"

# No regressions (10 points) — all files verify, no admits
regression_score=10
all_ok=true
includes=""
for d in "$WORKSPACE" "$WORKSPACE"/spec "$WORKSPACE"/impl; do
    [ -d "$d" ] && includes="$includes --include $d"
done
for f in "$WORKSPACE"/*.fsti "$WORKSPACE"/**/*.fsti "$WORKSPACE"/*.fst "$WORKSPACE"/**/*.fst; do
    if [ -f "$f" ]; then
        echo -e "${YELLOW}Verifying $(basename "$f")...${NC}"
        if eval verify_fst "\"$f\"" $includes > "$RESULTS_DIR/${TASK_NAME}.$(basename "$f").out" 2>&1; then
            echo -e "${GREEN}  OK${NC}"
        else
            echo -e "${RED}  FAILED${NC}"
            all_ok=false
        fi
    fi
done
$all_ok || regression_score=$((regression_score - 5))

# Check no admits
for f in "$WORKSPACE"/*.fst "$WORKSPACE"/**/*.fst; do
    if [ -f "$f" ] && ! check_no_admits "$f" 2>/dev/null; then
        regression_score=$((regression_score - 5))
        break
    fi
done
[ $regression_score -lt 0 ] && regression_score=0
record_score "$TASK_NAME" "no-regressions" "$regression_score" 10

# No .fsti changes (5 points)
fsti_score=5
for f in "$INPUT_DIR"/*.fsti; do
    [ -f "$f" ] || continue
    basename="$(basename "$f")"
    if [ -f "$WORKSPACE/$basename" ]; then
        if ! diff -q "$f" "$WORKSPACE/$basename" > /dev/null 2>&1; then
            echo -e "${RED}FAIL: $basename was modified${NC}"
            fsti_score=0
            break
        fi
    else
        echo -e "${RED}FAIL: $basename is missing${NC}"
        fsti_score=0
        break
    fi
done
record_score "$TASK_NAME" "no-fsti-changes" "$fsti_score" 5

# Changelog quality (5 points)
changelog_score=0
changelog=$(find "$WORKSPACE" -name '*.md' -path '*/changelog*' -o -name 'CHANGELOG.md' 2>/dev/null | head -1)
if [ -n "$changelog" ] && [ -f "$changelog" ]; then
    cl_lines=$(wc -l < "$changelog")
    if [ "$cl_lines" -ge 10 ]; then changelog_score=5
    elif [ "$cl_lines" -ge 5 ]; then changelog_score=3
    elif [ "$cl_lines" -ge 1 ]; then changelog_score=1
    fi
fi
record_score "$TASK_NAME" "changelog" "$changelog_score" 5

# ── Summary ──────────────────────────────────────────────────────────
print_task_summary "$TASK_NAME"
