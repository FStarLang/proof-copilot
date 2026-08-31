---
name: kuiperven
description: Develop, verify, debug, and review Kuiper F*/Pulse GPU kernels while preserving correct, efficient CUDA extraction
tools: Bash, Read, Grep
---

# Kuiper Verification and CUDA Extraction

## Invocation

Use this skill when:

- Working in Kuiper or a Kuiper-based project
- Writing or reviewing verified GPU kernels in F*/Pulse
- Translating an existing CUDA kernel to Kuiper
- Debugging Kuiper verification, extraction, or generated CUDA
- Reviewing layouts, signatures, synchronization, or extraction attributes

For generic F*/Pulse proof work, also use the `fstarverifier`, `proofdebugging`,
`smtprofiling`, and `specreview` skills. For Kuiper projects, the project-local workflow
and extraction rules in this skill take precedence over generic instructions that invoke
`fstar.exe`, KaRaMeL, or source-build tooling directly.

## Start With the Project

Before editing code:

1. Read the project's README, `.github/copilot-instructions.md`, Makefile, and any
   `*.fst.config.json` files.
2. Find the exact targets for verifying one module, extracting one module, building all
   generated CUDA, and running tests.
3. Read the target module's `.fsti` before its `.fst`, then inspect nearby Kuiper modules
   for established patterns and reusable lemmas.
4. Find the generated `.cu` file and any reference CUDA implementation or tests that
   define the required runtime behavior.
5. Ask for missing kernel dimensions, layouts, synchronization requirements, or
   performance constraints rather than guessing.

The main `Kuiper` module re-exports core types and combinators, so many modules only need
`open Kuiper`. Keep additional imports narrow: unnecessary dependencies increase
verification time and reduce build parallelism.

## Project-Local Toolchain

### Use the Makefile as the source of truth

Do not call `fstar.exe`, `krml`, or `nvcc` directly in a Kuiper project. Use the
project's Makefile targets so verification, dependency caches, extraction flags, and
generated files stay consistent for every developer.

Target names vary. Common shapes include:

```bash
make verify
make extract-all
make obj/Kuiper_Foo_Bar.cu
make test
make lint
```

`Kuiper.Foo.Bar` usually maps to `Kuiper.Foo.Bar.fst`, while generated artifact names
replace dots with underscores.

There are two narrow exceptions:

1. Use the F* MCP server for the interactive edit/check loop when its tools are available.
2. Use the repository's `./fstar.sh` wrapper for one-file diagnostics that need ad-hoc
   flags:

   ```bash
   ./fstar.sh --error_contexts true path/to/Module.fst
   ./fstar.sh --query_stats --split_queries always path/to/Module.fst
   ./fstar.sh --print_full_names --print_implicits path/to/Module.fst
   ```

`fstar.sh` is diagnostic only. A successful wrapper invocation does not replace the final
Makefile target, which updates the real dependency graph and caches.

Kuiper projects use a project-local F*/Pulse/KaRaMeL installation. Follow the project's
setup instructions; do not independently build upstream F*, Pulse, or KaRaMeL unless the
project explicitly requires it.

### Use `fstar-mcp` only when it is actually available

A skill can describe MCP usage but cannot grant MCP tools. If `fstar-mcp` tools are absent
from the current toolset, say so and use the Makefile or `fstar.sh` workflow instead of
pretending an incremental check ran.

When available:

- Prefer `typecheck_buffer` for the inner loop.
- Edit the file on disk, then check it; avoid resending source unless working with an
  unsaved buffer.
- Use a lax check first for syntax and type structure, then run full verification.
- Keep edits below the verified prefix when possible to maximize fragment reuse.
- Use `lookup_symbol` for types and definitions, and `restart_solver` for a wedged Z3
  process instead of recreating the entire session.
- Finish with the authoritative Makefile verification target.

Kuiper projects should provide configuration that points the server at the local wrapper,
for example:

```json
{
  "fstar_exe": "./fstar.sh",
  "options": ["--query_cache"],
  "include_dirs": []
}
```

