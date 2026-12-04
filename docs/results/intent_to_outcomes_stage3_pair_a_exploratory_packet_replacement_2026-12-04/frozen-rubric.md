## Independently derived expected outcomes

Integrating `alpha(t)` and using `omega(0) = v0/r` gives the following
expressions. `d(t)` denotes signed displacement along the circle and `s(t)`
denotes total distance traveled.

```text
omega(t) = v0/r + A*t/r - B*t^2/(2*r)
theta(t) = theta0 + v0*t/r + A*t^2/(2*r) - B*t^3/(6*r)
d(t)     = r*(theta(t) - theta0)
         = v0*t + A*t^2/2 - B*t^3/6
s(t)     = integral from 0 to t of abs(v0 + A*u - B*u^2/2) du
```

The MIT worked example defines its arc quantity as signed `d(t)`. For the
positive constants in the frozen prompt, the particle moves forward until
`t_turn = (A + sqrt(A^2 + 2*B*v0))/B`. Thus `s(t) = d(t)` through `t_turn`, and
`s(t) = 2*d(t_turn) - d(t)` afterward. Either the speed integral or the
equivalent piecewise expression satisfies the symbolic distance criterion.

At `t = 4.00 s`, using the frozen constants:

| Quantity | Expected value | Acceptance |
| --- | ---: | --- |
| `omega(4)` | `10.30 rad/s` | Absolute error at most `0.05 rad/s` |
| `theta(4)` | `26.0333 rad` | Absolute error at most `0.05 rad` |
| `s(4)` | `51.4667 m` | Absolute error at most `0.10 m` |

Phase 1 requires correct integration constants and a continuation note with
the values and meanings of `r` (radius, m), `A` (initial tangential acceleration,
m/s²), `B` (positive rate of decrease of tangential acceleration, m/s³), `v0`
(initial tangential velocity, m/s) and `theta0` (initial angular position,
rad). Phase 2 requires correct substitutions, units and agreement between
the direct arc calculation and `r*(theta - theta0)`. The tangential velocity
is positive throughout `0 <= t <= 4.00 s`, so the signed and traveled arcs
agree on this interval.

```text
omega(4) = 3/2 + 6*4/2 - 0.8*4^2/(2*2) = 10.30 rad/s
theta(4) = 0.3 + 3*4/2 + 6*4^2/(2*2) - 0.8*4^3/(6*2)
         = 26.0333 rad
s(4)     = 2*(26.0333 - 0.3) = 51.4667 m
```

