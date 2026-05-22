module Sorting.Spec

open FStar.Seq

val sorted: seq int -> bool
val count: #a:eqtype -> a -> seq a -> nat
val is_permutation: #a:eqtype -> seq a -> seq a -> bool
val sorted_tail_lemma: s:seq int ->
  Lemma (requires Seq.length s >= 2 /\ sorted s)
        (ensures sorted (Seq.tail s))
val sorted_head_le_all: s:seq int -> i:nat{i < Seq.length s} ->
  Lemma (requires sorted s)
        (ensures Seq.index s 0 <= Seq.index s i)
val sorted_prefix: s:seq int -> n:nat{n <= Seq.length s} ->
  Lemma (requires sorted s)
        (ensures sorted (Seq.slice s 0 n))
val sorted_suffix: s:seq int -> start:nat{start <= Seq.length s} ->
  Lemma (requires sorted s)
        (ensures sorted (Seq.slice s start (Seq.length s)))
