---
name: sourcebuild
description: Install an F* nightly/release binary, or build F* + Pulse (+ KaRaMeL) from source (master branch) for use in a verification project
tools: Bash, Read
---

## Invocation

This skill is used when:
- Installing F*/Pulse for a project (binary nightly or release)
- Building F*/Pulse from source, e.g. to test an unreleased fix
- Writing a setup script for a project that depends on F*
- Troubleshooting build failures

## Preferred: Binary Install

The binary package contains `fstar.exe` with Pulse built in, the pre-checked
F*/Pulse libraries, `krml`, the Cherry runtime (`ulib/c/cherry.{h,c}`) and the
required Z3 versions (4.8.5, 4.13.3, 4.15.3, 5.3.0; the default is 5.3.0).

```bash
curl -fsSL https://aka.ms/install-fstar | bash -s -- --nightly    # latest nightly
curl -fsSL https://aka.ms/install-fstar | bash -s -- --release    # latest weekly release (default)
```

Installer options: `--version V`, `--list`, `--dest DIR` (default `~/.local/fstar`),
`--link-dir DIR` (default `~/.local/bin`, gets `fstar.exe` and `krml` symlinks),
`--no-link`. The same script is `.scripts/install-fstar.sh` in the F* repo.

Check the install:

```bash
fstar.exe --version
fstar.exe --locate_lib          # .../lib/fstar  (ulib, pulse, ulib/c)
fstar.exe --locate_z3 5.3.0
```

Compiling extracted OCaml (`fstar.exe --ocamlopt`) against a binary package
requires the exact OCaml build F* was built with; otherwise you get
`inconsistent assumptions over interface "Stdlib"` or
`Corrupted compiled interface`. For OCaml-heavy work prefer a source build in
your own opam switch.

## Source Build

### Prerequisites

- **git**, **make**, a C compiler
- **opam** with OCaml ≥ 4.14 (5.3.0 recommended). Install `libzstd-dev` before
  creating the switch so the compiler supports compressed artifacts.
- **Z3**: 4.8.5, 4.13.3, 4.15.3 and 5.3.0 on PATH as `z3-<version>`

```bash
opam switch create fstar ocaml-base-compiler.5.3.0
eval $(opam env --switch=fstar)
```

### Step 1: Clone

`master` is the development branch (the old `fstar2` branch is obsolete). F*,
Pulse (`pulse/`) and KaRaMeL (`karamel/` submodule) live in one repository.

```bash
git clone https://github.com/FStarLang/FStar.git
cd FStar
git submodule update --init      # karamel, ulib/c/mimalloc
```

### Step 2: Dependencies

```bash
opam install --deps-only ./fstar.opam --yes
bash .scripts/get_fstar_z3.sh "$HOME/.local/bin"   # installs z3-4.8.5 ... z3-5.3.0
```

### Step 3: Build

```bash
make -j$(nproc)          # same as `make 3`: F* with Pulse built in, plus krml
```

Bootstrap stages: stage 0 (checked-in OCaml snapshot) → stage 1 → stage 2
(F*) → stage 3 (stage 2 + Pulse plugin + verified Pulse library). The result
is installed in `stage3/out/` and `out/` points to it:

```
FStar/
├── out -> stage3/out
│   ├── bin/fstar.exe, bin/krml
│   └── lib/fstar/{ulib,ulib.checked,pulse/...}
├── bin/fstar.exe -> ../out/bin/fstar.exe
├── karamel/            # submodule
└── pulse/              # Pulse sources
```

`fstar.exe` finds the Pulse library automatically — no `--include` needed.
Use `FSTAR_EXE=/path/to/FStar/out/bin/fstar.exe` in project Makefiles, or put
`FStar/out/bin` on PATH.

## Setup Script Template

