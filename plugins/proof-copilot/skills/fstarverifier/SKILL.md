---
name: fstarverifier
description: Verify F* and Pulse code with fstar.exe and interpret errors
tools: Bash, Read
---

## Invocation

This skill is used when:
- Verifying F* (.fst) or Pulse (`#lang-pulse`) files
- Interpreting F* or Pulse error messages
- Debugging verification or separation logic failures
- Managing Pulse resources (fold/unfold, permissions, memory)

## Verification Commands

```bash
# Verify a single file (fstar.exe includes Pulse support)
fstar.exe Module.fst

# With project include paths and caching
fstar.exe --cache_checked_modules --cache_dir _cache \
  --already_cached 'Prims FStar Pulse PulseCore' \
  --include path/to/spec --include path/to/impl \
  Module.fst

# Verify interface first, then implementation (always in this order)
fstar.exe Module.fsti
fstar.exe Module.fst
```

F* accepts exactly one source file per invocation ("When using --ext fly_deps,
only one file can be provided"); do not turn `fly_deps` off to batch files.

### Diagnostic Flags

| Flag | Purpose |
|------|---------|
| `--query_stats` | Show per-query timing and success/failure |
| `--log_queries` | Write `.smt2` files for Z3 query inspection |
| `--z3refresh` | Restart Z3 between queries (detect flaky proofs) |
| `--print_full_names` | Show fully qualified names (catch symbol confusion) |
| `--print_implicits` | Show implicit arguments (debug unification) |
| `--log_failing_queries` | Write `.smt2` files only for failing queries |
| `--proof_recovery` | Retry failing queries with higher rlimits, warning on success (for repairing a project after an upgrade; not in pragmas) |
| `--quake N` | Re-run each query N times to detect flaky proofs |
| `--report_assumes warn` | Report every `assume`/`admit` |
| `--message_format json` | Machine-readable diagnostics |

Removed options — do not use: `--split_queries` (each goal is now its own query
by default), `--detail_errors`, hints (`--use_hints`, `--record_hints`, ...).

```bash
# Combined debugging
fstar.exe --query_stats --z3refresh Module.fst
```

### Resource Limit Options (in-file)

```fstar
#push-options "--z3rlimit 10"        // SMT timeout (target ≤ 10)
#push-options "--fuel 1 --ifuel 1"   // Recursion unfolding depth
#push-options "--z3rlimit 10 --fuel 0 --ifuel 0"  // Tight: no unfolding
```

## Error Interpretation

### Anatomy of a failure

```
* Error 19 at Fail.fst(2,49-2,51):
  - Assertion failed
  - SMT solver says:
      unknown because (incomplete quantifiers) (rlimit=5; fuel=8; ifuel=2)
      ...
  - Failed to prove: x * x >= x + 1
  - In context: x: Prims.nat
  - See also Fail.fst(2,31-2,45)
```

- `Failed to prove:` is the exact goal, `In context:` the hypotheses Z3 had.
  Read both before changing anything.
- F* automatically retries with more fuel/ifuel (the list under "SMT solver says").
- The default `--z3rlimit` is 5. `canceled`/`resource limits reached` means a
  timeout; `incomplete quantifiers` means Z3 gave up — spell out the proof.
- In batch mode F* may report only the first failing definition of a file.
  Fix it and re-run, or use the `fstarmcp` skill for incremental checking.

### "Could not prove post-condition"

**Cause:** SMT cannot establish the postcondition from available facts.

**Solutions:**
1. Add intermediate `assert` statements to locate the gap
2. Call relevant lemmas explicitly
3. Use `Seq.equal` / `Set.equal` for collection equality (not `==`)
4. Call `FS.all_finite_set_facts_lemma()` before FiniteSet reasoning
5. Check that the right definitions are in scope (`--print_full_names`)
6. For Pulse: check fold/unfold balance — every `unfold` needs a matching `fold`

### "Identifier not found: X"

**Cause:** Symbol not in scope.

**Solutions:**
1. Check `open` declarations and `module X = ...` aliases. `open`s in a
   `.fsti` do **not** scope over its `.fst` — repeat them.
2. F* is order-sensitive — definitions must precede their use
3. Check for typos; use `--print_full_names` on a working reference
4. `@` on lists needs `open FStar.List.Tot` (warning 337 + error 133 otherwise)
5. Removed modules: `Pulse.Lib.BoundedIntegers` (use overloaded operators, below),
   `Pulse.Lib.Primitives` (use `Pulse.Lib.Atomic`)

### "rlimit exhausted" / "Query cancelled"

**Cause:** Proof too complex for SMT within the time limit.

**Solutions:**
1. Factor proof into smaller lemmas (most effective)
2. Add intermediate assertions as stepping stones
3. Reduce fuel: `--fuel 0 --ifuel 0`
4. Add explicit type annotations
5. Use `{:pattern ...}` on quantifiers for controlled instantiation
6. Make definitions `[@@"opaque_to_smt"]` and `reveal_opaque` manually

**Do not** just increase rlimit — find the root cause instead.

### "Expected type X, got type Y"

**Cause:** Type mismatch, often involving refinements.

**Solutions:**
1. Add explicit type annotations: `(x <: refined_type)`
2. Check refinement predicates match
3. For machine integers, ensure bounds are established
4. `Expected expression of type Prims.int got ... FStar.SizeT.t` on `<`/`+`:
   machine-integer operators are overloaded by type but must be in scope.
   `module SZ = FStar.SizeT` alone is not enough; add
   `open FStar.SizeT { (<), (+) }` (or write `SZ.(a < b)`).

### "Subtyping check failed" / "Not a subtype of the expected type"

**Cause:** Cannot prove a refinement type's predicate.

**Solutions:**
1. Add an `assert` establishing the predicate just before the expression
2. Call a lemma that establishes the needed fact
3. Check all branches of match/if return the correct type

### "Patterns are incomplete"

**Cause:** Match expression doesn't cover all cases.

**Solutions:**
1. Add missing cases
2. If intentional, add a wildcard `| _ -> ...`
3. Suppress with `--warn_error -321` only if completeness is verified

## Pulse-Specific Errors

### "Cannot compose computations in this divergent block" / `stt_div` vs `stt`

**Cause:** A `while` without `decreases` (or `fn rec` without `decreases`,
spinlocks, `par`, ...) is divergent, but the enclosing `fn` is terminating.

**Solutions:**
1. Add `decreases <nat expression>` after the loop invariant (preferred)
2. Or declare the function `divergent fn` (callers then become divergent too)

### "Binding names with a wildcard requires exactly one existential quantifier"

`with x. _;` only works when exactly one `exists*` is in the context.
Existentials in `requires` are opened automatically, so `with` is unnecessary
there; otherwise name the slprop: `with v. assert (r |-> v);`.

### "Cannot prove: A.pts_to a s" with an empty context in an `.fst`

A Pulse `fn` in an `.fst` must repeat its full `requires/returns/ensures`
from the `.fsti`; omitted clauses default to `emp`.

### "Application of stateful computation cannot have ghost effect"

**Cause:** Calling a stateful (`stt`) function inside a ghost context.

**How this happens:**
- Variables bound with `with x y. _` are ghost
- If an `if` condition depends on ghost values, both branches become ghost
- Stateful operations (read, write, array access) cannot be ghost

**Solutions:**
1. Read from actual data structures, not ghost witnesses:
```pulse
// WRONG: ghost_seq is ghost from 'with'
let val = Seq.index ghost_seq idx;
let data = !some_ref;  // Error: ghost context

// RIGHT: Read from the actual array
let val = arr.(idx);   // Concrete
```
2. Perform stateful work before entering ghost conditionals
3. Restructure to separate the stateful read from the ghost reasoning

### "Expected a term with non-informative (erased) type"

**Cause:** Trying to bind a concrete type from a ghost expression.

**Solutions:**
1. Keep ghost values ghost: `let x : erased (list entry) = ...`
2. Use assertions instead of bindings: `assert (pure (Cons? ghost_list))`
3. Read concrete data from actual data structures, not ghost state

### "Ill-typed application" in fold/unfold

**Cause:** Predicate arguments don't match the definition.

**Solutions:**
1. Check all arguments match the predicate signature
2. Add explicit type annotations to implicit arguments
3. Verify the predicate definition hasn't changed

### "Cannot prove pure fact"

**Cause:** A `pure (...)` assertion in the slprop cannot be established.

**Solutions:**
1. Add intermediate `assert (pure (...))` steps
2. Call F* lemmas to establish the needed fact
3. Check arithmetic bounds and machine integer properties

## Pulse Resource Management

### Fold/Unfold Balance

Every predicate manipulation must be balanced:

```pulse
unfold (is_valid table spec);
// ... work with exposed resources ...
fold (is_valid table spec);
```

For range predicates, use get/put helpers:
```pulse
get_at ptrs contents lo hi idx;   // Extract element from range
// ... work with element ...
put_at ptrs contents lo hi idx;   // Restore range
```

### Memory Safety Rules

- **Never `drop_` non-empty resources** — this is a memory leak
- **Acceptable drops**: Empty/null/ghost resources only
  ```pulse
  drop_ (LL.is_list null_ptr []);  // OK: empty list is null
  // drop_ (LL.is_list ptr (hd::tl));  // WRONG: memory leak!
  ```
- **Box allocations** need `B.free`: `let b = B.alloc v; ... B.free b`
- **Array resources** must be returned or freed

### Permissions

```pulse
arr |-> contents            // Full permission: read and write
A.pts_to arr #p contents   // Fractional: read-only (p is a fraction)
```

## Common Proof Patterns

### FiniteSet Reasoning
```fstar
// MUST call before FiniteSet assertions
FS.all_finite_set_facts_lemma();
assert (FS.cardinality (FS.remove x s) == FS.cardinality s - 1);
```

### Extensional Equality
```fstar
assert (Seq.equal s1 s2);  // NOT: s1 == s2
assert (Set.equal set1 set2);
```

### Machine Integer Bounds (Pulse)
```pulse
assert (pure (SZ.v idx < len));
assert (pure (len <= SZ.v capacity));
assert (pure (SZ.fits (SZ.v capacity)));
assert (pure (SZ.fits (SZ.v idx + 1)));
let next = idx + 1sz;    // with open FStar.SizeT { (+) }
```

### Calling F* Lemmas from Pulse
```pulse
my_arithmetic_lemma arg1 arg2;  // Ghost: costs nothing at runtime
assert (pure (conclusion_of_lemma));
```

### Loop Invariants (Pulse)
```pulse
open FStar.SizeT { (<), (+) }   // overloaded machine-integer operators
...
while (!i < len)
invariant exists* vi v_acc.
  i |-> vi **
  acc |-> v_acc **
  A.pts_to arr #p s **
  pure (Seq.length s == SZ.v len /\ SZ.v vi <= SZ.v len /\
        v_acc == partial_result s (SZ.v vi))
decreases (SZ.v len - SZ.v !i)
{
  // loop body
}
```

- `fn` is terminating: a `while` needs `decreases`, otherwise the function must
  be `divergent fn`.
- Facts from `requires` are not automatically known inside the invariant;
  restate the ones you need (e.g. `Seq.length s == SZ.v len`).
- **Do NOT use `invariant b. exists* ...`** style.
- `+^`, `<^`, ... are deprecated (warning 288): use `+`, `<`, ... Wrapping and
  bitwise operators keep the hat (`+%^`, `&^`).

## Verification Strategy

### For New Code
1. Write the `.fsti` interface first with full pre/post conditions
2. Verify the `.fsti`
3. Implement the `.fst` with `admit()` placeholders to validate structure
4. Remove admits one at a time, adding lemmas as needed
5. Reduce rlimits and harden

### For Failing Proofs
1. Run with `--query_stats` to find slow/cancelled queries (each goal is
   reported separately)
2. Read `Failed to prove:` / `In context:` in the error
4. Add `assert` statements to binary-search the failure point
5. Factor the failing part into a separate lemma
6. If the lemma fails, simplify to a minimal reproducer

### For Flaky Proofs
1. Run with `--z3refresh` or `--quake 5` to detect order-dependent proofs
2. Reduce rlimit to 10 — if it fails, the proof needs work
3. Add explicit intermediate assertions to guide Z3

## Verification Checklist

- [ ] No `admit()` or `assume_` calls
- [ ] No `drop_` of non-empty resources (Pulse)
- [ ] Interface (.fsti) verified before implementation (.fst)
- [ ] All fold/unfold balanced (Pulse)
- [ ] rlimits ≤ 10 throughout
- [ ] `--query_stats` shows no cancelled queries

## Additional Resources

- [Proof-oriented Programming in F*](https://github.com/FStarLang/PoP-in-FStar)
- `$(fstar.exe --locate_lib)/ulib/` — F* standard library sources
- `$(fstar.exe --locate_lib)/pulse/pulse/lib/` — Pulse library sources
- In an F* checkout: `pulse/test/` (Pulse examples), `CHANGES.md` (breaking changes)
- See the `proofdebugging` skill for systematic debugging workflows
