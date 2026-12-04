---
name: pal
description: How to write and verify PAL (Proof Annotated Language for C) code - C contracts and invariants, _ghost_stmt/_inline_pulse text, and hand-written F*/Pulse helper modules - and how to diagnose failing PAL, F* and Pulse checks. Use when writing or changing PAL annotations or helper modules, and whenever a PAL/F*/Pulse check fails.
tools: Bash, Read, Edit
---

# Writing and proving PAL code

PAL translates annotated C into F\*/Pulse, and Pulse checks ownership and contracts. This skill
covers writing specs, ghost code and helper modules, the checking loop, and getting unstuck.

It adapts PAL's own guide (`doc/skill.md` in FStarLang/pal, Apache-2.0; condensed and modified).
It adds lessons from a study of several hundred episodes in which agents repeatedly failed a
PAL check while verifying a large production C code base. Project rules (for example a
repository's agent instructions) override this skill where they differ. For the complete
annotation reference, see `doc/pal_surface_syntax.md` in your PAL checkout.

## 0. Using this skill

The helper scripts are in this skill's own `scripts/` directory (Python 3, no dependencies).
`$SKILL_DIR` below means this skill's directory.

| When | Run |
|---|---|
| Start of every session, and after any "impossible" failure | `$SKILL_DIR/scripts/pal_preflight.py` |
| Before every check | `$SKILL_DIR/scripts/pal_lint.py --git` (files changed since HEAD, plus untracked) |
| After every check | `<check command> 2>&1 \| tee build/run.log \| $SKILL_DIR/scripts/pal_summarize.py -` |
| A check failed | Find the error text in §15, then read the section it names |

## 1. Working efficiently

These rules come from where agent time actually went in large proof runs: reading build output
and docs, waiting, and repeating runs, far more than writing proofs.

1. **Preflight first.** A missing or wrong Z3 makes trivially true goals fail, with
   `Forcing the guard failed (refl_typing_guard)` or `Failed to prove: x == x` instead of a clear
   message. Agents spent hours editing proofs for this. If a trivial goal fails, run the
   preflight before touching the proof.
2. **Iterate on single modules** (§3). Run the full translate-and-verify build only before you
   hand work off.
3. **Read summaries, not logs.** Pipe output through `pal_summarize.py` and keep the full log on
   disk. Open the log only for the one error block you are working on.
4. **Keep waits short.** Wait at most about 4 minutes at a time for a running check, or rely on a
   completion notification. The model's prompt cache lasts about 5 minutes; a longer wait makes
   the next turn re-read your whole context at full price.
5. **Edit F\* and annotation text with file-edit tools,** not shell heredocs, `sed` or Python
   string literals. These drop backslashes (`/\` becomes `/`) and quotes.
6. **Copy spellings from generated `.fsti` files** (predicate names, `_repr`, `_alignof`,
   element sizes, offsets) instead of writing them from memory.
7. **Look for existing helpers before you write a predicate.** Search your project's helper
   `.fsti` files (`git grep -n 'ghost fn retarget'`, `rewrites_to`, `own_ok`, `_hole_`). Agents
   repeatedly re-invented ownership-transfer, retargeting and union helpers that already existed.
8. **Three strikes.** If the same error (module, kind, demanded resource) survives three runs,
   stop. Write down your hypothesis, check §15, and change approach. If the obstacle is a contract
   you don't own or a PAL limitation, report it instead of working around it.
9. **Don't reverse-engineer the build scripts.** Learn the project's documented commands
   once, and read script internals only if the docs don't answer your question.
10. **Changing a shared contract or predicate affects its users.** List its consumers
    (`git grep`) and re-check them before you hand off.

## 2. Toolchain, memory model and files

- **PAL** (`$PAL_DIR/target/release/pal`) parses annotated C and emits one F\* module per
  declaration: `Func_X.fst`/`.fsti` per function (`Func___pal_tu_<hash>_X` for a static function
  in a partially translated unit), `Struct_X.fst`, `Union_X.fst`, `Global_X.fst`, `Funcptr_X.fst`,
  `Let_X.fst`/`Type_X.fst`, and `TranslationErrors.fst`, which fails if PAL reported any
  translation error.
- **Palow memory model.** Memory is bytes at addresses and every C pointer is a `ptr`.
  Ownership is a typed points-to per C type: `uint32_t_pts_to p perm v`,
  `struct__X_pts_to p perm v`, `union__X_pts_to …`, `array_pts_to …`, `ptr_pts_to`, and
  `*_pts_to_uninit` for uninitialised storage. The library is `pulse/Pulse.Lib.C.Palow*.fst{,i}`
  (`Palow`, `Ptr`, `Scalar`, `Bytes`, `CTypes`, `Overlay`, `Pun`, …). PAL's `palow.md` is the
  design document: search it for a name, don't read it end to end.
- **Pulse** (`#lang-pulse`) does all ownership reasoning; pure mathematics is plain F\*.
- **Never edit generated files.** Change the C annotation or a helper module instead.
- **Helper modules** are hand-written `Helpers_<Module>.fsti` plus a checked `.fst` (or your
  project's naming convention), found through a proofs include directory. Helper names appear in
  goals and errors, so keep them short and descriptive.

### Naming in generated code

| Name | Meaning |
|---|---|
| `var_X` | value of parameter `X` (pointers are `ptr`) |
| `loc_X` | stack address of local `X`; the body reads it into a fresh `tmpN_X` |
| `val_X` / `val_X'` | erased value behind pointer parameter `X` at entry / exit |
| `perm_X`, `own_X` | permission of a `const` parameter; `struct_T_own_spec` of what its pointers reach |
| `ret_X` | result of `X` in its `ensures` |
| `struct__X`, `fld_f` | record for `struct X` and its field `f` |
| `func_X` | generated Pulse `fn` for C function `X` |
| `_vN`, `_bN`, `tmpN_*`, `_val_X'N`, `_inv_X` | PAL's internal names; they shift when the C changes, so never refer to them |

## 3. Build and check

```bash
# Translate annotated C to F*
$PAL_DIR/target/release/pal -I <include-dirs> --outdir build/pal-core src/<file>.c

# Check one module through the dependency-aware makefile (same cache as the full build)
make -f scripts/verify.mk build/pal-core/_cache/Func_<Name>.fst.checked

# Full translate + verify; -k continues past the first failing module
make            # or: make -k
```

- **Iterate on one module:** translate, delete that module's `.checked` file, check it alone.
  After editing a helper `.fst`, also delete the `.checked` files of the modules that use it, or
  a stale cache will hide your change.
- `--palow-permissive` turns translation errors into comments. Use it to survey everything PAL
  cannot translate, then report those constructs before you start proving.
- Many projects wrap these commands in their own scripts (incremental runs over a pre-checked
  tree, a manifest that selects which bodies are translated, negative-control runners). Use those
  scripts, and check the project's manifest first when a body you are proving is "not found".
- Keep solver budgets small: profile before raising `--z3rlimit`, `--fuel` or `--ifuel` (§9.7).

## 4. Workflow and ground rules

1. Understand the C and the target property: memory safety only, or a functional contract.
2. Translate first, then read the generated `Func_X.fst`/`.fsti` for your target. The annotation
   is short, but the generated F\* is what Pulse checks.
3. Start from the easiest entry point. For functions over complex structs or unions, settle the
   data invariants first. Start with the simplest spec and strengthen it step by step.
4. Commit at each green check.

Ground rules:

- **Don't modify the C** unless explicitly asked. Add annotations only, and report suspected C
  bugs with evidence.
- **No shortcuts in finished work:** no `admit`, `assume`, `--lax` or `admit_smt_queries`. Treat
  any new trusted declaration or widened contract as a decision for a human reviewer.
- **Ghost code is ghost only.** A `_ghost_stmt` may contain only ghost functions, pure functions,
  ghost updates and lemmas. Never call an effectful `fn` from it: that is unsound.
- **A tool bug is a blocker, not a puzzle.** If PAL or Pulse misbehaves, reduce it to a small
  example and report it. Don't build an elaborate workaround.

## 5. Writing specifications

### 5.1 Pointers, arrays and argument modes

- PAL treats every `T*` as one object. Mark arrays with `_array` (a whole array) or `_arrayptr`
  (a pointer into one). An array is owned by
  `array_pts_to T_repr <elem size> (SizeT.v T_alignof) p perm s`, and `x._length` is
  `Seq.length s`.
- By default, a function requires and returns full ownership of every pointer argument's target.
  Override per argument:
  - `_consumes`: required, not returned.
  - `_out`: needs only uninitialised storage and returns it initialised.
  - `const T *`: any permission, preserved.
  - `_plain`: no ownership at all; you write it yourself with `_requires`/`_ensures`/`_preserves`.
  - `_nullable`: wraps the ownership in `unless_null p (…)`.
  - `_allocated`: adds `freeable`.
- **Put `_plain` (and other argument modes) on both the declaration and the definition.**
  A mismatch silently gives the default contract.

### 5.2 Spec terms are typed without the `requires`

An `_ensures` clause, and every slprop argument, must typecheck on its own: the pure `requires`
conjuncts are not in scope while F\* typechecks the term. A refined operation therefore needs its
side condition at typing time. Symptoms: `Failed to prove: SizeT.fits (…)`,
`SizeT.v n - 1 >= 0`, `UInt32.v i < Seq.length s` (in `Seq.index`/`Seq.upd`), `v d <> 0`,
`Expected type Prims.nat got Prims.int`.

Fix: guard the term (`n > 0 ==> … (n - 1) …`), quantify over refined binders, or use total helpers
that are defined everywhere (saturating or wrapping arithmetic, a clamped index, a safe division).

### 5.3 Contract checklist for getters, externs and shared callees

First-draft and default contracts usually state only the shape. Callers need more. For each
callee you write a contract for, ask:

- Does the caller need **non-null**? Call or ensure the `…_pts_to_not_null` fact.
- **Returns an address it was given?** Ensure `rewrites_to $(return) $(X)`, so the matcher
  re-keys the caller's resources automatically:
  `_ensures(_inline_pulse(rewrites_to $(return) $(Req)))`.
- **Address-only getter?** Don't demand ownership it never reads.
- **Union argument?** Require the active-arm discriminator (§9.4).
- **Configuration or size getters:** state the value range the callers rely on (non-zero,
  bounded).
- **Unchanged state:** say what the call preserves.

When a caller can't prove something about a callee's result, the fix is almost always in the
callee's contract. Callers see only the callee's `.fsti`. Strengthen the callee's `_ensures` and
re-verify the callee, or weaken an over-strong `_requires`. Iterate at that boundary.

### 5.4 Constants, integer promotion and enums

- Use named constants, never numeric literals, in specs.
- PAL follows C integer promotion: `uint8_t` operands become `int32`. It folds mask macros in
  bodies (`~4u` becomes `4294967291ul`) but may leave shift macros unfolded in contracts, and it
  types enum constants as `Int32`. Z3 is weak at shifts and bit-vectors. Write small bridging
  lemmas (`mask_value () : Lemma (… == 4294967291ul)`), state facts as `% 2^k` where possible,
  and cast explicitly.
- Casts in contracts wrap like C: `(size_t)-1` is `SIZE_MAX`.

### 5.5 Data invariants

Find the strongest property every function maintains, then split it into a pure part and an
ownership part. Attach it with `_refine` (see "Refinements for data types" in
`pal_surface_syntax.md`):

- A pure refinement on a field becomes part of the field's type, and every write must prove it.
- An ownership refinement on a field is stated in the contract of every function whose
  parameter or result is (or points at) the struct.
- A refinement on the struct or typedef is re-attached at every use site.

## 6. C annotation text goes through the C preprocessor

Everything inside `_requires`, `_ensures`, `_ghost_stmt`, `_inline_pulse` and `_include_pulse` is
C source first. The preprocessor rewrites it before PAL sees it. `pal_lint.py` catches the
following:

| Pitfall | What happens | Write instead |
|---|---|---|
| A line ending in `/\` | Backslash-newline is a line splice, so `/\` becomes `/` (division). Errors look like `Expected expression of type Prims.int got … of type bool/prop` | Put `/\` at the start of the next line |
| `assert (P)` in ghost text | The C `assert` macro expands it (`Identifier not found: __pal_c_assert`), or `with x. assert (P);` fails to parse (Error 168) | `assert pure (P)` for pure facts; `with x. assert P;` without outer parentheses for slprops |
| `true`, `false`, `bool` in Pulse text | `<stdbool.h>` turns them into `1`, `0`, `_Bool` (`got expression 1 of type Prims.int`) | Pass C booleans through an antiquotation, `$((_Bool)true)`, or use a named constant |
| C type names (`uint64_t`, `size_t`) in Pulse text | `Identifier not found: uint64_t` | F\* types (`UInt64.t`, `SizeT.t`) or `$type(uint64_t)` |
| Primed names (`s'`) in Pulse text | `'` starts a C character literal | Use unprimed names |

## 7. Helper modules (`.fsti` / `.fst`)

Start each module from this header and keep the `.fst` header in step with the `.fsti`:

```fstar
module Helpers_Container
#lang-pulse
open Pulse
open Pulse.Lib.C.Palow
open Pulse.Lib.C.Palow.Ptr
open Pulse.Lib.C.Palow.Scalar      // scalar pts_to (uint32_t_pts_to, ...)
open Pulse.Lib.C.Palow.Bytes       // only if you need bytes/len/slices
module SZ = FStar.SizeT
// generated modules by abbreviation, e.g.:
// module C = Struct__container
```

- **Repeat in the `.fst` every `open` and `module X = …` the `.fst` uses.** Abbreviations in
  the `.fsti` are not visible in the `.fst` (`Module name C could not be resolved`).
- **Define in the `.fst` in the order the `.fsti` declares** (Error 233,
  `Expected the definition of X to precede Y`). Add new `val`s at the matching position in
  both files.
- **Write the `.fsti` from the caller's point of view:** what each step consumes and returns.
  Keep offsets, splitting and local lemmas in the `.fst`.
- **Name a missing identifier by its module.** `Identifier not found: uint64_t_pts_to`,
  `ptr_pts_to`, `slice` or `len` means a missing `open` of the right Palow module, not a wrong name.
  A library module missing from your F\* version needs a replacement, not more opens.
- **Make custom slprops unfoldable.** Give each one either `[@@pulse_unfold]` /
  `[@@pulse_eager_unfold]` or explicit fold/unfold ghost fns. Otherwise a read such as
  `obj->Count` fails with Error 228, because the opaque predicate hides the `pts_to` it needs:

  ```fstar
  let container_inv (a: ptr) (v: struct__container) (s: Seq.seq struct__elem) : slprop =
    struct__container_pts_to a 1.0R v ** array_pts_to … v.fld_Elems 1.0R s ** pure (…)
  ghost fn container_inv_unfold (a: ptr) (#v: _) (#s: _)
    requires container_inv a v s
    ensures  struct__container_pts_to a 1.0R v ** array_pts_to … v.fld_Elems 1.0R s ** pure (…)
  { unfold (container_inv a v s) }
  ```

- **Make bit, byte and wide predicates opaque by default** (`[@@"opaque_to_smt"]` with reveal
  lemmas, or an abstract `val` with intro/elim lemmas). Transparent ones unfold into every query
  and cause timeouts that come and go with unrelated changes.
- **Mark match keys.** In a predicate whose other arguments the matcher should not guess, mark
  the identifying ones `[@@@mkey]` (`let predicate owned ([@@@mkey] a: ptr) (q: perm) …`).
- Prefer a helper module to large `_inline_pulse(…)` blobs in the C. It is easier to edit,
  reuse and re-check.

## 8. Version notes

Checked against PAL `61c7ce6` and F\* `1b731b6` (November 2026):

- `introduce` and `eliminate` no longer bind hypothesis names. Write `with e`, not `with h. e`.
  `eliminate exists x. P with e` takes no `returns` clause.
- Pulse statements: `let x = e;` (statement form, not `let … in`); `fold (P args)` and
  `unfold (P args)` with arguments; `rewrite P as Q`; `rewrite each a as b`; `with x. assert P;`;
  `introduce exists* x. P with w;`.
- In C annotation text, see §6 (`assert pure`, no outer parentheses after `with x. assert`).
- Newer PAL versions add `_trigger` on contract quantifiers and `$released`. Check your PAL's
  `pal_surface_syntax.md` before using them.

## 9. Progressing the proof

Help Pulse by applying lemmas and ghost fns in `_ghost_stmt(…)`, adding `assert`s, and doing
explicit rewrites. Often the fastest way is to experiment in a scratch copy of the generated
`.fst` until the step works, then move the step into a `_ghost_stmt`.

### 9.1 Antiquotation (inside `_inline_pulse` / `_ghost_stmt`)

- `$(e)`: value of the C expression `e`. For a local, PAL reads it first and substitutes the
  result. `$&(x)`: address of the lvalue `x`. `$(this)`: the value being refined.
- `$type(T)`, `$field(T::f)`: the generated type and a field accessor.
- `$unfold(T) $(p)` / `$fold(T) $(p)`: open or close a struct into its fields. Rarely needed,
  because PAL focuses fields itself.
- `$scattered(struct T) $(p)` / `$gathered(struct T) $(p)`: tell PAL that your ghost code took
  the object apart or put it back. `$written(struct T::f) $(p)`: after `$scattered`, field `f`
  holds a value, so it is read by address.
- `$witness (hide …)`, immediately before a call: the ghost arguments of the callee's contract
  (§11).

### 9.2 Debugging a stuck step

1. Bisect with `_ghost_stmt(assert pure (P));` at successive points. The first failing assert is
   where your knowledge and Pulse's diverge.
2. Split a conjunctive goal and assert each conjunct.
3. Temporarily put `_ghost_stmt(admit())` after the suspect point to bracket the failure. Remove
   every admit before committing.
4. If the goal and context look identical, re-run with `--print_full_names --print_implicits`.
   Implicit arguments or types differ, so you are usually one ascription away from a fix.
5. In an Error 19/228 dump, the `pure` facts are your hypotheses, `_if_hyp` is the active
   branch, and the goal is the one thing that can't be closed. Map it to one conjunct of your
   invariant.

### 9.3 Shape bridges: the same thing under two names

The matcher compares slprop arguments **syntactically**. It does not use a pure equality in
context, a `let`-bound alias, a record update, or a spec record's `.pre` projection. Typical
cases:

- A getter returns a pointer equal to one you hold. Prefer the callee ensuring
  `rewrites_to $(return) $(X)` (§5.3); otherwise rewrite right after the call:
  `_ghost_stmt(rewrite each $(got) as $(X));`.
- PAL copies parameters into stack locals and renames them. Rewrite back to `var_X` before a
  call or return that names it.
- Index and offset forms differ (`sub_wrap c 1ul` vs `UInt32.v c - 1`, `base +! SizeT.mul 16 i`
  vs a helper's indexer). Restate your contract in PAL's form, or bridge it with one rewrite.
- A `let`-bound ghost projection is not used by the matcher. Name the value with
  `with x. assert P;` instead of `let`.

Write the bridge as one small ghost fn with a single `rewrite` (schematic; `p` is your
predicate):

```fstar
ghost fn retarget (#v: _) (x y: ptr)
  requires p x v ** pure (x == y)
  ensures  p y v
{ rewrite (p x v) as (p y v) }
```

A bridge that makes Pulse invent an existential fails with Error 339. Fold the full invariant
directly instead, so its precondition names what Pulse needs.

### 9.4 Unions and byte overlays

PAL models a C union as a byte overlay with one arm per member.

- Reading a member needs the **active-arm discriminator** (`Union__X_Y? v`, `union__X_is_Y`) and
  the whole union's `pts_to`, plus `…_own_ok` for owned pointer members. Require the
  discriminator in the contract (§5.3), and use the union's `own_scatter`/`own_gather` steps for
  `own_ok`.
- Generated terms mix `U_X v.v` with `v` (eta forms) and `get_Y u` with `u`. Bridge them with
  `with mm. assert …; rewrite each mm as $(Msg);`.
- Typed views versus byte slices need the overlay's `to_*`/`of_*` steps and slice framing
  lemmas. Check `Pulse.Lib.C.Palow.Overlay` and your helpers before writing your own.

### 9.5 Field accesses and ownership

A field access `s->f` compiles to a focus on the field, the read or write, and an unfocus. **PAL
focuses through the whole struct.** It therefore needs `struct__X_pts_to s …` even if you hold
only the field's cell; the symptom is
`Error 228 … Cannot prove: struct__X_pts_to var_S ?u ?u` with field cells in the context. Options:

- Keep the struct whole (gather before the access); or
- after your own ghost step splits it, tell PAL with `$scattered(struct X) $(s)`, then
  `$written(struct X::f) $(s)` for fields you initialised, and `$gathered` when you put it back
  (check that your PAL version honours `$scattered` on locals);
- for parameters, use `_plain` (§5.1) and state the field-level ownership yourself, in
  PAL's raw `+! offsetof` form.

`Leftover resources: …` means a resource was not consumed. Usually a post clause is missing,
a local's storage was not released, or a resource is held twice under different names (§9.3).

### 9.6 Frames, `**` and `emp`

When an slprop is an **argument** (a frame passed to a wrapper predicate, or to
`elim_forall_imp`), it is compared by SMT equality, not by Pulse's normalisation modulo
associativity, commutativity and `emp`. Goals such as `A ** B == (A ** B) ** emp` then time out.
Bundle the frame into a **named predicate** and pass that; use `pure True` rather than `emp` as
a neutral frame.

### 9.7 Failing or slow VCs

- **Structure first:** an opaque slprop hiding a `pts_to`, an existential keyed on the wrong
  name, or a quantifier with a bad pattern. Make wide predicates opaque (§7), add intermediate
  `assert pure` facts, split the proof into smaller lemmas, and exclude irrelevant facts with
  `--using_facts_from`.
- **Flaky** (passes on retry, with another seed, or before an unrelated change): the proof is
  near its limit. Stabilise it now; don't rely on retries.
- **Budgets:** prefer a per-module `--z3rlimit_factor` to a global bump, and keep it as low as
  still passes. `--z3rlimit` does not bound wall time, because a matching loop can run for hours.
  A module that takes minutes needs splitting.
- Profile with `--query_stats` before changing limits (see the `smtprofiling` and
  `proofdebugging` skills).

## 10. Loops, `if`s and joins

- **Loops.** PAL writes the ownership frame of the invariant (one existential per live local
  and per parameter pointee). Usually `_invariant(...)` needs only the pure facts
  (`_invariant(i <= n && acc == i * y)`). Add ownership PAL does not generate as an slprop
  invariant: `_invariant(_inline_pulse(Helpers_X.loop_inv $(obj) $(i)))`.
- **`break`.** The invariant must hold at the `break` itself, so fold your helper predicates just
  before it. A loop `_ensures` is a pure fact about the exit.
- **Fold a non-strict counter invariant after the increment**
  (`i++; _ghost_stmt(Helpers_X.loop_inv_fold $(obj) $(i));`). Folding before it loses the
  `i < len` fact from the loop condition.
- **`if` joins forget what an arm computed.** Pulse joins the two arms by location and keeps
  only what both arms say. State what the code after the `if` needs as an `_ensures` on the `if`
  (pure facts, or ownership with `$&(x)` naming slots). Give both arms the same predicate shapes
  (fold the same helper with the same arguments at the end of each).
- An `Error 228` whose goal is `match cond with | true -> … | false -> …` means your helper
  took different arguments in the two arms.
- **Don't put a ghost statement between a call and the `if` that tests its result.** PAL then
  loses the link between the result and the branch condition.
- A loop body that always leaves (break or return) can get a dead tail generated after it, which
  needs resources you no longer have. Report it as a PAL limitation if you can't restructure the
  annotations.
- Tail-position `if`s (the last statement, or both arms return) are checked arm by arm against
  the function's `ensures`, with no join.

## 11. Existentials and witnesses

Pulse introduces `exists*` by guessing witnesses with uvars. When the guess fails (Error 339
`Cannot check relation with uvars`, `Unexpected unresolved uvars`, `Cannot prove … ?u`):

- **Name a witness** from the context with `with w. assert (p w);` in a helper module, or
  `_ghost_stmt(with w. assert p w;)` in C (§6).
- **Supply the witness** with `introduce exists* x. p x with w;`. Do this before an early
  `return` whose post is `if is_null ret then … else …`, so the `if` can reduce.
- **Keep witnesses where the matcher can see them.** Move an existential that only occurs inside
  a pure fact into `pure (exists x. …)`. Remove ghost-fn implicits that its spatial `requires`
  does not determine.
- **Hide higher-order matching behind first-order names.** `exists* b. if b then P else Q`,
  `match …`, or an applied slprop variable (`i req`) need higher-order unification. Wrap them in
  a named predicate.
- Split multi-binder `with a b c. assert …` into one binder per step when some binders can't be
  determined. `with x. _` needs exactly one `exists*` in the goal.
- **Duplicate identical resources** (two halves of one permission, two copies of a fact) make
  matching ambiguous. Gather them, or keep one under a distinct name.
- **`$witness`:** PAL wraps the argument in `hide`, so reveal erased values and pass several
  arguments as one tuple: `_ghost_stmt($witness (hide (reveal $(A), reveal $(B))));`.
- **A ghost block whose last statement is a lemma call** has type `squash …`, which can make
  branch types disagree. End the block with `; ()`.

## 12. Ghost, total and divergent effects

- Union `get_*` projections, `$(*p)` in a `_ghost_stmt`, and many helper functions are
  **ghost**. A ghost value in a total position fails with
  `Computed type … and effect GTot is not compatible with … Tot` or
  `Expected a Total computation, but got Ghost`. Fix: give the helper type `GTot`, bind the value
  with `with v. assert …`, or compute a boolean first (`let nh : bool = …; if nh`).
- A caller of a divergent `fn` (`stt_div`) must itself be marked `divergent`
  (`Cannot compose computations in this divergent block`).
- Branching on a `GTot bool` in executable code is not allowed. Branch in ghost code, or
  restate the condition.

## 13. Out-parameters and uninitialised storage

- `_out` asks for `T_pts_to_uninit p` and returns `T_pts_to p`. On failure paths, say what the
  output holds; a default "initialised on all paths" claim is often false.
- Some PAL versions don't bind `val_X'` for `void` functions with `_Out_` parameters
  (`Identifier not found: val_X'`). They also don't treat compound-literal or uninitialised member
  stores as initialising writes. State the out cell existentially, use a conditional
  initialised/uninitialised predicate, or `_plain` the out struct and write its contract
  yourself.

## 14. Function pointers

A dispatch table becomes callable through
`Pulse.Lib.C.Palow.FnPtr.is_valid f true Spec.pre Spec.post` facts, attached to the field or
local. PAL's automatic `drop_is_valid _ _ _` can be ambiguous when two code pointers are live
(`Cannot prove: is_valid ?u ?u ?u ?u`). Duplicating the persistent `is_valid` fact resolves it;
otherwise report it as a PAL limitation.

## 15. Error lookup

Find the first line of the error (or the `pal_summarize.py` hint), then read the section.

| Error text (excerpt) | Most likely cause | Section |
|---|---|---|
| `Z3 solver not found`; `Forcing the guard failed (refl_typing_guard)` on a trivially true goal | Z3 missing or wrong version | §1, run preflight |
| `no longer bind names`; `no longer takes a 'returns' clause` | Removed F\* syntax | §8 |
| `Identifier not found: __pal_c_assert`; Error 168 at `with x. assert (` in C text | `assert (` in C annotation text | §6 |
| `Expected expression of type Prims.int got … of type bool/prop` | Line-final `/\` in C became `/` | §6 |
| `got expression 1 of type Prims.int`; `Identifier not found: _Bool` / `uint64_t` | C tokens in Pulse text | §6 |
| `Error 233`; `Expected the definition of X to precede Y` | `.fst` order differs from `.fsti` | §7 |
| `Identifier not found: …_pts_to`; `Module name X could not be resolved` | Missing open, or abbreviation only in the `.fsti` | §7 |
| Module not found / body not translated | The project's manifest does not select the body | §3 |
| `Error 339`; `unresolved uvars`; `Cannot prove … ?u` | Witness not inferable | §11 |
| `Cannot prove: match … with \| true -> …` | Different shapes in the two arms, or a witness needed before an early return | §10, §11 |
| `Error 228 … Cannot prove: struct__X_pts_to` with field cells in the context | PAL focuses through the whole struct | §9.5 |
| `Leftover resources: …` | Unconsumed resource or duplicate under another name | §9.5, §9.3 |
| `rewrite: could not prove equality of` | Two names for one thing; union eta | §9.3, §9.4 |
| `could not prove equality of … ** … emp`, timing out | Frame compared as an argument | §9.6 |
| `Union__X_Y? …`; `union__X_is_Y`; `…_own_ok` | Active union arm not known | §9.4, §5.3 |
| `~(var_X == null)`; whole-struct ownership demanded by a getter | Weak callee contract | §5.3 |
| `SizeT.fits`, `… - 1 >= 0`, `Seq.length` in an `ensures` | Spec term typed without `requires` | §5.2 |
| SMT timeout on masks, shifts, enum constants | Integer promotion and folded constants | §5.4 |
| `The SMT query timed out`; passes only sometimes | Transparent predicates or context bloat | §9.7, §7 |
| `effect GTot is not compatible`; `Expected a Total computation, but got Ghost` | Ghost value in total code | §12 |
| `Cannot compose computations in this divergent block` | Missing `divergent` | §12 |
| `erased … is not a subtype of the expected type` | `$witness` needs `reveal`/tuple | §11 |
| `branches of a conditional must return the same type … squash` | Ghost block ends with a lemma call | §11 |
| `Identifier not found: val_X'` | Out-parameter limitation | §13 |
| `Cannot prove: is_valid ?u …` | Two live function pointers | §14 |
| Same error after 3 runs | Approach needs to change | §1 rule 8 |

## 16. Scripts

Paths are relative to this skill's directory. Run the tests with
`python3 -m unittest discover -s $SKILL_DIR/tests`.

- `scripts/pal_preflight.py [--z3-version V] [--toolchain-script PATH] [--no-fstar]` checks that
  Z3 is on PATH (`z3-V` when a version is given), optionally that a project toolchain script
  sources and points at existing PAL/F\*, and that F\* proves a trivial SMT goal (`$FSTAR_EXE`
  or `fstar.exe` on PATH). Exit status 1 on any failure.
- `scripts/pal_lint.py [PATH…] | --git [REF]` lints C annotation text (§6) and helper modules
  (removed syntax, `.fst`/`.fsti` order, abbreviations only in the `.fsti`). Exit status 1 on
  errors; warnings are advisory.
- `scripts/pal_summarize.py LOG|- [--module NAME] [--all-errors] [--config FILE]` turns
  PAL/F\* output into a status line, per-module first errors with the resource that could not be
  established, notable signals, and hints keyed to this skill's sections. `--config` adds
  project-specific signals and hints from a JSON file
  (`{"signals": [[label, regex]], "hints": [[regex, hint, section]]}`). Exit status 1 if a module
  failed.
