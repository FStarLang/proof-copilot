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
| You need an idiom you have not used before | Find its worked example in PAL's `test/` directory (`ls $PAL_DIR/test`, then `grep -rl '<annotation>' $PAL_DIR/test`); this skill names the most useful ones |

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

- **PAL** (`$PAL_DIR/target/release/pal`; the PAL repo is usually a sibling clone, not a
  submodule, so set `PAL_DIR` before any make or verify command) parses annotated C and emits one F\* module per
  declaration: `Func_X.fst`/`.fsti` per function (`Func___pal_tu_<hash>_X` for a static function
  in a partially translated unit), `Struct_X.fst`, `Union_X.fst`, `Global_X.fst`, `Funcptr_X.fst`,
  `Let_X.fst`/`Type_X.fst`, and `TranslationErrors.fst`, which fails if PAL reported any
  translation error.
- **Palow memory model.** Memory is bytes at addresses and every C pointer is a `ptr`.
  Ownership is a typed points-to per C type: `uint32_t_pts_to p perm v`,
  `struct_X_pts_to p perm v`, `union_X_pts_to …`, `array_pts_to …`, `ptr_pts_to`, and
  `*_pts_to_uninit` for uninitialised storage. The library is `pulse/Pulse.Lib.C.Palow*.fst{,i}`
  (`Palow`, `Ptr`, `Scalar`, `Bytes`, `CTypes`, `Overlay`, `Pun`, …). PAL's `palow.md` is the
  design document: search it for a name, don't read it end to end.
- **Generated vocabulary** (build your predicates from it):
  - `Struct_X.fst` has the record `struct_X` (one `fld_<name>` per field; a tag `_X` gives
    `struct__X`), its layout (`struct_X_sizeof`, `_alignof`, `_offsetof_f`),
    `struct_X_pts_to a perm v` / `_pts_to_uninit`, and the ghost steps between the whole and its
    fields (`focus_f`/`unfocus_f`, `scatter`/`gather`, `claim_uninit`). A struct with owned
    pointer fields also gets `struct_X_own v p o` (`o : struct_X_own_spec`) for what those
    pointers reach.
  - `Union_X.fst` is the same with one view per member. `Global_X.fst` has the address
    `addr_var_X`, the value if immutable, and how to acquire permission. `Funcptr_X.fst` has the
    wrapper `func_X__fp`.
  - Pointer helpers: `is_null`, `p +! n`, and `unless_null p P` (`P` holds unless `p` is null).
  - `doc/internals.md` (Output Structure) in the PAL repo lists the full layout.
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
| `struct_X`, `fld_f` | record for `struct X` and its field `f` |
| `func_X` | generated Pulse `fn` for C function `X` |
| `_vN`, `_bN`, `tmpN_*`, `_val_X'N`, `_inv_X` | PAL's internal names; they shift when the C changes, so never refer to them |

## 3. Build and check

```bash
# Translate annotated C to F*
$PAL_DIR/target/release/pal -I <include-dirs> --outdir build/pal-core src/<file>.c

# Check one module through the dependency-aware makefile (same cache as the full build)
make -f scripts/verify.mk build/pal-core/_cache/Func_<Name>.fst.checked

# Or check one module directly with F*
fstar.exe --cache_checked_modules --cache_dir build/pal-core/_cache \
  --already_cached Prims,FStar,Pulse.Nolib,Pulse.Class,Pulse.Lib,PulseCore \
  --include build/pal-core --include <proofs-dir> build/pal-core/Func_<Name>.fst

# Translation only; full translate + verify (-k continues past the first failing module)
make translate
make            # or: make -j$(nproc) verify; make -k
```

- **Iterate on one module:** edit the C or a helper, `make translate` (PAL re-runs only when a
  tracked C file changed; `touch` it to force), delete that module's `.checked` file, and check
  it alone. After editing a helper `.fst`, also delete the `.checked` files of the modules that
  use it, or a stale cache will hide your change.
- F\* accepts only one file per invocation (`--ext fly_deps` is on by default); check files one
  call at a time.
- `--palow-permissive` turns translation errors into comments. Use it to survey everything PAL
  cannot translate, then report those constructs before you start proving.
- Many projects wrap these commands in their own scripts (incremental runs over a pre-checked
  tree, a manifest that selects which bodies are translated, negative-control runners). Use those
  scripts, and check the project's manifest first when a body you are proving is "not found".
- Keep solver budgets small: profile before raising `--z3rlimit`, `--fuel` or `--ifuel` (§9.7).

## 4. Workflow and ground rules

1. Understand the C and the target property: memory safety only, or a functional contract. Ask
   the user if that is unclear.
