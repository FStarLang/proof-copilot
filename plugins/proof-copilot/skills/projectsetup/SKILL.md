---
name: projectsetup
description: Structure a new F*/Pulse verification project with Makefile and directory layout
tools: Bash, Read, Write, Edit
---

## Invocation

This skill is used when:
- Starting a new F*/Pulse verification project from scratch
- Setting up a Makefile for F* verification and C extraction
- Organizing spec vs implementation modules
- Adding OCaml or C testing to a verification project

For installing or building F*/Pulse itself, see the `sourcebuild` skill.
This skill assumes `fstar.exe` is on PATH.

## Project Directory Layout

```
myproject/
├── src/
│   ├── spec/                     # Pure specifications
│   │   └── MyProject.Spec.fst    # May use int, nat, Seq, list
│   └── impl/                     # Verified implementations
│       ├── MyProject.Impl.fsti   # Public API: decides what is public in C
│       └── MyProject.Impl.fst    # Implementation (#lang-pulse)
├── test/
│   ├── MyProject.Test.fst        # Spec tests, extracted to OCaml
│   └── test_impl.c               # C tests for extracted code
├── snapshot/                     # Committed extraction baseline (optional)
├── _cache/                       # Gitignored: .checked files
├── _out/                         # Gitignored: generated .c/.h/.ml
├── Makefile
└── .gitignore
```

Use `fstar.exe` from PATH (install with
`curl -fsSL https://aka.ms/install-fstar | bash -s -- --nightly`); see
`sourcebuild` for a source build. Module file names must match module names
(`MyProject.Impl.fst` declares `module MyProject.Impl`).

## .gitignore

```
_cache/
_out/
.depend
```

## Makefile Template

Tested with the F* nightly (Custard extraction). Verification is a plain,
parallel, incremental `make -j`: one F* process per file, driven by
`fstar.exe --dep full`. Extraction is **one Custard run per program or
library**, depending on all checked files.

```makefile
FSTAR_EXE ?= $(shell which fstar.exe)

CACHE_DIR = _cache
OUT_DIR   = _out

INCLUDES  = src/spec src/impl test
ROOTS     = $(wildcard src/spec/*.fst src/spec/*.fsti src/impl/*.fst src/impl/*.fsti test/*.fst)

FSTAR_FLAGS = $(OTHERFLAGS) --cache_checked_modules --cache_dir $(CACHE_DIR) \
              --odir $(OUT_DIR) $(addprefix --include ,$(INCLUDES)) \
              --already_cached 'Prims FStar Pulse PulseCore'
FSTAR = $(FSTAR_EXE) $(FSTAR_FLAGS)

.PHONY: all verify extract test test-ocaml test-c clean
all: test

# ── Dependency analysis + verification (parallel, incremental) ─────
.depend: $(ROOTS)
	$(FSTAR) --dep full $(ROOTS) -o $@

include .depend

$(CACHE_DIR)/%.checked: | $(CACHE_DIR)
	$(FSTAR) $<
	@touch -c $@

$(CACHE_DIR) $(OUT_DIR):
	mkdir -p $@

verify: $(ALL_CHECKED_FILES)

# ── Extraction: one Custard run per program/library ────────────────
# Library: every public (.fsti) definition of MyProject.Impl is a root.
$(OUT_DIR)/MyProject_Impl.c: $(ALL_CHECKED_FILES) | $(OUT_DIR)
	$(FSTAR) --codegen C --custard_entry_module MyProject.Impl \
	  --custard_c_no_prefix MyProject.Impl src/impl/MyProject.Impl.fst -o $@

# OCaml spec test: a program rooted at main : unit -> ML unit.
$(OUT_DIR)/Test.ml: $(ALL_CHECKED_FILES) | $(OUT_DIR)
	$(FSTAR) --codegen OCaml --custard_main MyProject.Test.main test/MyProject.Test.fst -o $@

extract: $(OUT_DIR)/MyProject_Impl.c

# ── Tests ──────────────────────────────────────────────────────────
$(OUT_DIR)/test_impl: $(OUT_DIR)/MyProject_Impl.c test/test_impl.c
	$(CC) -std=c11 -Wall -Wextra -Werror -I$(OUT_DIR) $^ -o $@

test-c: $(OUT_DIR)/test_impl
	$<

$(OUT_DIR)/test_spec.exe: $(OUT_DIR)/Test.ml
	$(FSTAR_EXE) --ocamlopt $< -o $@

test-ocaml: $(OUT_DIR)/test_spec.exe
	$<

test: test-c test-ocaml

clean:
	rm -rf $(CACHE_DIR) $(OUT_DIR) .depend
```