Do not hand-assemble include paths or `--already_cached` lists when the project already
provides this configuration.

## Specification and Signature Rules

### Keep layouts generic

Do not hardcode tensor layouts in kernel signatures unless the hardware operation truly
requires one, such as a tensor-core instruction with a fixed layout. Layouts should
normally be parameters chosen by the caller.

```fstar
// Too restrictive
val gemm_tile : matrix_rowmajor -> matrix_rowmajor -> ...

// Reusable
val gemm_tile : {| clayout la |} -> {| clayout lb |} -> ... -> unit
```

### Do not end a signature with an implicit

An implicit argument (`#x` or `{| ... |}`) in the final position is often impossible to
instantiate at a call site. Add a later explicit argument, commonly a `squash` or unit
witness passed as `()`, unless another explicit argument already forces inference.

### Treat erased refinements carefully

In general, avoid `erased (natlt z)` and other erased refined types because `erased` is
invariant in its type. Refine the erased value instead:

```fstar
n:(erased nat){n < z}
```

Use the project's `enatlt` alias when available.

There is one extraction-specific exception: a spec-only index argument that must vanish
at runtime may need to be an erased refined value paired with a concrete-size instance:

```fstar
(page : erased (natlt batch)) {| concrete_sz page |}
```

Use this only when the index is ghost/spec data and the typeclass provides the runtime
value where required.

### Make specifications usable

- Connect each imperative kernel or helper to a pure specification.
- Expose useful preconditions and postconditions through `.fsti` files.
- State properties in terms callers can use, not implementation-private predicates.
- Include layout, bounds, and synchronization facts required to prove data-race freedom
  and functional correctness.
- Never hide a proof gap behind `admit()`, `magic()`, `assume`, or `assume pure`.

## Reuse Kuiper and Pulse Infrastructure

Search the project's Kuiper library before adding a lemma, assertion, or combinator.
Frequently needed patterns include:

- `pts_to_len array` for array-length facts needed by indexing
- `gpu_pts_to_slice_ref` for exporting `Seq.length` facts from GPU array predicates
- `Pulse.Lib.Vec.lvec f32 n` with `pts_to_len` for length-indexed host vectors
- A single combined `map_loc` when lifting or lowering several predicates at one location

Do not call `on_star_intro` or `on_star_elim` manually; the Pulse checker applies them
automatically.

Avoid reflexively adding helper lemmas or intermediate assertions:

- A new lemma with body `()` may be unnecessary in the context where it is used.
- A reusable lemma may already exist in the Kuiper or F* library.
- Extra assertions can pollute Z3's context and make verification slower.
- If a genuinely reusable lemma is missing while working in the main Kuiper tree, add it
  to the appropriate library module. In a downstream project, leave a focused TODO for
  upstreaming when appropriate.

## Kernel Setup and Teardown

Kernel `setup` and `teardown` functions establish and discharge the ghost state shared
across threads. They should be structurally symmetric.

Typical setup:

1. Share matrices among threads with `gpu_matrix_share_threads`.
2. Tile matrices with `gpu_matrix_tile`.
3. Combine predicates with `forevery_zip_2`.
4. Return the per-thread precondition needed by the kernel body.

Typical teardown:

1. Unfold the combined precondition.
2. Unfactor permissions with `forevery_unfactor'`.
3. Unzip predicates with `forevery_unzip`.
4. Gather matrices with `gpu_matrix_gather_n`.
5. Untile them with `gpu_matrix_untile`.
6. Re-establish the original postcondition.

When debugging setup, teardown, or loops, check the control-flow condition first and
confirm the invariant is compatible with both entry and exit. Missing synchronization,
an unbalanced resource transformation, or a layout mismatch is often the real cause of a
later postcondition failure.

## Design for CUDA Extraction From the Start

Extraction is a design constraint, not a final cleanup step. A proof can verify while
still producing invalid or unnecessarily slow CUDA.

### Use extractable types

Use machine-width types such as `UInt64.t`, `UInt32.t`, `UInt16.t`, `UInt8.t`,
`SizeT.t`, and `bool` in concrete positions. Keep `int`, `nat`, `list`, `string`, and
`Seq.seq` in specifications, lemmas, or erased/ghost positions.