2. Translate first. PAL never silently weakens a contract: anything it cannot translate
   faithfully is an error naming the construct. Report those constructs to the user before you
   start proving. Then read the generated `Func_X.fst`/`.fsti` for your target. The annotation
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
  - `_plain`: no ownership at all; you write it yourself with `_requires`/`_ensures`/`_preserves`,
    e.g. `_preserves(_inline_pulse(int32_t_pts_to $(q) 1.0R 0l))`.
  - `_nullable`: wraps the ownership in `unless_null p (…)`.
  - `_allocated`: adds `freeable`.
- **Put `_plain` (and other argument modes) on both the declaration and the definition.**
  A mismatch silently gives the default contract.
- Examples in PAL's `test/`: `arrayptrs`, `array_test` (arrays), `out_param` (`_out`),
  `refine_typedef_pred` (`_plain`). The reference is "Annotating function arguments" in
  `pal_surface_syntax.md`.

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
re-verify the callee, or weaken an over-strong `_requires`. If the strengthened callee now fails,
you asked for more than the code provides; weaken it back to what is true. Iterate at that
boundary: change one clause, re-check the callee alone, then the caller.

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
ownership part. Define the parts separately and combine them in one slprop. Attach it with the
`_refine` family (`_refine`, `_refine_always`, `_refine_uninit`, `_refine_value`; see
"Refinements for data types" in `pal_surface_syntax.md` for where each fires, and `test/refine_typedef_pred`,
`test/refine_always`):

- A pure refinement on a field (`_refine(this > 0) int32_t n;`) becomes part of the field's
  type, and every write must prove it.
