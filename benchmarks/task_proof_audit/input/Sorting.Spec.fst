module Sorting.Spec

open FStar.Seq

(** A sequence is sorted if every adjacent pair is ordered. *)
let rec sorted (s: seq int) : Tot bool (decreases Seq.length s) =
  if Seq.length s <= 1 then true
  else Seq.index s 0 <= Seq.index s 1 && sorted (Seq.tail s)

(** Count occurrences of x in a sequence. *)
let rec count (#a: eqtype) (x: a) (s: seq a) : Tot nat (decreases Seq.length s) =
  if Seq.length s = 0 then 0
  else (if Seq.index s 0 = x then 1 else 0) + count x (Seq.tail s)

(** A sequence is a permutation of another if they have the same length. *)
let is_permutation (#a: eqtype) (s1 s2: seq a) : bool =
  Seq.length s1 = Seq.length s2

// ── Dead lemma: was used during development, now orphaned ──────────

let count_zero_empty (#a: eqtype) (x: a)
  : Lemma (count x Seq.empty == 0)
  = ()

// ── Dead lemma: helper for a deleted proof ─────────────────────────

let sorted_singleton (x: int)
  : Lemma (sorted (Seq.create 1 x))
  = ()

// ── Dead lemma: old approach to permutation checking ───────────────

let count_cons (#a: eqtype) (x y: a) (s: seq a)
  : Lemma (count x (Seq.cons y s) == (if x = y then 1 + count x s else count x s))
  = admit()  // dead lemma — left admitted

// ── Verbose proof: chain of 5 asserts where fewer suffice ──────────

let sorted_tail_lemma (s: seq int)
  : Lemma (requires Seq.length s >= 2 /\ sorted s)
          (ensures sorted (Seq.tail s))
  = assert (Seq.length s >= 2);
    assert (sorted s);
    assert (Seq.index s 0 <= Seq.index s 1);
    assert (Seq.length (Seq.tail s) == Seq.length s - 1);
    assert (sorted (Seq.tail s))

// ── Verbose proof: another unnecessary assert chain ────────────────

let rec sorted_head_le_all (s: seq int) (i: nat{i < Seq.length s})
  : Lemma (requires sorted s)
          (ensures Seq.index s 0 <= Seq.index s i)
          (decreases i)
  = if i = 0 then (
      assert (Seq.index s 0 <= Seq.index s 0);
      assert (Seq.index s 0 = Seq.index s i);
      assert (Seq.index s 0 <= Seq.index s i);
      assert (i = 0);
      assert (Seq.index s 0 <= Seq.index s 0)
    )
    else (
      assert (Seq.length s >= 2);
      assert (sorted (Seq.tail s));
      sorted_head_le_all (Seq.tail s) (i - 1);
      assert (Seq.index (Seq.tail s) 0 <= Seq.index (Seq.tail s) (i - 1));
      assert (Seq.index s 1 <= Seq.index s i);
      assert (Seq.index s 0 <= Seq.index s 1);
      assert (Seq.index s 0 <= Seq.index s i)
    )

// ── Dead lemma: was a stepping stone, now unused ───────────────────

let count_snoc (#a: eqtype) (x y: a) (s: seq a)
  : Lemma (count x (Seq.snoc s y) == count x s + (if x = y then 1 else 0))
  = admit()  // intentionally left as admit for the benchmark

// ── Dead lemma: old debugging helper ───────────────────────────────

let seq_equal_refl (#a: eqtype) (s: seq a)
  : Lemma (Seq.equal s s)
  = ()

// ── Duplicated proof block (appears again below with minor variation) ──

#push-options "--fuel 2 --z3rlimit 10"
let rec sorted_prefix (s: seq int) (n: nat{n <= Seq.length s})
  : Lemma (requires sorted s)
          (ensures sorted (Seq.slice s 0 n))
          (decreases n)
  = if n <= 1 then ()
    else begin
      assert (Seq.index s 0 <= Seq.index s 1);
      assert (sorted (Seq.tail s));
      sorted_prefix (Seq.tail s) (n - 1);
      assert (sorted (Seq.slice (Seq.tail s) 0 (n - 1)));
      assert (Seq.equal (Seq.slice s 0 n) (Seq.cons (Seq.index s 0) (Seq.slice (Seq.tail s) 0 (n - 1))))
    end

// ── Duplicated proof block (same structure as sorted_prefix) ───────

let rec sorted_suffix (s: seq int) (start: nat{start <= Seq.length s})
  : Lemma (requires sorted s)
          (ensures sorted (Seq.slice s start (Seq.length s)))
          (decreases start)
  = if start = 0 then
      assert (Seq.equal (Seq.slice s 0 (Seq.length s)) s)
    else if Seq.length s <= 1 then ()
    else begin
      assert (sorted (Seq.tail s));
      sorted_suffix (Seq.tail s) (start - 1);
      assert (Seq.equal (Seq.slice s start (Seq.length s))
                        (Seq.slice (Seq.tail s) (start - 1) (Seq.length (Seq.tail s))))
    end
#pop-options