### Apply `inline_for_extraction noextract`

Use `inline_for_extraction noextract` for:

- Concrete helper functions called from device code
- Concrete typeclass instances such as `clayout`
- Records that only group arguments and should not become CUDA structs
- Type abbreviations used in concrete signatures

Use `inline_for_extraction noextract`, not `unfold`, for type aliases that KaRaMeL must
inline. Only top-level kernels should remain non-inlined and become `__global__`
functions.

If an interface contains no traversable `inline_for_extraction` declaration, force
interface traversal when needed with:

```fstar
inline_for_extraction let () = ()
```

### Keep generated CUDA flat

Concrete tuple-typed bindings can survive extraction as C structs. Prefer direct literal
arguments:

```fstar
// May extract as a struct
let ci = (page, (grow, (gcol, ()))) in
consume ci

// Keeps the call flat
consume (page, (grow, (gcol, ())))
```

If a readable name is still useful for proofs, keep it for ghost reasoning and add an
appropriate `rewrites_to` assertion while passing the literal to concrete consumers.

Also:

- Use `[@@inline_let]` for tuple-typed lets inside layout lambdas.
- Mark index bindings used only by proofs as erased.
- Erase spec-only `nat`/`natlt` function arguments so they do not reach extraction.
- Recover a runtime size through a `concrete_sz` instance only where it is genuinely
  needed.
- Be careful when projecting fields from types with concrete parameters; a projection
  over an erased parameter can raise the effect to ghost.

### Regenerate and inspect the output

After changing extraction attributes, layouts, concrete types, or helper boundaries:

1. Re-verify the affected module through its Makefile target.
2. Regenerate its `.cu` output, commonly:

   ```bash
   make obj/Kuiper_Foo_Bar.cu
   ```

3. Read the generated CUDA and confirm:
   - no unintended structs or tuple temporaries remain;
   - helpers were inlined as intended;
   - signatures and memory operations match expectations;
   - no ghost/spec value leaked into concrete code.

When translating existing CUDA, compare the generated CUDA directly with the reference.
Do not simplify memory access, synchronization, tiling, or instruction choices merely to
make the proof easier. Any intentional performance difference must be explicit.

## Debugging Workflow

1. Read the original F* error and identify the property that actually failed.
2. If the location is misleading, rerun with:

   ```bash
   ./fstar.sh --error_contexts true path/to/Module.fst
   ```

3. Probe the local context with `assert (pure (P))`; never turn a failed probe into
   `assume pure`.
4. Treat names such as `__y17` as evidence of an escaped unification variable. Add an
   explicit type annotation near the value's introduction and inspect upstream errors.
5. For loops, remove non-essential invariants and restore them one at a time.
6. For slow or cancelled queries, use `--query_stats` and `--split_queries always`,
   then factor the proof or control fuel before raising rlimits.
7. Search existing Kuiper and F* lemmas before writing a replacement.
8. Once the diagnostic wrapper succeeds, run the real Makefile target.

Keep rlimits low and never accept a flaky proof. If verification remains
disproportionately difficult after isolating the problem, ask whether a structural kernel
change is acceptable instead of forcing a brittle proof.

## Completion Checklist

- [ ] Project instructions and exact Makefile targets were read first
- [ ] `.fsti` and `.fst` contracts remain connected to a usable pure specification
- [ ] Layouts remain generic unless the hardware operation requires otherwise
- [ ] No signature ends with an unforced implicit argument
- [ ] Existing Kuiper/F*/Pulse lemmas were searched before adding new ones
- [ ] No finished `admit`, `magic`, `assume`, or `assume pure` remains
- [ ] Resource transformations and synchronization are balanced
- [ ] Concrete helpers, instances, records, and aliases have correct extraction attributes
- [ ] The module passes its authoritative Makefile verification target
- [ ] Generated CUDA was regenerated and inspected when extraction-relevant code changed
- [ ] Tests were run through the project Makefile when the required GPU/environment was available