- An ownership refinement on a field is stated in the contract of every function whose
  parameter or result is (or points at) the struct. A function-pointer field refined with its
  own `Pulse.Lib.C.Palow.FnPtr.is_valid $(this) …` makes a dispatch table callable
  (`test/fnptr_spec`, `test/ghost_fnptr`).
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
// module C = Struct_container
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
  let container_inv (a: ptr) (v: struct_container) (s: Seq.seq struct_elem) : slprop =
    struct_container_pts_to a 1.0R v ** array_pts_to … v.fld_Elems 1.0R s ** pure (…)
  ghost fn container_inv_unfold (a: ptr) (#v: _) (#s: _)
    requires container_inv a v s
    ensures  struct_container_pts_to a 1.0R v ** array_pts_to … v.fld_Elems 1.0R s ** pure (…)
  { unfold (container_inv a v s) }
  ghost fn container_inv_fold (a: ptr) (#v: _) (#s: _)
    requires struct_container_pts_to a 1.0R v ** array_pts_to … v.fld_Elems 1.0R s ** pure (…)
    ensures  container_inv a v s
  { fold (container_inv a v s) }
  ```

  Auto-unfolding everything can slow the matcher or make proofs harder to steer; then keep the
  predicate folded and unfold it explicitly where needed.
- **`[@@pulse_intro]`** on your own helper lemma makes Pulse apply it automatically. This is
  handy for a recurring bridge, but use it sparingly: many auto-intro lemmas slow the matcher
  and can fire where you don't expect.

- **Make bit, byte and wide predicates opaque by default** (`[@@"opaque_to_smt"]` with reveal
  lemmas, or an abstract `val` with intro/elim lemmas). Transparent ones unfold into every query
  and cause timeouts that come and go with unrelated changes.
- **Mark match keys.** In a predicate whose other arguments the matcher should not guess, mark
  the identifying ones `[@@@mkey]` (`let predicate owned ([@@@mkey] a: ptr) (q: perm) …`).
- Prefer a helper module to large `_inline_pulse(…)` blobs in the C. It is easier to edit,
  reuse and re-check.

## 8. Syntax notes

PAL and F\* syntax evolves. When an example here does not parse, the PAL checkout's
`doc/pal_surface_syntax.md` and the errors from your F\* are the authority.

- `introduce` and `eliminate` no longer bind hypothesis names. Write `with e`, not `with h. e`.
  `eliminate exists x. P with e` takes no `returns` clause.
- Pulse statements: `let x = e;` (statement form, not `let … in`); `fold (P args)` and
  `unfold (P args)` with arguments; `rewrite P as Q`; `rewrite each a as b`; `with x. assert P;`;
  `introduce exists* x. P with w;`.
- In C annotation text, see §6 (`assert pure`, no outer parentheses after `with x. assert`).
- Contract quantifiers take explicit triggers: `_forall(size_t b, _trigger(_BIT(b)), …)` (§9.7).

## 9. Progressing the proof

Help Pulse by applying lemmas and ghost fns in `_ghost_stmt(…)` (and ghost arguments with
`_ghost_arg`; see "Ghost code" in `pal_surface_syntax.md`), adding `assert`s, and doing
explicit rewrites (`_ghost_stmt(rewrite x as y)`). Often the fastest way is to experiment in a scratch copy of the generated
`.fst` until the step works, then move the step into a `_ghost_stmt`.

### 9.1 Antiquotation (inside `_inline_pulse` / `_ghost_stmt`)

- `$(e)`: value of the C expression `e`. For a local, PAL reads it first and substitutes the
  result. `$&(x)`: address of the lvalue `x`. `$(this)`: the value being refined.
- `$type(T)`, `$field(T::f)`: the generated type and a field accessor.
- `$unfold(T) $(p)` / `$fold(T) $(p)`: open or close a struct into its fields. Rarely needed,
  because PAL focuses fields itself.
- `$scattered(struct T) $(p)` / `$gathered(struct T) $(p)`: tell PAL that your ghost code took
  the object apart or put it back (`test/nested_scatter`). `$written(struct T::f) $(p)`: after
  `$scattered`, field `f` holds a value, so it is read by address.
- `$released(struct T) $(p)`: the other close. Your ghost step gave the written fields' values
  up and gathered the storage back (for example to pass it on as raw bytes), so PAL forgets the
  object and emits nothing. `$unfold-uninit` names an uninitialised object (or a `_plain` pointer
  local set to an element's address) that the body then fills field by field
  (`test/native_struct_elem_literal`).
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
- A cast (`(T *)p`) is the same address under a new name. Move the ownership over with
  `with v. rewrite (T_pts_to $(p) 1.0R v) as (T_pts_to $(q) 1.0R v)` (`test/void_pointer`).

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

- Reading a member needs the **active-arm discriminator** (`Union_X_Y? v`, `union_X_is_Y`) and
  the whole union's `pts_to`, plus `…_own_ok` for owned pointer members. Require the
  discriminator in the contract (§5.3), and use the union's `own_scatter`/`own_gather` steps for
  `own_ok`.
- Generated terms mix `U_X v.v` with `v` (eta forms) and `get_Y u` with `u`. Bridge them with
  `with mm. assert …; rewrite each mm as $(Msg);`.
- Typed views versus byte slices need the overlay's `to_*`/`of_*` steps and slice framing
  lemmas. Check `Pulse.Lib.C.Palow.Overlay` and your helpers before writing your own.

### 9.5 Field accesses and ownership

A field access `s->f` compiles to a focus on the field, the read or write, and an unfocus. **PAL
focuses through the whole struct.** It therefore needs `struct_X_pts_to s …` even if you hold
only the field's cell; the symptom is
`Error 228 … Cannot prove: struct_X_pts_to var_S ?u ?u` with field cells in the context. Options:

- Keep the struct whole (gather before the access); or
- after your own ghost step splits it, tell PAL with `$scattered(struct X) $(s)`, then
  `$written(struct X::f) $(s)` for fields you initialised, and `$gathered` when you put it back.
  If your step instead gave the field values up and gathered the raw storage (for example to
  pass it on as bytes), close with `$released(struct X) $(s)`; PAL then forgets the object;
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
- **Quantifier triggers:** a `_forall`/`_exists` without `_trigger` leaves the pattern to the
  solver, which often picks `SizeT.v i` and fires on every `size_t` in the context. If the body
  introduces a fresh `_exists` per instance, that is a matching loop. Name the term the proof
  goes through: `_forall(size_t b, _trigger(_BIT(b)), …)`, `_trigger(a[k])`.
- **Flaky** (passes on retry, with another seed, or before an unrelated change): the proof is
  near its limit, usually because of an under-constrained quantifier or a fragile trigger.
  Measure with `--quake 5` (or `--retry`), then stabilise it now: name intermediate facts with
  `assert pure`, pin equality types, or make a hot slprop opaque. Don't rely on retries.
- **Budgets:** prefer a per-module `--z3rlimit_factor` to a global bump, and keep it as low as
  still passes. `--z3rlimit` does not bound wall time, because a matching loop can run for hours.
  Cap single queries with `--z3cliopt timeout=<ms>` (PAL's `test/verify.mk` takes
  `Z3_TIMEOUT_MS=<ms>`), so a loop fails fast as an ordinary Error 19 timeout. The cap applies
  per check-sat (fuel retries multiply it) and depends on machine load, so it is a safety net,
  not a proof budget. A module that takes minutes needs splitting.
- Profile with `--query_stats` before changing limits (see the `smtprofiling` and
  `proofdebugging` skills).

## 10. Loops, `if`s and joins

- **Loops.** PAL writes the ownership frame of the invariant (one existential per live local
  and per parameter pointee). Usually `_invariant(...)` needs only the pure facts
  (`_invariant(i <= n && acc == i * y)`); C names in it are read as their bound values, and
  `_live(x)` is unnecessary. Add ownership PAL does not generate as an slprop
  invariant: `_invariant(_inline_pulse(Helpers_X.loop_inv $(obj) $(i)))`. Use `` $`name `` for an
  existential the invariant should quantify. See "Loop invariants" in `pal_surface_syntax.md`
  and `test/do_while`, `test/for_loop`, `test/break_continue`, `test/arrayptrs`.
- **`break`.** The invariant must hold at the `break` itself, so fold your helper predicates just
  before it. A loop `_ensures` is a pure fact about the exit. Without a `break`, Pulse knows
  `!cond` at the exit. With one, and no nested loop, PAL mirrors the locals the `_ensures` names
  in ghost references and proves it at each `break`; with a nested loop, the `_ensures` must
  follow from the invariant. A `break`/`continue` that would skip releasing a local declared
  inside the body is untranslatable, so declare such locals outside the loop.
- **Walking a pointer through an array** (`for (; *s; s++)`, `*d++ = *s++`) works on `_array`
  parameters and locals copied from them. PAL keeps the ownership at the base; you state the
  bounds, e.g. `_invariant(s - _old(s) < _old(s)._length)`. In a contract `p - q` counts
  elements, and `p[k]`, `p._length` are relative to where `p` points (`test/array_pointer_walk`).
  A walked pointer or `base + i` passed to an `_array` parameter lends the suffix from there
  (`test/array_walk_lend`).
- **Bytes and words.** `_array void *dest` is an array of `unsigned char`; read it in contracts
  as `((unsigned char *)dest)[k]` (`test/array_void_bytes`). A word access through a byte array
  (`*(uint32_t *)(s + 4) = v`) reads or writes `W` elements as one little-endian integer; state
  `pos + W <= length` and the alignment. An aligned read past the end (as in `strlen`) needs the
  trusted `_pal_overread` on the word pointer (`test/array_word_access`).
- **`weak_alias(old, new)`** gives `new` the contract of `old`, or checks `old` against `new`'s
  contract when only `new` has one.
- **Fold a non-strict counter invariant after the increment**
  (`i++; _ghost_stmt(Helpers_X.loop_inv_fold $(obj) $(i));`). Folding before it loses the
  `i < len` fact from the loop condition.
- **`if` joins forget what an arm computed.** Pulse joins the two arms by location and keeps
  only what both arms say. State what the code after the `if` needs as an `_ensures` on the `if`
  (pure facts, or ownership with `$&(x)` naming slots). Locals neither arm writes keep their
  values and facts. Give both arms the same predicate shapes (fold the same helper with the
  same arguments at the end of each).
- **An ownership `_ensures` on an `if` is the join.** Use one when the arms establish ownership
  in different words, e.g. a function-pointer local assigned a different callee in each arm. PAL
  frames every live slot your clause does not name by address (`$&(x)`; `$(x)` is only a read):

  ```c
  if (use_fast)
      _ensures(_inline_pulse(exists* f. ptr_pts_to $&(op) 1.0R f **
                 Pulse.Lib.C.Palow.FnPtr.is_valid f true My_spec.pre My_spec.post))
  { op = fast_op; } else { op = slow_op; }
  ```

- An `if` whose condition is a call is fine: PAL binds the call to a name first.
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
  `return` whose post is `if is_null ret then … else …`, so the `if` can reduce:

  ```c
  _ghost_stmt(introduce exists* (val_post: Helpers_X.obj_spec).
                (if is_null null then Helpers_X.obj_inv $(obj) 1.0R val_post
                                      ** pure (val_post == reveal val_obj)
                 else <success>)
              with (reveal val_obj));
  return NULL;
  ```

  In the caller, eliminate such a disjunctive post with one ghost helper per arm. When the
  contract is just "ownership unless null", use `_nullable` instead; it comes with the
  elimination steps.
- **Re-package a context existential as a goal existential:**
  `with v. assert q v; introduce exists* x. p x with v;` (for example a call's
  `exists* v. q v` versus the enclosing function's `exists* x. p x`).
- Examples: `test/return_ghost`, `test/ghost_arg`.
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
- If a contract on a `void` function with an `_out` parameter fails with
  `Identifier not found: val_X'`, or a compound-literal or member-by-member store into
  uninitialised storage is not counted as initialising it, don't fight the generator. State the
  out cell existentially, use a conditional initialised/uninitialised predicate, or `_plain` the
  out struct and write its contract yourself.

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
| `Error 228 … Cannot prove: struct_X_pts_to` with field cells in the context | PAL focuses through the whole struct | §9.5 |
| `Leftover resources: …` | Unconsumed resource or duplicate under another name | §9.5, §9.3 |
| `rewrite: could not prove equality of` | Two names for one thing; union eta | §9.3, §9.4 |
| `could not prove equality of … ** … emp`, timing out | Frame compared as an argument | §9.6 |
| `Union_X_Y? …`; `union_X_is_Y`; `…_own_ok` | Active union arm not known | §9.4, §5.3 |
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
