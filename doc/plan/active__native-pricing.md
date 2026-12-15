# Native numerical pricing

Python owns request handling, instrument specifications, agent composition,
market binding and route eligibility. Every accelerated result must agree
with the reference on matched work and include an end-to-end comparison
with a vectorized alternative. Linear owns status.

| Ticket | Scope | Status |
| --- | --- | --- |
| QUA-1309 | Compact CRR American puts and supplied binomial lattice rollback | Done ([#901](https://github.com/steveya/trellis/pull/901)) |
| QUA-1310 | Reused directional factors and batched Heston ADI solves | In Progress |

## Measurements

On Apple M1 Pro, CPython 3.10 and NumPy 2.2.6, two runs of
`python3 -m scripts.benchmark_native_crr` produced these ranges of warm
medians in milliseconds. Each run used seven samples with a one-year,
500-step ATM put at spot 100, rate 5% and volatility 20%. Every route
returned 6.088810110703037. Times exclude import, compilation and agent work.

| Public computation | Reference | Vectorized NumPy | C++ enabled |
| --- | ---: | ---: | ---: |
| Scalar helper | 221.4 | 1.94–1.98 | 0.086–0.087 |
| Compile, build and price on a dense lattice | 219.4–219.7 | 6.96–7.47 | 4.89–5.36 |
| Rollback on an existing lattice | 208–212 | included above | 0.077–0.085 |

For a one-year ATM Heston call the default 80 × 36 × 120 grid returned
10.407673306569984 in all three modes. The first seven-sample trial of
`python3 -m scripts.benchmark_native_adi` measured 615 ms reference,
33.6 ms vectorized NumPy and 2.52 ms with C++ on the same machine while
the lattice test gate was running. These times include market binding,
grid setup, interpolation and result construction with transform diagnostics
off. The C++ implementation also moves stencil evaluation inside the sweep,
which the earlier 9.54 ms batched-solve prototype left in Python.

No production frequency data was available. The local study found little
incremental gain over optimized vectorization for callable bonds and
Bermudan swaptions. Shared normal generation and vector exponential costs
dominated the tested Monte Carlo path loop. Keep those separate from this
migration and reassess on representative traffic.
