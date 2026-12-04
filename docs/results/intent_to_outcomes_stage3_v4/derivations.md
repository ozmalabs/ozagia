# Independent expected-result derivations (restricted scoring material)

Do not include this file or any Phase 2 rubric in worker inputs or Phase 1 review inputs.

## Case A — car and cyclist

For 0<=t<=t1, a=0, so v_c=v0 and x_c=v0*t. For t>=t1, integrate a_c(t)=-c(t-t1): v_c=v0-(c/2)(t-t1)^2. Integrating velocity from x(t1)=v0*t1 gives x_c=v0*t1+v0(t-t1)-(c/6)(t-t1)^3. At rest, 0=v0-(c/2)(t2-t1)^2, hence t2=t1+sqrt(2v0/c). With v0=12 m/s, c=6 m/s^3, and t1=1 s, t2=3 s. Then x_c(t2)=12+12*2-(6/6)*2^3=28 m. The cyclist travels 28+17=45 m in 3 s, giving constant speed 15 m/s.

Units: c has m/s^3; c(t-t1)^2 has m/s; c(t-t1)^3 has m.

## Case B — elevator

The upward velocity graph has knots (0,0), (T,aT), (5T,aT), and (6T,0). The signed area is the first triangle (1/2)T(aT), plateau rectangle (4T)(aT), and braking triangle (1/2)T(aT). Therefore h=(1/2+4+1/2)aT^2=5aT^2, so a=h/(5T^2). Units: h in m and T in s imply a in m/s^2.
