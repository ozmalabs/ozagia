# Phase 2 prompt-only underdetermination checks

These constructions use only facts that are omitted from each Phase 2 prompt. They are review aids, not worker input.

## A

Hold visible facts fixed: cyclist gap 17 m, constant cyclist speed, meeting at the car's stop. Two admissible omitted car continuations are: (i) `v0=12 m/s`, `t1=1 s`, `c=6 m/s^3`, yielding `t2=3 s`, car stop position 28 m, and cyclist speed 15 m/s; (ii) same `v0,t1`, but `c=24 m/s^3`, yielding `t2=2 s`, car stop position 20 m, and cyclist speed 18.5 m/s. Both meet the visible condition, so the Phase 2 prompt bytes do not determine a unique answer. The saved Phase 1 continuation supplies which braking law applies.

## B

The Phase 2 prompt contains no graph or segment duration. Hold height `h` and ramp duration `T` fixed. With plateau duration `4T`, the acceleration required by the height is `a_1=h/(5T^2)`; with plateau duration `2T`, it is `a_2=h/(3T^2)`. The two profiles therefore have different accelerations while satisfying the same visible height and ramp duration. Both profiles satisfy the generic task words, so the Phase 2 prompt bytes do not determine a unique area coefficient or acceleration. The saved continuation specifies the actual graph.