```bash
#!/usr/bin/env bash
set -euo pipefail
# Prefer the binary nightly; build from source only if FSTAR_FROM_SOURCE=1.
if [ "${FSTAR_FROM_SOURCE:-0}" != 1 ]; then
  curl -fsSL https://aka.ms/install-fstar | bash -s -- --nightly
  export PATH="$HOME/.local/bin:$PATH"
else
  SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
  FSTAR_HOME="$SCRIPT_DIR/tools/FStar"
  JOBS="${JOBS:-$(nproc 2>/dev/null || echo 4)}"
  if [ -d "$FSTAR_HOME/.git" ]; then
    git -C "$FSTAR_HOME" pull --ff-only
  else
    git clone https://github.com/FStarLang/FStar.git "$FSTAR_HOME"
  fi
  cd "$FSTAR_HOME"
  git submodule update --init
  opam install --deps-only ./fstar.opam --yes
  bash .scripts/get_fstar_z3.sh "$HOME/.local/bin"
  make -j"$JOBS"
  export PATH="$FSTAR_HOME/out/bin:$HOME/.local/bin:$PATH"
fi
fstar.exe --version
```

## Build Targets Reference

| Target | What it builds |
|--------|----------------|
| `make` / `make build` / `make 3` | F* + Pulse + krml, installed in `stage3/out`, `out` symlink |
| `make 2` | F* without Pulse (`stage2/out`) |
| `make 1`, `make 0` | Earlier bootstrap stages |
| `make install PREFIX=...` | Install stage 3 and krml |
| `make package` | Binary package (like the nightly) |
| `make test` | Full test suite (long) |

`FORCE=1` makes the Makefile rebuild more eagerly if you suspect stale state.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| opam dependency conflicts | Fresh switch: `opam switch create fstar ocaml-base-compiler.5.3.0`, then `opam install --deps-only ./fstar.opam` |
| `Could not find Z3` / wrong version | Put `z3-5.3.0` (and older versions for projects pinning them via `--z3version`) on PATH with `.scripts/get_fstar_z3.sh DIR` |
| Strange stage-1 OCaml errors | `make -C stage0 clean && make -j$(nproc)` |
| Pulse build picks an old `fstar.exe` | Do not put an older F* first on PATH; the top-level make passes `FSTAR_EXE` explicitly |
| `make -C pulse clean` deleted tracked dune files | `git checkout pulse/` |
| Project uses removed flags (`--codegen krml`, `--extract_module`, `--split_queries`, `--use_hints`, ...) | See `CHANGES.md` and the `extraction`/`fstarverifier` skills |

## Additional Resources

- [F* GitHub repository](https://github.com/FStarLang/FStar) — `INSTALL.md`, `CHANGES.md`
- [F* tutorial](https://fstar-lang.org/tutorial/)
- See the `projectsetup` skill for a project Makefile
- See the `extraction` skill for extracting verified code to C/OCaml/Rust
- See the `fstarmcp` skill for incremental typechecking via the MCP server

## Building the F* MCP Server

The F* MCP server enables incremental typechecking (see the `fstarmcp` skill).
It is a Rust project that requires `cargo` (the Rust build tool).

### Prerequisites

Install Rust via [rustup](https://rustup.rs/) if not already installed:

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"
```

### Clone and Build

```bash
# Clone alongside the FStar repo
git clone https://github.com/FStarLang/fstar-mcp.git
cd fstar-mcp

# Build (release mode)
cargo build --release
```

The binary is at `fstar-mcp/target/release/fstar-mcp`.

### Add to Setup Script

Extend the setup script template above with:

```bash
# --- F* MCP Server ---
FSTARMCP_REPO="https://github.com/FStarLang/fstar-mcp.git"
FSTARMCP_HOME="$SCRIPT_DIR/tools/fstar-mcp"

if [ -d "$FSTARMCP_HOME/.git" ]; then
    git -C "$FSTARMCP_HOME" pull --ff-only
else
    git clone "$FSTARMCP_REPO" "$FSTARMCP_HOME"
fi

cd "$FSTARMCP_HOME"
cargo build --release
echo "fstar-mcp ready: $FSTARMCP_HOME/target/release/fstar-mcp"
```