Notes:
- `--dep full` emits `$(CACHE_DIR)/X.checked` rules and `ALL_CHECKED_FILES`.
  It no longer emits `.ml`/`.krml` rules or `ALL_ML_FILES`/`ALL_KRML_FILES`.
- `-c`/`--cache_checked_modules` writes a checked file only for the file on the
  command line; the `.fsti.checked` is its own target, which `.depend` orders
  before the `.fst`.
- The direct C output is self-contained C11: no krmllib include paths needed.
- For a program instead of a library use `--custard_main M.main`
  (`main : unit -> FStar.Int32.t`, or Pulse `fn main () returns Int32.t`).
- For ML-style code (lists, strings, `int`) use `--codegen Cherry`; for
  Rust use `--codegen KrmlRust` + `krml`. See the `extraction` skill.
- `test-ocaml` needs `ocamlfind` and an OCaml compatible with the one that built
  F* (see the `extraction` skill); drop it from `test` if OCaml is unavailable.
- Do not add flags that change verifier behavior (e.g. `--ext fly_deps=false`,
  checking many files in one F* process) to speed up builds.

## Module Organization Principles

### Spec vs Implementation Separation

- **`src/spec/`** — Pure specifications using unbounded types (`nat`, `Seq.seq`, `list`,
  `option`). These define "what" the code should do. Custard only emits code
  reachable from a root, so spec-only definitions produce no C output.

- **`src/impl/`** — Verified implementations using machine-width types (`UInt64.t`,
  `SizeT.t`, `bool`). These define "how" and are extracted to C.

### Interface Files (.fsti)

Every implementation module that should be visible to other modules (or appear in
the extracted C header) needs an `.fsti` file. Internal helpers in the `.fst` without
`.fsti` declarations become `static` in extracted C.

- A Pulse `.fst` must repeat each `fn`'s full signature (`requires`/`returns`/`ensures`)
  from the `.fsti`; omitted clauses default to `emp`.
- `open`s and module abbreviations in the `.fsti` do not scope over the `.fst`;
  repeat them.
- With `--custard_entry_module`, every non-ghost `let` in the `.fsti` is a root.
  Mark spec helpers there `noextract` (or make them `GTot`/erased), otherwise e.g.
  a function over `nat` fails C extraction with Error 368.

For detailed guidance on writing extraction-ready code (machine-width types, ghost/erased
parameters, `inline_for_extraction`, Cherry), see the `extraction` skill.

## OCaml Spec Testing

Test the pure logic before writing Pulse code by extracting a test program to OCaml
(see `test-ocaml` above). The test module has `main : unit -> ML unit`;
`--custard_main MyProject.Test.main` extracts it with everything it reaches into
one `.ml`, and `fstar.exe --ocamlopt X.ml -o X.exe` compiles and links it against
the F* OCaml library.

## Snapshot Pattern

Keep a committed copy of extracted C for users who don't have F*. Direct C output
needs no runtime headers, so the snapshot is just the generated files plus tests:

```
snapshot/
├── MyProject_Impl.c
├── MyProject_Impl.h
├── test_impl.c
└── Makefile        # test: ; $(CC) -std=c11 -I. MyProject_Impl.c test_impl.c -o t && ./t
```

```makefile
update-snapshot: $(OUT_DIR)/MyProject_Impl.c
	cp $(OUT_DIR)/MyProject_Impl.[ch] test/test_impl.c snapshot/
```

## Additional Resources

- See `sourcebuild` skill for building F*/Pulse from source
- See `extraction` skill for Custard (C, Cherry, OCaml, Rust) extraction details
- `examples/dependencies/Makefile` in the F* repo is the upstream minimal template
- See `fstarverifier` skill for F*/Pulse error interpretation
