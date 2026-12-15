Pricing
=======

Three Ways to Price
-------------------

**1. Direct** (quant writing code):

.. code-block:: python

   from trellis import price, Bond, YieldCurve
   result = price(bond, curve, settlement)

**2. Session** (trader in a notebook):

.. code-block:: python

   s = Session(curve=curve)
   result = s.price(bond)

**3. Natural language** (anyone):

.. code-block:: python

   result = trellis.ask("Price a 5Y cap at 4%")

For fixed-rate bonds, the returned ``PricingResult`` now includes a solved
``ytm`` alongside ``clean_price``, ``dirty_price``, and
``accrued_interest``. Trellis computes accrued interest from the bond's coupon
schedule and day-count convention, and solves ``ytm`` as a nominal annual
yield compounded at the bond coupon frequency. Current bond reporting does not
model ex-coupon windows or settlement-lag conventions, so exact street parity
outside that scope should still be validated explicitly.

Unified Runtime Boundary
------------------------

``trellis.ask(...)``, ``Session.ask(...)``, ``Session.price(...)``,
``Session.greeks(...)``, ``Session.analyze(...)``, and ``Pipeline.run()`` now
all compile into a platform request and execute through
``trellis.platform.executor.execute_compiled_request(...)``.

That unification is intentionally internal: the user-facing return types stay
the same, so ``AskResult``, ``PricingResult``, ``BookResult``, and the
analytics containers remain the notebook and scripting contracts.

Convenience market-data helpers such as ``Session(data_source="mock")`` still
work, but they now normalize into an explicit sandbox execution context behind
the scenes instead of defining a separate runtime path.

Bounded FpML Rates Pricing
--------------------------

The authoritative support levels and evidence links are published in the
:doc:`../developer/fpml_support_matrix`. In particular, **inspected** means the
document profile and identity were accepted; only **executable** rows can
produce a price.

The internal platform request API can price three admitted FpML rates cohorts:
one FpML 5.13 confirmation ``dataDocument`` containing either a regular,
single-currency, constant-notional fixed-float swap or a physically settled
European payer/receiver swaption on that swap, or a regular single-currency
cap or floor strip. The request must identify the party whose NPV is required:

.. code-block:: python

   from trellis.agent.platform_requests import (
       compile_platform_request,
       make_fpml_request,
   )
   from trellis.agent.trade_envelope import TradeEnvelope, TradeParty
   from trellis.platform.executor import execute_compiled_request

   request = make_fpml_request(
       fpml_bytes,
       source_view="confirmation",
       source_version="5-13",
       trade_envelope=TradeEnvelope(
           source_format="fpml",
           source_view="confirmation",
           source_version="5-13",
           parties=(
               TradeParty("PARTY-A", role="valuation_party"),
           ),
       ),
       market_snapshot=session.market_snapshot,
       settlement=session.settlement,
       measures=["price"],
   )
   compiled = compile_platform_request(request)
   result = execute_compiled_request(
       compiled,
       session.to_execution_context(run_mode="sandbox"),
   )

The compiler securely inspects the XML, reconciles document identity, and maps
the economics to ``StaticLegContractIR`` or ``ContractIR`` with a complete
nested swap. The swaption reuses the ordinary structural Black-76 path. A cap
or floor maps to the existing ``PeriodRateOptionStripLeg`` and its existing
analytical declaration; buyer value is receive-side and seller value is the
opposite signed result. Neither product introduces an FpML-specific pricing
helper. The compiler does not ask an LLM to interpret the XML or generate
pricing code. Missing
valuation perspective returns a clarification blocker instead of choosing a
party. Amortizing, compounding, stubbed, cross-currency, lifecycle-rich, and
other unsupported trades remain blocked, as do end-of-month rolls and
unclassified vendor extension elements. Pricing also requires a deterministic
valuation date and rejects unpaid floating coupons that already require a
historical fixing. The reusable static-leg execution runtime can consume such
fixings for explicit coupon obligations, but the bounded FpML mapper does not
yet admit seasoned or irregular imported schedules into that lane.
Cash-settled, Bermudan/American, straddle, partial-exercise,
and unsettled-premium swaptions remain blocked. A historical settled premium is
reported separately and is not included in the option value or route identity.
Cap/floor collars, stepped strikes, spreads, nonunit gearing, averaging,
compounding, amortization, extra payments, early termination, and unsettled
premiums remain blocked.
This is bounded interoperability, not general FpML pricing coverage.

The same economic boundary applies to native callable collars. Trellis can
price explicitly scheduled non-callable cap, floor, and collar legs, including
irregular periods with authored fixing and payment dates. It cannot currently
price a party-controlled termination of the remaining collar. Supplying call
terms to the vanilla analytical or Monte Carlo strip helpers raises instead of
ignoring them. The ``P004`` pricing request therefore returns an expected
``dynamic_composition`` block naming the missing callable-collar control and
continuation capabilities; it does not return the static-leg proxy value.

The ``P003`` FX knock-in comparison is also deliberately bounded. It prices a
zero-rebate contract on a uniform daily discrete grid with 252 observations
and Monte Carlo steps, 120,000 paths, and seed 42. Both the analytical
discrete-monitoring adjustment and Monte Carlo barrier monitor consume that
authored frequency. A continuous-monitoring request is not supported by this
FX comparison route and is rejected rather than approximated silently.

``source_reference`` is an audit label, not a location that Trellis fetches.
The caller must supply the XML bytes inline; the importer performs no network
or external-entity resolution. A blocked compile returns a ``blocker_report``
and, after XML inspection, a body-free ``import_report``. Missing caller-owned
terms such as ``valuation_party_id`` or valuation date are clarification gaps;
unsupported views, versions, lifecycle content, products, or conventions are
support-boundary blockers. Neither outcome invokes code generation or changes
the pricing library.

The checked-in ``TASKS_FPML_CONFORMANCE.yaml`` pack provides reproducible
evidence for this boundary. It compares each admitted FpML cohort with an
independently specified native Trellis contract across economic identity,
structural route, market binding, and price, and verifies that operational
envelope labels do not change economics. Its negative cases require exact
clarification or unsupported-contract blockers. The pack is deterministic and
does not call the builder, code generator, quant reviewer, model validator, or
recovery agent; passing it does not imply support beyond the cohorts listed
above.

The Payoff Framework
--------------------

For instruments beyond bonds, use the ``Payoff`` protocol:

.. code-block:: python

   from trellis import CapPayoff, CapFloorSpec, price_payoff, MarketState
   from trellis.core.types import Frequency

   spec = CapFloorSpec(notional=1e6, strike=0.04,
                        start_date=start, end_date=end,
                        frequency=Frequency.QUARTERLY)
   cap = CapPayoff(spec)

   ms = MarketState(as_of=settle, settlement=settle,
                     discount=curve, vol_surface=FlatVol(0.20))
   pv = price_payoff(cap, ms)

Payoff ``requirements`` now use canonical market-data capability names. The
main labels are:

- ``discount_curve``
- ``forward_curve``
- ``fixing_history``
- ``black_vol_surface``
- ``credit_curve``
- ``fx_rates``
- ``spot``
- ``local_vol_surface``

The execution layer also now has a public payoff adapter:
``trellis.core.ExecutionBackedPayoff`` wraps an admitted
``trellis.execution.ContractExecutionIR`` and lets ``price_payoff(...)``
price it through the same capability-checked public boundary as ordinary
hand-written payoffs. The admitted cap/floor wrappers under
``trellis.instruments._agent`` now use that execution-backed path as thin
compatibility shells rather than carrying separate local repricers. The same
public execution boundary now also supports the bounded callable-bond dynamic
execution slice, so an admitted callable-bond ``DynamicContractIR`` can execute
through the shared payoff surface once it has been lowered into
``ContractExecutionIR``.
Floating coupon execution artifacts with explicit fixing dates declare
``fixing_history`` in their complete execution requirements. When
``ExecutionBackedPayoff`` receives a ``valuation_date`` execution term, its
capability preflight omits that requirement while every unpaid fixing remains
future. After a fixing becomes historical, the history must contain that exact
date or pricing fails closed. Without a valuation date, preflight remains
conservative and requires the indexed history binding.

Task Diagnostics And Honest Blocks
----------------------------------

Task and eval runs persist diagnosis packets and Markdown dossiers under
``task_runs/diagnostics/``. For stochastic-volatility tasks, those packets may
include a ``computational_problem`` block that records the target bucket,
model-parameter semantics, selected validation bundle, and any repair packet.

The key user-facing rule is that a blocked stochastic-vol task can be the
correct result. Heston pricing consumes explicit Heston model parameters; a
Black implied-vol surface is market evidence or a calibration target unless a
recorded calibration problem produces model parameters from it. Unsupported
Gauss-Laguerre Heston, Bates shapes outside the checked European vanilla
FFT/MC boundary, SLV/LSV, or path-dependent Heston control shapes therefore
fail closed with structured blockers instead of falling back to a nearby
vanilla adapter. See
:doc:`../developer/stochastic_vol_computational_ir` for the developer-facing
notation and triage lifecycle.

FX Vanilla Options
------------------

FX vanilla routes first resolve spot FX, domestic discounting, foreign
discounting, Black volatility, and contract terms. Analytical adapters pass
that resolved basis to the raw Garman-Kohlhagen kernel. Monte Carlo adapters
construct GBM with domestic-minus-foreign drift, a generic Monte Carlo engine,
and a terminal-only call/put payoff, then discount domestically. Product-level
FX vanilla pricing helpers remain available for compatibility and reference,
but generated task adapters do not use them as route authority.

The corresponding quanto routes now follow the same composition rule. Both
methods start with ``resolve_quanto_inputs`` so the exact underlier, FX pair,
curves, volatility surfaces, and correlation source remain visible. The
analytical adapter forms the quanto-adjusted forward and calls the Black-76
call or put kernel before domestic discounting. The Monte Carlo adapter builds
the two-factor correlated process, generic engine, joint initial state, and
terminal-only payoff explicitly. QMC uses that same simulation lane with
seeded two-factor Sobol shocks. Checked-in adapters under
``trellis.instruments._agent`` remain compatibility artifacts and examples;
the primitive contract, not a product-pricing wrapper, is authoritative.

European Digital Options
------------------------

For a European cash-or-nothing or asset-or-nothing equity digital, the
analytical task route selects a Black-76 basis kernel from the declared payout
and call/put orientation. The adapter first uses the shared single-state
diffusion resolver for time, rate, volatility, carry, and option type, then
uses shared forward, discount, and terminal-payoff primitives around the
selected kernel. It applies notional once and applies ``cash_payoff`` only for
cash settlement.

This makes the supported boundary visible: European exercise, lognormal equity
dynamics, deterministic rates, and strict terminal indicators. Unknown payout
or option types fail instead of being treated as puts or cash digitals. The
product-level analytical function remains a compatibility reference for cash
digitals; task construction uses the basis kernels directly.

Scheduled Observation Returns
-----------------------------

For a payoff that sums returns between consecutive observation dates, use the
generic observation-return contract instead of writing a full-path loop. The
contract keeps local and global bounds explicit, while the payoff tells the
Monte Carlo engine to retain only the previous observed level and accumulated
return:

.. code-block:: python

   from trellis.models.monte_carlo.engine import MonteCarloEngine
   from trellis.models.observation_returns import (
       ObservationReturnContract,
       observation_return_payoff,
   )
   from trellis.models.processes.gbm import PiecewiseConstantGBM

   terms = ObservationReturnContract(
       observation_times=(0.25, 0.5, 0.75, 1.0),
       direction="up",
       local_floor=0.0,
       local_cap=0.08,
       global_floor=0.0,
       global_cap=0.20,
       payoff_scale=100.0,
   )
   payoff = observation_return_payoff(
       terms,
       maturity=1.0,
       n_steps=252,
   )
   result = MonteCarloEngine(
       PiecewiseConstantGBM(
           interval_ends=terms.observation_times,
           mus=(0.03, 0.03, 0.03, 0.03),
           sigmas=(0.18, 0.19, 0.20, 0.21),
       ),
       n_paths=100_000,
       n_steps=252,
       seed=42,
       method="exact",
   ).price(
       100.0,
       1.0,
       payoff,
       discount_rate=0.03,
       return_paths=False,
   )

The observation times must map exactly to distinct simulation steps. Analytical code
can reuse the same ``ObservationReturnContract`` and
``bounded_observation_return_sum(...)`` inside
``gauss_hermite_product_expectation(...)`` when interval shocks are independent
standard normals. Correlated returns, stochastic-volatility state, or
nonpositive observables require a different model-specific composition.

For an unbounded reset-style option, compose each observation interval as a
unit-strike Black-76 call or put on the forward return and apply carry and
discounting explicitly. For local or global bounds, use the contract and
bounded accumulator inside the product expectation shown above. The retained
``price_equity_cliquet_option_analytical`` and
``price_equity_cliquet_option_monte_carlo`` functions are useful independent
references for these supported cases, but generated adapters are expected to
assemble the public primitives directly.

Arithmetic Asian Composition
----------------------------

European fixed-strike arithmetic averages use the same composition rule. Bind
the market once, declare the observation schedule and equal weights, then pass
the derivative-specific call or put settlement into the generic reduced-state
payoff:

.. code-block:: python

   from trellis.core.differentiable import get_numpy
   from trellis.models.monte_carlo.engine import MonteCarloEngine
   from trellis.models.observation_aggregation import (
       WeightedObservationContract,
       weighted_observation_payoff,
   )
   from trellis.models.processes.gbm import GBM
   from trellis.models.resolution.single_state_diffusion import (
       resolve_single_state_diffusion_inputs,
   )

   resolved = resolve_single_state_diffusion_inputs(market_state, spec)
   times = (0.25, 0.50, 0.75, 1.0)
   averaging = WeightedObservationContract(
       observation_times=times,
       weights=(0.25, 0.25, 0.25, 0.25),
   )
   n_steps = averaging.resolve_uniform_grid_steps(
       maturity=resolved.maturity,
       max_steps=4096,
   )
   np = get_numpy()
   payoff = weighted_observation_payoff(
       averaging,
       maturity=resolved.maturity,
       n_steps=n_steps,
       settlement_fn=lambda average: np.maximum(
           average - resolved.strike, 0.0
       ),
   )
   result = MonteCarloEngine(
       GBM(
           mu=resolved.rate - resolved.dividend_yield,
           sigma=resolved.sigma,
       ),
       n_paths=50_000,
       n_steps=n_steps,
       seed=42,
       method="exact",
   ).price(
       resolved.spot,
       resolved.maturity,
       payoff,
       discount_rate=resolved.rate,
       return_paths=False,
   )
   pv = resolved.notional * result["price"]

The analytical comparison lane uses the same times and weights with
``single_factor_lognormal_sum_contract(...)``,
``weighted_lognormal_sum_moments(...)``, and
``match_lognormal_moments(...)``. Pass the matched mean and effective
volatility to ``black76_call(...)`` or ``black76_put(...)``, then apply the
discount factor and notional explicitly.

This admitted composition is intentionally narrow. Observation dates must map
exactly and distinctly to a grid within the declared search bound. Geometric
averages, floating-strike averages, multi-asset averages, non-European
exercise, and stochastic-volatility dynamics need different contracts and
fail closed. The functions in ``trellis.models.asian_option`` remain
compatibility and independent-comparison references, not generated-route
construction authority.

Fixed Lookback Composition
--------------------------

The admitted analytical route is also composed rather than delegated to a
product pricer. It resolves runtime spot, maturity, rate, dividend carry,
strike-coordinate Black volatility, and discounting with
``resolve_scalar_diffusion_market_inputs(...)``; normalizes call or put
semantics; and evaluates the fixed-strike continuous-lookback formula with
``standard_normal_cdf(...)``. Scaled Gaussian tail terms are evaluated through
``standard_normal_logcdf(...)`` so low-volatility, nonzero-carry requests do
not lose a material correction term. Generated code owns the running
maximum/minimum branches, expiry settlement, and notional. When rate minus
dividend carry is zero, it uses the analytic formula limit instead of
perturbing market data.

The observed maximum for a call must be at least the contract spot; the
observed minimum for a put must be at most the contract spot. A runtime spot
binding is included in the effective maximum or minimum, which lets the normal
spot-bump Delta workflow reprice the same path-state contract. The F011
FinancePy comparison therefore reports both price and Delta without a
lookback-specific Greek function.

The admitted fixed-strike continuous-lookback Monte Carlo task route is built
from reusable transition primitives. It binds spot, maturity, rate, carry,
scalar volatility, and discounting with
``resolve_scalar_diffusion_market_inputs(...)``; normalizes call or put
semantics; declares one ``ConditionalBridgeExtremumContract`` over every exact
GBM transition; and runs the resulting ``StateAwarePayoff`` through
``MonteCarloEngine``. The reducer starts from the supplied running maximum or
minimum, or from spot when no prior extremum is supplied.

An integer ``seed`` reproduces both the process and conditional-bridge random
streams while keeping those streams independent. Passing ``seed=None`` requests
nondeterministic engine execution. Standard error follows the generic Monte
Carlo engine convention and is validated internally; the scalar
``Payoff.evaluate()`` result exposes only the final PV. Comparison with the
retained structured helper is statistical rather than a same-seed path replay.
At least two paths are required so the generated route always has meaningful
estimator evidence.

The legacy comparison requests ``T30`` and ``T96`` bind this route to the
``equity_barrier_smile`` scenario and make their statistical controls part of
the request: 80,000 paths, 96 time steps, and seed 42. They compare the Monte
Carlo PV to the fixed-strike continuous analytical PV with a 1.25% relative
tolerance. Reproducing those proof results therefore requires preserving the
authored controls; changing path count, time grid, or seed defines different
numerical evidence.
The analytical target is named ``conze_viswanathan_analytical`` to match the
fixed-strike formula actually exercised by the library.
For typed workflows, ``make_lookback_option_contract(...)`` constructs this
same bounded semantic contract and ``compile_semantic_contract(...)`` accepts
``analytical`` and ``monte_carlo`` as its two method surfaces. The factory
requires one underlier, an expiry schedule, and a finite positive running
extreme; compilation does not infer unsupported lookback variants.

Generated code applies strike, notional, expiry settlement, discounting, and
estimator checks. This lane requires ``lookback_type="fixed_strike"``,
``monitoring_style="continuous"``, European exercise, and exact
constant-parameter scalar GBM dynamics. Discrete monitoring, floating strike,
multiple simultaneous stochastic extrema, local or stochastic volatility,
jumps, and approximate transition schemes need different contracts and fail
closed before code generation. An omitted or conflicting strike/monitoring
style also fails closed instead of inheriting ``fixed_strike`` or
``continuous`` defaults. The analytical compatibility wrapper and the
functions in ``trellis.models.lookback_option`` remain available as
independent-comparison references, not generated-route construction authority.

Variance Swap Composition
-------------------------

The admitted variance-swap task routes are assembled from reusable pieces. The
Monte Carlo lane binds spot, maturity, rate, carry, scalar volatility, and
discounting with ``resolve_scalar_diffusion_market_inputs(...)``; declares the
uniform observation grid with ``SquaredLogReturnContract``; and passes the
matching reducer through ``MonteCarloPathRequirement`` and
``StateAwarePayoff``. Generated code applies historical realized variance,
the variance strike, notional, and discounting after evaluating the path
statistic. The product-level variance-swap functions remain available as
compatibility and comparison references.

The analytical comparison lane uses ``year_fraction(...)``,
``linear_interp(...)``, and ``discount_factor_from_zero_rate(...)``. It accepts
at least two positive volatility quotes on positive, strictly increasing
strikes, interpolates the at-the-money volatility at runtime spot, and reports
both price and ``fair_strike_variance`` from the FinancePy-compatible
smile-slope approximation. When explicit volatility quotes are absent, it
samples the Black surface at the strike grid. Duplicate, descending,
non-finite, nonpositive, or mismatched grids are rejected.

This route requires ``annualization_convention="per_year"`` and uses
``annualization_factor=1/maturity``. The current admitted surface is a
single-underlier, constant-scalar-volatility GBM with deterministic rates and
carry and uniformly spaced observations. A volatility smile, local or
stochastic volatility, irregular sampling, or a different annualization
convention needs a different route and fails closed rather than being silently
collapsed into this approximation.

The analytical lane is also intentionally narrow. It is not full model-free
log-contract or static option-strip replication, and explicit volatility
quotes do not move under a separate Black-surface bump. A true replication
route needs an additional contract for option-price integration, truncation,
interpolation, and numerical-error evidence.

The P001 Bermudan best-of-two rainbow proof is also exposed this way for
task compatibility. Its checked-in ``_agent`` adapter delegates to the
``trellis.execution`` Bermudan best-of basket shim, which reuses the route-free
execution IR Monte Carlo and lattice visitors. This is a bounded proof for the
named AAPL/MSFT two-underlier task, not a general multi-asset Bermudan rainbow
product claim.

Rates Calibration
-----------------

Cap/floor and swaption quotes use the same explicit multi-curve discipline.
The calibration helpers in ``trellis.models.calibration.rates`` solve for a
flat Black volatility against the selected discount and forecast curves, and
the returned calibration result keeps the selected curve names plus any caller
labels for the volatility or correlation source. Those helpers now also record
the typed ``SolveRequest`` payload and solved result metadata used for the
scalar root solve, so the calibration run is replayable without re-resolving
market data or reverse-engineering solver inputs from backend-specific calls.

Calibration workflows now also expose an explicit quote-map contract. Supported
quote families are ``Price``, ``ImpliedVol(Black)``, ``ImpliedVol(Normal)``,
``ParRate``, ``Spread``, and ``Hazard``. When a workflow needs an inverse
transform, failures are reported in calibration provenance instead of being
hidden inside helper logic.

Under the hood, those solve requests now dispatch through a backend registry.
The default backend is still SciPy, but backend capability checks now block
unsupported constraints, derivative hooks, or other solve features unless the
caller explicitly requests a fallback backend. That keeps calibration behavior
auditable instead of silently dropping unsupported solver features.

Equity-vol calibration helpers follow the same audit-first approach. The
supported Dupire local-vol workflow can now return a structured
``LocalVolCalibrationResult`` whose diagnostics and warning list make unstable
surface regions explicit. The legacy ``dupire_local_vol(...)`` helper still
returns a callable for model consumers, but that callable now carries sibling
``calibration_provenance``, ``calibration_diagnostics``, and
``calibration_warnings`` attributes so downstream review tools do not have to
guess whether a local-vol point came from a stable Dupire evaluation or a
fallback to the implied-vol surface.

The supported Heston smile workflow now follows the same pattern.
``calibrate_heston_smile_workflow(...)`` fits one supported strike smile onto a
runtime-ready Heston parameter set and returns a ``HestonSmileCalibrationResult``
with the typed solve request, solver provenance/replay artifacts, fit
diagnostics, and a reusable ``apply_to_market_state(...)`` helper. That means
later simulation or pricing code can consume the calibrated parameters from the
canonical ``model_parameters`` surface instead of rebuilding a route-local
process object.

The same MarketState handoff now exists for the local-vol workflow as well.
``calibrate_local_vol_surface_workflow(...)`` returns the hardened Dupire
result and can project the named local-vol surface back onto
``MarketState.local_vol_surface`` / ``local_vol_surfaces`` for later runtime
consumers.

European vanilla local-vol pricing has a bounded comparison helper as well:

.. code-block:: python

   from trellis.models.local_vol_option import (
       LocalVolVanillaOptionSpec,
       price_local_vol_option_monte_carlo,
       price_local_vol_option_pde,
   )

   spec = LocalVolVanillaOptionSpec(
       spot=100.0,
       strike=100.0,
       maturity_years=1.0,
       discount_rate=0.04,
       local_vol_level=0.20,
       option_type="call",
   )

   pde = price_local_vol_option_pde(market_state, spec)
   mc = price_local_vol_option_monte_carlo(market_state, spec, seed=59)

The helper consumes ``spec.local_vol_surface`` first, then
``MarketState.local_vol_surface`` / ``local_vol_surfaces``, and finally the
flat ``local_vol_level`` fallback.  The PDE side is intentionally limited to
zero dividend yield until the one-factor operator has separate carry and
discount-rate terms.

Those migrated calibration workflows now share one typed runtime binding
surface as well. ``apply_to_market_state(...)`` still keeps the compatibility
fields populated, but the authoritative binding metadata lives under
``MarketState.market_provenance["calibrated_objects"]`` and
``MarketState.market_provenance["selected_calibrated_objects"]``. Use
``MarketState.materialized_calibrated_object(object_kind=...)`` when you need
to inspect which calibrated parameter set or surface is currently selected,
which workflow produced it, and which multi-curve roles were bound at runtime.

Single-name CDS calibration now follows that same pattern. The supported entry
point is ``calibrate_single_name_credit_curve_workflow(...)``, which accepts
tenor quotes in running-spread, standard-coupon-plus-upfront, or hazard form,
records explicit CDS schedule and discount-plus-default potential binding
metadata, reports hazard-governance diagnostics, and materializes the
calibrated ``CreditCurve`` through the shared runtime binding surface. The
single-name slice is intentionally bounded to reduced-form single-name credit;
index credit and hybrid credit calibration remain out of scope.

Basket-credit calibration has a first bounded handoff path on top of that
single-name curve result. Use
``calibrate_homogeneous_basket_tranche_correlation_workflow(...)`` with a
``MarketState`` that already carries the representative calibrated
``CreditCurve``. The workflow fits exact-node tranche-implied correlations for
homogeneous basket fixtures, records quote residual/root/monotonicity/
smoothness diagnostics, and can materialize the fitted
``correlation_surface`` back onto ``MarketState`` for basket-tranche pricing.
It is not a heterogeneous portfolio or production base-correlation bootstrap.

Those supported calibration paths now also have a checked replay/tolerance
pack. In practice that means the workflow-level solver provenance, replay
artifacts, fit-quality tolerances, and cold-versus-warm benchmark baselines are
locked down for the supported Hull-White, SABR, Heston, local-vol, and
single-name credit fixtures. Warm-start baselines remain explicit for the
three workflows that expose warm-seed hooks (Hull-White, SABR, Heston).
Those checked baseline fixtures now come from the same bounded mock-snapshot
contracts the rest of the proving path uses: rates, Heston, and local-vol
canaries read the seeded ``synthetic_generation_contract`` surface, while the
single-name credit canary reads the derived
``model_consistency_contract`` compatibility payload.
If you change solver wiring or runtime consumers, review the calibration
benchmark artifact in ``docs/benchmarks/calibration_workflows.md`` alongside the
workflow tests before treating the change as desk-safe.

Boundary hardening now also includes targeted negative canaries for:

- missing calibration binding (for example no discount curve for credit fit)
- unsupported quote-map families
- invalid calibrated-object materialization kinds
- rates multi-curve binding drift

Unified Lattice Pricing
-----------------------

The checked lattice entry points are now:

- ``trellis.models.trees.build_lattice(...)``
- ``trellis.models.trees.price_on_lattice(...)``

Those surfaces cover one-factor short-rate trees, CRR/Jarrow-Rudd equity
lattices, local-volatility trinomial lattices, and low-dimensional two-factor
product lattices. Legacy helpers such as ``build_rate_lattice(...)`` and
``build_spot_lattice(...)`` still work, but they are compatibility shims and
emit deprecation warnings.

For American or Bermudan vanilla equity pricing, compose an ``equity_tree``
recipe with ``with_control(...)``, compile it, and use the unified builder and
pricing entry point. Map Bermudan dates to explicit lattice steps before
attaching control. Product-level equity-tree helpers remain compatibility and
reference surfaces; new integrations should target ``LatticeRecipe`` rather
than hand-assembling route-local tree logic.

Callable and puttable fixed-income routes follow the same primitive-first
policy. Use ``resolve_short_rate_lattice_inputs(...)`` for market and model
inputs, build the calibrated lattice with ``MODEL_REGISTRY`` and
``build_lattice(...)``, build one embedded fixed-income event timeline, and
compile it with an explicit ``issuer_min`` or ``holder_max`` control assertion
before ``price_on_lattice(...)``. Compare the result with
``present_value_fixed_coupon_bond(...)`` as the callable upper bound or
puttable lower bound. ``price_callable_bond_tree(...)`` is retained for
compatibility, but new generated routes do not use it.

Semantic Request Compilation
----------------------------

When a pricing request goes through the platform compiler, Trellis now tries to
draft a typed semantic contract first and only falls back to older family-local
paths when no checked semantic slice exists or the request is too incomplete.

This means previously helper-backed or exact-bound requests such as vanilla
options, callable bonds, rate-style swaptions, ranked-observation baskets,
single-name CDS, and
nth-to-default basket credit now carry explicit contract, market-binding, and
route-lowering metadata before pricing or code generation starts.

For single-name CDS, the generated construction route is now the
``single_name_default_event_composition`` card rather than a product pricer.
It builds public coupon periods, a bounded default-event grid, survival-ratio
probabilities, and either exact or sampled first-event weights. For a
forward-starting CDS, survival to the first live interval is passed explicitly
so those weights remain unconditional from the valuation date. The event grid
keeps curve settlement time separate from coupon settlement date, so
accrued-on-event premium follows the declared coupon day count across month
ends. Generated code
then assembles ``CouponAccrual`` and ``ProtectionPayment`` values explicitly,
including scheduled premium, accrued-on-event premium, protection, and
discounting. Existing ``price_cds_analytical(...)`` and
``price_cds_monte_carlo(...)`` calls remain useful reference APIs, but new
generated task adapters do not use them.
The bounded typed route currently fixes the weekend calendar, following
business-day adjustment, no-roll schedule, short-last stub, and zero payment
lag; it rejects untyped convention overrides rather than silently changing PV.

For homogeneous-marginal nth-to-default protection, generated construction
starts with ``resolve_credit_basket_inputs(...)``. Ordered ``basket_names`` and
aligned non-negative ``basket_weights`` define the terminal exposure paid when
the requested name rank defaults by maturity. Analytical and ``copula``
comparison targets combine ``nth_to_default_probability(...)`` with
``exchangeable_ranked_event_expected_weight(...)``; because the marginal model
is exchangeable, permuting the weights cannot change that analytical value.
Monte Carlo targets bind an explicit path count and seed, sample one persistent
path-by-name default-time matrix with ``GaussianCopula``, and call
``ranked_event_expected_weight(...)`` so the triggering name keeps its aligned
weight. Both lanes assemble ``TriggerSettlement`` and call
``trigger_settlement_pv(...)`` explicitly.

The optional ``spread`` field is a representative decimal annual single-name
market credit spread (``0.025`` means 250 bp), not a running coupon. Within this
bounded route it maps to a flat-equivalent hazard as
``spread / (1 - recovery)``. ``benchmark_outputs(...)`` returns ``price`` and
``spread_cs01``, where CS01 is the currency PV change for a +1 bp spread bump;
the sampled lane reuses its seed for common-random-number evidence.
``price_nth_to_default_basket(...)`` remains available as compatibility and
independent reference evidence, but it is not generated construction
authority. Heterogeneous name-level credit curves or recoveries, running
premium legs, stochastic rates/recovery, QMC certification, and general
portfolio-loss settlement remain unsupported and must fail closed.

P006 is the strict authored example of this boundary. Its typed extension
contract fixes USD terminal-protection PV, ACT/360, common 40% recovery,
Gaussian scalar equicorrelation of 0.3, deterministic discounting, no premium
leg, and a +1 bp representative-spread bump. The selected ``usd_ig`` curve is
retained as market provenance, but the authored 250 bp spread is the marginal
hazard authority for this task; ``usd_ois`` remains the discount curve. P006 is
constructed directly from those structured fields. Missing terms, non-Gaussian
dependence, correlation matrices, name-level curves or recoveries, and
non-terminal settlement are rejected before pricing rather than inferred from
the prose description or spec defaults. The eventual maturity settlement does
not remove path dependence: the pricer must retain default order and the
triggering name's aligned exposure until settlement.

For ranked-observation baskets, the generated construction surface is the
basket resolver, implied-rate conversion, correlated GBM process, generic
Monte Carlo engine, and ranked-observation state/terminal payoff primitives.
The older product-level basket pricer remains available to existing callers,
but new generated adapters do not use it. This makes the construction visible
to validation and keeps the observation grid, path state, discounting, and
notional responsibilities explicit.

Ordinary European terminal baskets use a separate composition card and payoff
contract. The public entry points are
``resolve_terminal_basket_inputs(...)`` for market coordinates,
``terminal_basket_option_payoff(...)`` for undiscounted terminal payoff
algebra, and method-specific raw kernels for Stulz best/worst-of, Kirk spreads,
Gauss-Hermite reference integration, and Hurd-Zhou two-dimensional Fourier
spreads. Monte Carlo code combines that same payoff with ``CorrelatedGBM`` and
``MonteCarloEngine``. This separation prevents a terminal spread from drifting
onto the ranked-observation route and prevents a shared intrinsic-value
calculation from changing the artifact's engine identity.

The historical ``price_basket_option_analytical(...)``,
``price_basket_option_monte_carlo(...)``, and
``price_basket_option_transform_proxy(...)`` functions remain callable for
compatibility and reference comparison. New generated pricing code does not
use them. Support is bounded to European two-asset lognormal claims; see
``L59`` in ``LIMITATIONS.md`` before assuming broader basket, path-dependent,
or transform coverage.

The legacy T102 proof is now a concrete example of that bounded support. It
declares a one-year European best-of call on SPX and NDX, with its spots,
volatilities, carries, correlation, discounting, payoff terms, and seeded
Monte Carlo controls in the task manifest. Both the Stulz and Monte Carlo
lanes consume the same declared contract, and the task carries its own 2%
comparison tolerance. Trellis does not infer those terms from the task title;
missing, extra, or changed fields are rejected before pricing.

E22 is an authored USD cap-strip example. It fixes the notional, strike,
all quarterly accrual/fixing/payment dates, date conventions, named forecast
and discount curves, Black volatility, sample count and random seed.
Its analytical reference is the discounted Black caplet sum; its Monte
Carlo comparison samples the same lognormal caplet forwards and allows
0.5% relative price error. Both outputs are USD holder present values in
currency amounts, and those output terms are included in the build request.
This is a forward-marginal pricing proof, so it
does not establish short-rate path simulation or general cap-market
calibration support. The manifest fails admission if its required terms
or controls are missing or changed.

For a plain Monte Carlo cap or floor request, supply one ``strike`` and omit
``cap_strike``, ``floor_strike``, ``call_price``, ``call_strike``,
``exercise_dates`` and ``call_dates``. Even null or empty declarations of
those terms block this route before pricing code is generated.
If you include ``cap_floor`` or ``instrument_class`` in the terms, use the
exact product name (``cap`` or ``floor``). You can omit both aliases.

For cap/floor Monte Carlo, ``model_time_day_count="ACT/365"`` asks Trellis
to check the clock it uses for option times. The check leaves dates and rates
unchanged. With time-only curves and an inferred schedule, the accrual
convention must also be ACT/365 to pass. Omit this optional check to retain
the existing inferred schedule behavior.

Generated cap, floor and strip Monte Carlo specs default to 20,000 samples
per caplet and seed 42. You can set ``n_paths`` and ``seed`` explicitly.
Use a positive integer sample count and an integer seed from 0 through
4,294,967,295 inclusive. Boolean and fractional values are rejected.
The E22 proof specifies 100,000 samples per caplet.

They also now carry compiler-emitted lane obligations. In practice that means
the build loop sees the computational lane first (analytical, lattice, Monte
Carlo, PDE, and so on), the timeline and market bindings that lane requires,
and only then any exact checked backend binding that already satisfies those
obligations.

Route matching is also now family-first. When the semantic compiler has
already emitted an explicit ``route_families`` contract, Trellis uses that
family identity ahead of broader engine-family preferences. Generic engine
families still matter for fallback scoring, but they no longer override a more
specific family decision coming from the semantic layer.

When the compiler does find such a checked backend, Trellis now records it as a
route-binding authority packet. That packet is not a second planning language;
it now separates a thin compatibility route alias from the nested backend
binding facts. The outer packet keeps the exact route ID, validation bundle,
and canary ownership; the nested ``backend_binding`` record carries the helper
refs, primitive refs, approved modules, admissibility contract, and stable
binding id that the runtime actually reuses. Build and review prompts consume
that packet only after the lane obligations so route guidance stays a
backend-fit constraint rather than a route-first synthesis plan.

For the migrated FX and quanto lanes, the backend-fit packet now distinguishes
primitive targets from true helper bindings. Quanto prompts and traces expose
the resolver, adjusted-forward support, Black kernels, or generic correlated
simulation components as appropriate for the selected method. Backend
``helper_refs`` remains empty for these lanes. Compatibility wrappers such as
``price_quanto_option_analytical_from_market_state(...)`` remain callable by
existing applications but do not appear as live build authority.

European analytical swaptions follow the same rule. Generated and structural
paths receive ``resolve_swaption_black76_inputs(...)`` as the market-binding
primitive and ``price_swaption_black76_raw(...)`` as the pricing kernel. The
resolver binds the payment schedule, annuity, forward rate, volatility, and
payer/receiver direction; generated code then passes the typed resolved value
to the raw kernel. ``price_swaption_black76(...)`` remains usable as a public
compatibility and reference function, but it is not advertised as construction
authority.

European swaption Monte Carlo targets are primitive-composed as well. Generated
code resolves the European expiry basis, starts separate fixed and floating
payment timelines at the contract's explicit ``swap_start``, measures both on
the same authored model-time clock, binds the Hull-White process, builds the
discounted swap-PV settlement payload and short-rate discount reducer, declares
the expiry events and typed problem, and calls the generic event-aware Monte
Carlo estimator. Both leg conventions, the rate index, path/step/seed controls,
and explicit comparison parameters remain visible in that generated source.
``price_swaption_monte_carlo(...)`` and
``resolve_swaption_monte_carlo_problem(...)`` remain callable compatibility and
reference APIs, but neither is live build authority.

European swaption rate-tree targets use the same primitive-first policy. The
generated route requires ``swap_start == expiry_date``, constructs a
one-exercise tree contract, applies the discount/forecast curve basis, resolves
the Hull-White or BDT inputs, builds the generic calibrated lattice, compiles
the swaption lattice contract, and calls ``price_on_lattice(...)``. Day count,
swap frequency, rate index, payer/receiver direction, explicit comparison
parameters, and tree-step controls remain visible. ``price_swaption_tree(...)``
and ``build_swaption_tree_spec(...)`` remain callable compatibility/reference
APIs, but neither is live build authority.

The checked T73 comparison should be read as one bounded proof, not a promise
of general swaption coverage. It values the positive payer underlying-swap NPV
at exercise, discounted to valuation, with a constant-notional fixed leg,
a simple SOFR-3M floating leg,
flat named curves, and a constant-parameter one-factor Hull-White model. Its
Black76 result is normalized from the Hull-White tree price, and its seeded
Monte Carlo result has a looser, separately authored tolerance. Do not infer
support for stochastic basis, convexity-adjusted or compounded floating
coupons, irregular calendars/stubs, contractual cash/physical settlement
(including par-yield cash annuity), delivery lifecycle, Bermudan
exercise, term-structured parameters, multi-factor rates, or independent
external parity from this proof.

Physical Bermudan swaptions use a separate strict route rather than extending
the European or legacy Bermudan surface by assumption.  A request is
constructable only when it supplies ordered exercise dates, one swap-start date
for each exercise, a common co-terminal maturity, complete fixed- and
floating-leg conventions and business-day lags, separate named discount and
forecast curves, an exact named provenance-complete Hull-White parameter set,
ACT/365F model time with an exact shipped calendar, an explicit lattice step
count, and a lattice date tolerance. Settlement must be physical and floating
coupons are currently limited to simple compounding under a static additive
forward-basis policy. ACT/ACT ICMA coupon accrual, parameterized day-of-month
rolls, unimplemented calendar aliases, and seasoned or pre-started fixed tails
fail closed rather than being approximated. In particular, each
business-day-adjusted first fixed accrual start must be on or after its exercise
date; the route does not infer accrued-settlement treatment for a fixed coupon
that has already started.

The generated adapter uses
``compile_physical_bermudan_swap_tail_spec(...)`` to fail closed on unsupported
calendar, day-count, frequency, stub, or roll tokens.  It then binds only the
named curves and model-parameter set, builds a calibrated generic Hull-White
lattice, and calls ``price_physical_bermudan_swaption_lattice(...)``.  Distinct
adjusted dates cannot alias the same lattice step and every mapped date must
fit the authored tolerance.  The route never converts a Black quote into
Hull-White volatility and never substitutes the legacy Bermudan helper or a
European Black lower bound.

The extension task ``P005`` demonstrates the user-visible partial-result
contract.  Its isolated ``usd_rates_smile_physical_bermudan`` scenario keeps
the mock calibrated-source Hull-White fixture from changing unrelated users of
the shared rates scenario.  For its exact authored scenario and conventions,
the lattice lane returns approximately ``58,469.1044``.  The requested Monte Carlo
comparison is currently unsupported and is rejected before any generation
attempt with
``missing_composition_surface:physical_bermudan_swaption:monte_carlo``.  The
task therefore reports an expected honest block and insufficient comparison
results while still returning the successful lattice price.  A caller may use
that price only as the result of the supported lattice lane; it must not call
the task cross-validated or infer that a Monte Carlo implementation exists.

European zero-coupon-bond options follow the same policy. The analytical lane
resolves the shared discount-bond claim, constructs the raw Jamshidian input,
and applies option direction and notional outside
``zcb_option_hw_raw(...)``. The Ho-Lee and Hull-White tree lanes build the
generic calibrated lattice, observe unit-bond values at option expiry using a
partial-horizon rollback from bond maturity, and then roll the option payoff
from expiry. ``price_zcb_option_jamshidian(...)`` and
``price_zcb_option_tree(...)`` remain convenient public references, but they
are not live build authority.

The Bermudan ``black76_european_lower_bound`` comparison reuses those same
surfaces without pretending Black76 is a Bermudan solver. Generated code
normalizes the exercise schedule, keeps dates strictly after settlement and
before swap end, returns zero if none remain, and resolves only the final valid
date before calling ``price_swaption_black76_raw(...)``. It must not sum or
maximize European values across the schedule. The retained product-level
lower-bound wrapper is comparison/reference evidence rather than construction
authority.

What the zero helper-authority gate means
-----------------------------------------

Trellis now keeps the completed checked-adapter migration cohort at zero calls
to symbols that promoted routes or exact backend bindings mark as required
helper authority. This is a compatibility-preserving change: public pricing
wrappers remain callable by existing application code, while generated task
artifacts use public resolvers, numerical primitives, raw kernels, and generic
estimators so their product and method choices stay inspectable.

The same rule applies when a helper is assigned to another name or passed as a
callback, including when its imported module is first hidden behind another
name or dynamic lookup. Such indirect references still count as helper
authority, including a chained call such as ``helper.__call__()``; renaming a
function does not turn delegation into generated composition. Relative imports
are normalized before matching, and nested imports do not rewrite outer
bindings. Same-scope imports, assignments, and definitions follow source order,
so a later ordinary local replacement is no longer attributed to an earlier
import. Wildcard imports from an authority namespace fail closed because their
names cannot be matched safely, and unresolved dynamic access such as
``helpers.__dict__[name]`` or ``helpers.__getattribute__(name)`` retains the
authority-module reference. A direct, aliased, or chained zero-argument
``globals()`` call in an adapter module with active required authority also
fails closed because the returned mapping can hide the selected helper behind
a string key, including when its callable alias is supplied by aligned
tuple/list unpacking or a parameter default. ``locals()`` and ``vars()``
follow the same rule for active
authority imports in their current scope. An import replaced before the
namespace call is no longer classified as exposed authority.
Short-circuited or branch-local named expressions remain conditional rather
than guaranteed replacements, and namespace-callable aliases returned by
conditional or Boolean expressions retain every possible namespace result.
Assignment expressions inside comprehensions bind in the containing scope, and
generator-expression filters and results remain possible after a later
enclosing-scope rebinding because they execute lazily. Always-evaluated
control-flow headers are processed before conditional branches. Starred
namespace-call expansions are treated as potentially empty, so they cannot
bypass the authority check. Fixed prefix and suffix values in starred tuple/list
assignment remain associated with their namespace aliases.
Imports redirected through ``global`` or ``nonlocal`` remain visible to the
check in their owning scope across later rebindings. Rebindings in defaults,
decorators, bases, annotations, and lambda defaults are applied when their
definition executes. Dynamic ``eval`` or ``exec`` calls always fail closed,
even when the builtin is reached through an alias, because either their scope
or the dynamic source itself can expose authority. Selecting a namespace,
dynamic-code, or import builtin from a statically resolvable tuple/list/dict
container does not remove that provenance. Literal or unresolved
``getattr(module, name)`` attribute selection, ``module.__dict__[name]``, or
``vars(module)[name]`` selection from supported
builtin-bearing modules likewise retains it. The implicit
``__builtins__[name]`` mapping and its source-ordered aliases also retain
provenance unless a local replacement shadows ``__builtins__``; an unresolved
mapping key conservatively retains every supported dangerous builtin that the
module can expose. Literal modules recovered through ``sys.modules[module]`` or
``sys.modules.get(module)`` retain their imported pricing authority. Bindings
inside ``assert`` remain conditional because optimized Python can remove the
assertion, while ``finally`` bindings are treated as guaranteed before code
after the try statement. The first context-manager target is likewise treated
as guaranteed on fall-through, while later manager targets stay conservative.
A dangerous builtin returned by a statically visible lambda, function, async
function, or class method remains classified when the returned value is called
later, including across ``await``. The classification also follows plain
``yield`` values and statically visible ``yield from`` containers consumed
through ``next`` or ``anext``, plus dangerous members of named literal
containers passed to another callable. The implicit builtins mapping cannot be
hidden behind ``globals()["__builtins__"]``. Dangerous members selected from
``vars(module)`` or ``module.__dict__`` remain classified through a subscript
or keyed value-returning methods such as ``get``, ``pop``, ``setdefault``, and
``__getitem__``. Both
``object.__getattribute__`` and ``__getattribute__`` bound to a supported
imported module are checked like builtin ``getattr``.
Dynamic ``__import__`` or ``importlib.import_module`` calls cannot load an
authority namespace through a literal or unresolved module name. Passing
``globals``, ``locals``, or ``vars`` as a first-class argument fails closed even
when the caller has no visible authority import, because the callee can apply
the accessor to its own authority-bearing scope. Dynamic import loaders,
dynamic-code builtins, and reflection accessors passed
first-class fail closed for the same reason. Calling ``vars()`` on the
current adapter module exposes the same authority as ``globals()``.
An early class-body reference likewise continues to use an enclosing import
until a later class-local replacement is active,
and resumes that lookup if the class-local name is deleted. An annotation
without a value does not replace the active imported runtime binding.
Nested functions also retain enclosing imports that could be active when they
are called, including an earlier binding before a later rebind. Matching uses
both module and function name, so an unrelated function with the same basename
remains distinct.

The gate is intentionally narrower than a ban on every function beginning
with ``price_``. Calls such as ``price_on_lattice(...)`` or
``price_single_state_terminal_claim_monte_carlo_result(...)`` are reusable
numerical runtimes; the adapter still supplies the contract-specific market,
payoff, event, control, and settlement composition. The P001 Bermudan rainbow
file is an explicit compatibility shell over route-free execution IR rather
than fresh generated construction authority.

Conversely, a pricing call is not valid merely because the static audit does
not classify it as authority. The held legacy E23 local-vol artifact still
delegates to a vanilla PDE function and cannot count as local-vol Monte Carlo
evidence. E23 remains ``proof_only_hold``; a future reactivation must generate
method-true local-vol composition or return an honest semantic capability
block.

When reviewing a task result, use the comparison-target contract, backend
binding identity, ``primitive_refs`` / ``helper_refs``, artifact origin, source
digest, and method-specific validation bundle together. A zero helper count
does not allow a PDE result to satisfy a Monte Carlo target, a reference wrapper
to masquerade as fresh synthesis, or a bounded proof to become a claim of
general product support.

The trace boundary also exposes a family-first ``construction_identity``
summary. For operators, that is now the primary readout:

- native checked fits surface the stable backend binding id
- otherwise Trellis surfaces the lowered family IR type or lane family
- the route alias is still present, but only as secondary provenance

For fully migrated exact-helper families, Trellis can now mark that alias as
internal-only. In that case, prompts and trace summaries omit the alias
entirely and rely on the backend binding id instead, while raw validation and
replay metadata still retain the route id for compatibility.

That family-first rule now also applies inside transform pricing. The thin
vanilla transform helper is only selected for ``equity_diffusion`` claims. If
the same European payoff is being priced under a different model family, such
as Heston stochastic volatility, Trellis keeps the request on a Heston
transform helper that resolves underlier spot plus explicit model parameters
into the FFT/COS kernels instead of pretending the vanilla Black-vol helper is
a universal transform authority.

Under the hood, that route family now lowers onto a native
``TransformPricingIR`` contract before admissibility. Operators will therefore
see transform-specific facts in the trace summary, such as:

- the characteristic-function family
- the transform backend capability
- the terminal payoff kind
- quote and strike semantics

rather than a fallback view of the broader upstream option family.

For the migrated PDE routes, the same trace boundary now also exposes a compact
`family_ir_summary` alongside the raw lowering metadata. That summary is the
operator-facing view of the PDE contract: state variable, operator family,
control style, event transforms, event dates, and whether the route is still
passing through the transitional `VanillaEquityPDEIR` wrapper.

For simple-derivative proving and regression, Trellis also supports a
knowledge-light build profile through
``scripts/run_knowledge_light_proving.py``. That mode intentionally minimizes
route-local cookbook help so the generated adapter has to lean on the semantic
contract, lane obligations, validation contract, and any exact backend helper
signature surfaced by the compiler.

For schedule-bearing requests, the practical boundary is now an explicit
timeline shape: ``ContractTimeline`` internally and ``tuple[date, ...]`` at the
agent-facing spec layer. Comma-separated date strings are no longer the
supported way to express call, put, exercise, or observation schedules.

Calibration Provenance
----------------------

Rates volatility calibration and SABR smile fitting now expose governed solver
artifacts alongside the calibrated result. The raw typed ``solve_request`` and
``solve_result`` are still present, but callers should treat
``solver_provenance`` and ``solver_replay_artifact`` as the stable review
surface.

In practice that means downstream tools can inspect:

- which solve backend ran
- which derivative method the solve actually used
- which explicit solver options were requested
- whether the solve succeeded and why it terminated
- the residual diagnostics associated with the solved point

without knowing whether the underlying calibration came from a scalar rates
root solve, a vector bootstrap/Heston least-squares fit, or a scalar SABR
least-squares fit.

The supported Hull-White workflow uses that same governed surface, but its
output is reusable by later tree helpers as well as inspectable by review
tools. ``calibrate_hull_white(...)`` returns the solver artifacts, the repriced
strip residuals, and a stable ``model_parameters`` payload with explicit
calibration provenance. Calling ``result.apply_to_market_state(...)`` makes
those calibrated parameters available to callable-bond, legacy
Bermudan-swaption, and ZCB-option helpers.  The strict physical Bermudan route
does not consume that permissive default: its contract must name the exact
``model_parameter_sets`` entry.

SABR smile fitting now exposes an analogous review surface. Callers that need a
reusable calibration artifact can build a ``SABRSmileSurface`` first and then
run ``fit_sabr_smile_surface(...)`` to inspect:

- the normalized smile-grid input with stable labels and optional weights
- explicit warnings when the input smile does not bracket the forward or lacks
  an exact ATM point
- per-strike fit residuals plus RMS / weighted RMS diagnostics

The older ``calibrate_sabr(...)`` helper remains available as a compatibility
wrapper, but it now routes through that same smile-surface assembly and
diagnostic layer.

The supported Heston smile workflow exposes the same derivative provenance.
Because the FFT plus implied-vol inversion stack is not autograd-safe end to
end, the checked workflow records
``solver_provenance.backend["derivative_method"] == "finite_difference_vector_jacobian"``
when it supplies the explicit residual Jacobian used by the ``trf`` solve.

For new code, the supported entry point is
``calibrate_sabr_smile_workflow(...)``. It accepts the raw smile inputs and
returns the full ``SABRSmileCalibrationResult`` directly, so callers do not
need to assemble the smile surface and fit stages by hand unless they
explicitly want that intermediate reusable artifact.

Typed Governed Parse And Match
------------------------------

The governed MCP/runtime path now treats the semantic-contract stack as the
canonical trade-identity boundary.

That means:

- ``trellis.platform.services.TradeService`` normalizes natural-language or
  structured requests into a typed semantic contract plus ``ProductIR``
- schedule-bearing structured requests can use the same alias family the
  semantic contract layer already recognizes, including
  ``observation_schedule`` / ``observation_dates``,
  ``fixing_schedule`` / ``fixing_dates``, ``exercise_schedule`` /
  ``exercise_date``, ``call_schedule`` / ``call_dates``, and
  ``expiry_date`` / ``expiry``; the governed parser normalizes those onto one
  canonical schedule surface before model match
- the first desk-oriented structured-rates trade-entry slice now includes
  ``range_accrual`` requests with explicit ``reference_index``,
  ``coupon_definition``, ``range_condition``, and ``observation_schedule``
  fields; the canonical settlement profile is filled in automatically and
  optional callability hooks are preserved as trade-entry metadata
- that same governed structured surface now also accepts ``callable_bond`` and
  ``bermudan_swaption`` requests with typed schedule-bearing term fields such
  as notional, coupon or strike, start/end or swap-end dates, and explicit
  exercise schedules; route defaults such as par call price, coupon frequency,
  and day-count basis are surfaced later as reviewable assumptions instead of
  being silently hidden
- incomplete requests surface explicit ``missing_fields`` and ``warnings``
  instead of silently dropping back into an opaque parse step
- the same contract family now has a generic imported-position wrapper:
  ``TradeService.parse_position(...)`` normalizes one flat or nested book row
  onto ``PositionImportContract`` with stable ``position_id``,
  ``instrument_type``, ``quantity``, ``structured_trade``, and ``field_map``
  fields before delegating to the same structured trade parser
- that same ingestion boundary now accepts mixed supported desk books from
  flat files: ``TradeService.load_positions(...)`` loads normalized row lists,
  while ``TradeService.load_positions_csv(...)`` and
  ``TradeService.load_positions_json(...)`` accept CSV and JSON inputs and
  return ``ImportedBookLoadResult`` with a stable parsed-position book,
  per-row ``row_results``, and deterministic ``parsed`` / ``partial`` /
  ``incomplete`` / ``invalid`` load status for desk review
- ``TermSheet`` parsing remains available for older ask-style compatibility, but
  it is not the canonical governed contract boundary
- ``trellis.platform.services.ModelService`` performs deterministic model
  matching from typed registry criteria such as semantic id, exercise style,
  currencies, method family, and required market data
- lifecycle execution eligibility is still enforced later by the model
  execution gate; the match surface explains structural fit, it does not
  silently approve execution on its own

Governed MCP Price Trade MVP
----------------------------

The first MCP pricing surface is now ``trellis.price.trade``.

This MVP is intentionally narrow:

- it executes approved models only
- it requires explicit governed session/provider state
- it can reuse an activated imported market snapshot from
  ``trellis.snapshot.import_files`` when the desk is working from explicit
  local market-data files
- it persists a canonical run record and canonical audit bundle for every
  successful or blocked call
- it does not silently fall back to candidate generation when no approved model
  is execution-eligible

The response can be projected in three modes:

- ``concise`` returns status, result summary, warnings, and a minimal audit
  pointer
- ``structured`` returns run id, structured result payload, warnings,
  provenance, audit URI, and a trader-facing ``desk_review`` bundle
- ``audit`` returns the structured payload plus the canonical audit bundle

The ``desk_review`` bundle is the desk-readable projection layered on top of
the canonical run record. It summarizes:

- trade and route identity (semantic id, model, method, adapter, engine)
- assumption categories for explicit, defaulted, synthetic/proxy, and missing
  inputs
- trader-facing warning items with stable categories
- deterministic ``driver_narrative`` text linked back to the selected route,
  assumptions, and warnings
- deterministic ``scenario_commentary`` text linked back to the returned
  scenario ladder, assumptions, and warnings
- schedule/event highlights such as observation and call dates
- the scenario ladder returned by the checked pricing route
- stable run, audit, and market-snapshot references

Blocked responses are part of the contract. Missing provider bindings,
non-approved model matches, policy denial, and unsupported MVP execution
adapters return persisted blocked runs rather than opaque transport errors.
When that happens, ``desk_review`` is still returned, but its
``driver_narrative`` is blocker-specific and explicitly says the run stopped
before route selection or pricing execution rather than implying that an
approved pricing path succeeded.

The first desk-oriented checked structures on this surface are now:

- ``range_accrual_discounted`` for the first single-index range-accrual note slice
- ``callable_range_accrual_deterministic`` for the bounded issuer-callable
  single-index range-accrual proof slice
- ``callable_bond_tree`` for issuer-call fixed-income structures
- ``bermudan_swaption_tree`` for the first supported Bermudan rates option slice

When the approved model match selects the range-accrual adapter,
``trellis.price.trade`` expects explicit ``notional`` plus the normalized
range-accrual contract terms, resolves the discount curve, forecast-curve
proxy, and optional fixing history from the active market snapshot, and
returns:

- total PV plus separate coupon-leg and principal-leg PV
- a first parallel-shift risk measure as ``risk.parallel_curve_pv01``
- a small trader-style scenario ladder for parallel curve moves
- a deterministic validation bundle with fixing-coverage, reference-bound, and
  PV-reconciliation checks

If the active snapshot does not contain a dedicated forecast curve for the
reference index, the route falls back to the selected discount curve as the
projection proxy and surfaces that assumption in the response warnings and
validation bundle. The same note is also grouped into
``desk_review.assumptions.synthetic_inputs`` so the trader-facing output makes
the proxy explicit without forcing the user to inspect the raw validation
payload first.

The supported range-accrual slice is intentionally narrow. It is a conditional
coupon structure, not an option product. The checked route currently admits a
single reference rate index, a fixed coupon paid only when the fixing is within
the stated range, and optional principal redemption at maturity.

Issuer-callable single-index range accruals now have a bounded deterministic
dynamic proof path. The callable wrapper projects the checked range-accrual
cashflows, compares no-call value with issuer call-date termination paths, and
returns the issuer-minimized holder PV. This is not stochastic callable
range-accrual valuation.

Interrupted accruals, barrier-style accrual state, CMS-spread observables, and
multi-index range predicates are represented as unsupported variants and fail
closed with structured blockers. A blocked result for one of those variants is
expected behavior; it means Trellis preserved the contract evidence but did not
pretend that the single-index checked adapter can price the unsupported dynamic
or composite shape.

For callable bonds and Bermudan swaptions, the governed surface now packages
the checked lattice helpers into the same run/audit contract. Callable bonds
also have a bounded Hull-White PDE proof route on the event-aware rollback
lane, so the compiler can now cross-check issuer-callable fixed-income requests
through either the tree or PDE path when the market bindings and model family
fit that slice. These routes surface typed exercise schedules in
``desk_review.schedule_summary``, project reviewable event rows for exercise or
maturity boundaries, and group defaulted route assumptions such as par call
price, schedule frequency, or day-count basis into
``desk_review.assumptions.defaulted_inputs``.

Under those public wrappers, the reusable short-rate fixed-income helper layer
now owns coupon schedule compilation, embedded exercise/control semantics,
straight-bond reference PV, and generic lattice/PDE event assembly. That keeps
the callable-bond user surface stable while letting later short-rate claim
families reuse the same helper substrate instead of copying callable-bond-local
glue code.

Plain Vasicek/CIR zero-coupon bond proof tasks use
``trellis.models.short_rate_bond`` instead of callable-bond or ZCB-option
helpers. The analytical and tree wrappers share the same short-rate
``model_parameters`` contract, and the task exact-binding path can provide
bounded benchmark defaults only for sparse legacy proof manifests. User code
should provide explicit Vasicek/CIR parameters or a short-rate comparison
regime rather than relying on those internal defaults.

Repository task runs now validate their structural manifest envelopes before
constructing even the default mock market. Modern benchmark, extension, FpML,
and negative rows fail immediately when required contract mappings,
references, or acceptance envelopes are absent. Product-specific semantic
validators still define whether the fields inside those mappings are
sufficient. The retained legacy proof inventory is governed by a checked debt
baseline that covers both exact issue identities and normalized task content
while it is migrated; passing that baseline only means the reviewed inventory
did not change. The ordinary task runner rejects an incomplete selected legacy
row before constructing its default market. A baseline match does not make
title-only proof rows suitable as pricing requests, and callers should not
treat their internal benchmark defaults as general product behavior.

A resolved library limitation does not make an old title-only task priceable.
For example, Trellis now has trinomial lattices, interpolation-aware key-rate
duration mechanics, and a bond YTM solver, but legacy T03, T83, and T85 still
lack the authored experiment or bond contracts needed for reproducible
results. They are declared as research, proof, and rewrite holds with explicit
``missing_inputs`` and are rejected before default market construction or
pricing. To reactivate one, author those inputs and an acceptance contract in
a reviewed pricing or proof manifest; do not rely on the title to supply them.

Two retained fixed-coupon callable-bond proofs are now self-contained. ``T02``
compares an authored BDT tree with a Hull-White tree reference, and ``T17``
compares an event-aware Hull-White theta PDE with the same Hull-White tree
reference. Both use the named 100 USD face, 5% semi-annual 2025--2035 bond,
its three dated issuer calls, a flat 5% market dated 2025-01-15, explicit model
parameters and grids, and output/tolerance units. Changing a task title cannot
change those economics. These rows demonstrate the bounded fixed-coupon
issuer-call route; they do not imply support for step-up/floating coupons,
arbitrary callable products, PSOR, or an independent external BDT benchmark.

``T89`` reuses this bond and dated market for a narrower analytics proof:
constant-zero-OAS effective duration versus parallel-curve-bump duration on the
same Hull-White payoff, using symmetric 25 bp shocks. Duration is required in
years and compared within ``0.000001%`` of the reference duration; holder PV
remains a separate USD output. Equal prices cannot substitute for a missing or
failed duration. This is an internal consistency check, not independent
validation, market-price OAS calibration, or a callable Vega claim.

The duration results remain usable as floats. Inspect their ``metadata``
for the measure name, units, status, actual bump and anchor price. T89
requires this evidence from each measure, even when the numbers agree.
For a custom T89 price evaluator, return a finite positive price with
``metadata`` containing ``status="passed"``, ``valuation_measure="holder_present_value"``,
``output_currency="USD"`` and both ``unit`` and ``output_unit`` set to
``"currency_amount"``. An untagged custom price fails before duration is computed.

Some retained rows are intentionally executable only as certified honest
blocks. For example, T09 asks for a step-up callable bond without supplying the
dated coupon schedule, while the checked callable-bond routes currently accept
one scalar fixed coupon. A T09 replay returns a structured
``variable_coupon_schedule`` blocker with no price and zero build attempts; it
does not turn the request into a flat 5% callable bond. Variable-coupon
callable-bond pricing remains unsupported until both the schedule and the
reusable cashflow primitive are available.

The execution layer now also exposes that callable structure directly for the
bounded proving slice. ``trellis.execution.compile_dynamic_execution_ir(...)``
can lower an admitted callable-bond ``DynamicContractIR`` into a route-free
execution artifact, and
``trellis.execution.runtime.price_dynamic_execution_ir(...)`` can then execute
that artifact on the checked lattice or PDE callable-bond helpers. The same
execution seam also admits the deterministic issuer-callable single-index
range-accrual proof cohort over a conditional-accrual static base. This is
still intentionally narrow: it proves callable fixed coupon bonds and one
deterministic callable range-accrual slice, not generic dynamic-wrapper
execution across all dynamic families.

Callable-bond trade runs now also expose ``result.oas_duration`` plus
``result.callable_scenario_explain``. The scenario explain payload is the
callable-specific desk review surface: it shows how the callable price, the
straight-bond reference price, and the embedded call option value move under a
standard parallel rate ladder.

The derived ``desk_review.driver_narrative`` and
``desk_review.scenario_commentary`` fields are intentionally not free-form LLM
output. They are deterministic text summaries built from the same stored route
result, assumption buckets, warning pack, and scenario ladder that power the
rest of the desk-review bundle, so the narrative surface stays traceable to the
underlying evidence.

Testing The Local MCP Server
----------------------------

If you want to exercise the governed MCP surface from a host client instead of
calling Trellis directly in Python, the repo now ships a local streamable HTTP
wrapper.

Install the optional MCP dependency first:

.. code-block:: bash

   pip install -e ".[mcp]"

Start the local Trellis MCP server from the repo root:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/serve_trellis_mcp.py \
     --host 127.0.0.1 \
     --port 8000

That standard launch preserves the governed defaults. On a fresh local state
root, that means:

- new sessions start in ``research`` mode
- mock market data stays disabled by default
- ``trellis.price.trade`` still requires an approved governed model match

That is the right behavior for normal governed testing, but it is not the best
first-run experience if you only want to prove that prompt-to-output host
plumbing works.

For localhost prompt-flow demos, start the server in explicit demo mode:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/serve_trellis_mcp.py \
     --host 127.0.0.1 \
     --port 8000 \
     --demo \
     --demo-session-id demo

Demo mode is intentionally opt-in and local-only. It seeds:

- a ``demo`` session in ``sandbox`` mode
- explicit ``market_data.mock`` binding for that session
- mock-data allowance enabled for the session policy context
- a minimal approved built-in vanilla-option model so ``trellis.price.trade``
  can complete the standard AAPL European-option smoke flow

Use demo mode when you want to verify that Codex or Claude Code can drive the
MCP tool surface end to end. Do not treat demo mode as production governance or
market-quality validation.

The default MCP endpoint is:

.. code-block:: text

   http://127.0.0.1:8000/mcp

You can then attach a local MCP host to that URL.

For Codex:

.. code-block:: bash

   codex mcp add trellis --url http://127.0.0.1:8000/mcp

For Claude Code:

.. code-block:: bash

   claude mcp add --transport http trellis http://127.0.0.1:8000/mcp

After the host is connected, test the surface with the governed MCP tools
rather than ad hoc Python calls.

If you started with ``--demo``, a practical first pass is:

1. call ``trellis.session.get_context`` for session id ``demo`` and confirm
   that the run mode is ``sandbox`` and ``market_data.mock`` is bound
2. call ``trellis.trade.parse`` or ``trellis.model.match`` for
   ``European call on AAPL with strike 120 expiring 2026-12-31``
3. call ``trellis.price.trade`` with session id ``demo``
4. inspect the returned ``run_id`` plus
   ``trellis://runs/{run_id}`` and ``trellis://runs/{run_id}/audit``

If you started without ``--demo``, the practical first pass is:

1. call ``trellis.session.get_context`` for a fresh session id
2. call ``trellis.providers.list`` and ``trellis.providers.configure`` to bind
   market data explicitly
3. call ``trellis.trade.parse`` or ``trellis.model.match`` for a simple
   vanilla trade
4. call ``trellis.price.trade`` and inspect the returned ``run_id`` plus the
   corresponding ``trellis://runs/{run_id}`` and ``trellis://runs/{run_id}/audit``
   resources

This local host flow is intentionally thin:

- it uses the same tool, resource, and prompt contracts as the in-process
  Trellis MCP shell
- it is designed for localhost testing in Codex and Claude Code
- demo mode is a local prompt-flow convenience, not a replacement for the
  standard governed path
- public exposure, auth, and ChatGPT-facing remote deployment are separate
  follow-on concerns

First Exotic Desk Workflow
--------------------------

The first packaged explicit-input exotic workflow is the imported-snapshot desk
path for ``range_accrual``, ``callable_bond``, and ``bermudan_swaption``.

In-process Python or notebook example:

.. code-block:: python

   from trellis.mcp.server import bootstrap_mcp_server

   server = bootstrap_mcp_server(state_root="tmp/mcp_state")

   imported = server.call_tool(
       "trellis.snapshot.import_files",
       {
           "session_id": "desk_demo",
           "manifest_path": "/abs/path/range_accrual_snapshot.yaml",
           "activate_session": True,
           "reference_date": "2026-04-04",
       },
   )
   response = server.call_tool(
       "trellis.price.trade",
       {
           "session_id": "desk_demo",
           "structured_trade": {
               "instrument_type": "range_accrual",
               "reference_index": "SOFR",
               "coupon_rate": 0.0525,
               "lower_bound": 0.015,
               "upper_bound": 0.0325,
               "observation_schedule": (
                   "2026-01-15",
                   "2026-04-15",
                   "2026-07-15",
                   "2026-10-15",
               ),
               "notional": 1_000_000.0,
               "payout_currency": "USD",
               "reporting_currency": "USD",
               "preferred_method": "analytical",
           },
           "output_mode": "audit",
           "valuation_date": "2026-04-04",
       },
   )

   response["result"]["price"]
   response["desk_review"]["assumptions"]
   response["desk_review"]["scenario_summary"]
   response["desk_review"]["audit_refs"]["snapshot_uri"]

For MCP hosts, use the guided prompt ``exotic_desk_one_trade`` with the target
session id. That prompt walks the host through:

1. importing the explicit market snapshot
2. parsing and matching one supported desk trade
3. calling ``trellis.price.trade`` with ``output_mode="audit"``
4. reading ``desk_review`` first, then the persisted run/audit resources

The same prompt is exposed over the local streamable HTTP transport after the
host is attached to ``http://127.0.0.1:8000/mcp``. The goal is to keep the
workflow identical across in-process Python, MCP, and local HTTP hosts: import
the snapshot, price the supported trade, then review ``desk_review`` plus the
canonical run/audit resources instead of reconstructing workflow state by hand.

Governed Candidate Lifecycle
----------------------------

The governed MCP surface now also exposes an explicit candidate-model lifecycle
instead of treating research generation as an implicit production path.

The current lifecycle tools are:

- ``trellis.model.generate_candidate`` to persist a draft model version plus
  canonical contract, methodology, lineage, validation-plan, and optional code
  artifacts
- ``trellis.model.validate`` to run deterministic manifest-level validation and
  persist a governed validation report tied to one exact model version
- ``trellis.model.promote`` to apply explicit ``validated``, ``approved``, or
  ``deprecated`` lifecycle transitions after review

Important constraints:

- draft generation does not make a model execution-eligible
- deterministic validation does not auto-approve a model
- approval requires an eligible agent-cycle report in the promotion metadata,
  so production eligibility depends on both deterministic validation and the
  quant/critic/arbiter/model-validator cycle outcome
- production pricing still requires an explicitly approved model version
- institutional production valuation can opt into
  ``policy_bundle.production.institutional`` to require approval id/status,
  approver, model-review id, market snapshot id, run artifact id, and audit
  bundle id before execution
- deprecation removes execution eligibility without deleting the stored
  contract, code, validation, or lineage artifacts

Approved model runs expose an ``agent_cycle`` review block inside
``desk_review`` when approval-cycle evidence is available. Task-result payloads
and benchmark scorecards expose the same stable surface. Treat it as
governance evidence for the recorded quant/critic/arbiter/model-validator
cycle, not as an external model-approval certificate, regulatory sign-off, xVA
coverage claim, FpML coverage claim, or guarantee beyond the recorded
validation scope. The institutional production policy is the same kind of
internal execution control: it proves that configured approval and artifact
fields were present for the run, not that an external authority approved the
model or valuation.

Governed Model Store And Replay Bundles
---------------------------------------

The same governed registry now exposes a first-pass versioned model-store
surface:

- ``trellis.model.persist`` writes a new governed version with explicit lineage
  instead of mutating the previous one in place
- ``trellis.model.versions.list`` returns the stored version history for one
  governed model id
- ``trellis.model.diff`` compares two governed versions across contract, code,
  methodology, validation, and lineage metadata
- ``trellis.snapshot.persist_run`` turns a persisted governed run into a
  reproducibility bundle snapshot that can be referenced later by run id,
  including a concrete governed market-snapshot contract that can be
  rehydrated for replay or review

The matching read surface is resource-based rather than write-tool based. The
main URIs are:

- ``trellis://models/{model_id}`` and version-sidecar URIs for contract, code,
  and validation reports
- ``trellis://runs/{run_id}``, ``.../audit``, ``.../inputs``, and ``.../outputs``
  for governed run inspection
- ``trellis://market-snapshots/{snapshot_id}`` for persisted market snapshots,
  including imported snapshots and reproducibility bundles with their embedded
  governed market data

Versioning constraints matter here:

- every governed model version needs its own validation result before it can be
  promoted
- every approved version needs its own cycle-governance evidence; a clean cycle
  from a parent or previous implementation is not reused automatically
- promotion uses the latest validation for that exact version, not any
  historical pass from an earlier validation run or parent version
- metadata-only revisions still keep a version-specific code resource so later
  audit or regulatory review can inspect the implementation tied to the version
  being discussed
  and reproducibility bundles

Return Types
~~~~~~~~~~~~

``evaluate()`` returns the present-value scalar for the payoff.

- In ordinary pricing calls this is usually a Python ``float``.
- In smooth autodiff-compatible workflows it may be a traced scalar from the
  differentiable backend.

Legacy ``Cashflows`` and ``PresentValue`` wrappers still exist for backward
compatibility, but new payoff implementations should return the scalar PV
directly and leave any ``float(...)`` coercion to explicit reporting or solver
boundaries.

Greeks
------

Greeks are computed via automatic differentiation (autograd):

.. code-block:: python

   result = s.price(bond, greeks="all")
   print(result.greeks["dv01"])
   print(result.greeks["duration"])
   print(result.greeks["convexity"])
   print(result.greeks["key_rate_durations"])

   # Selective:
   result = s.price(bond, greeks=["dv01", "duration"])
   # or skip Greeks entirely:
   result = s.price(bond, greeks=None)

The same rule now applies to pipelines:

- ``compute(["price"])`` keeps pricing-only results with empty Greeks
- ``compute(["price", "dv01"])`` requests explicit risk outputs
- omitting ``compute(...)`` still defaults to the full pricing Greek set

``Pipeline.run()`` now returns a dict-like ``ScenarioResultCube`` rather than a
plain ``dict``. Existing code can still index it by scenario name, but the cube
also preserves ``scenario_specs`` plus per-scenario provenance and exposes
aggregation helpers for later desk-review workflows. Pipeline execution now
flows through a reusable compiled compute plan as well, so callers can inspect
``Pipeline.compile_compute_plan().to_dict()`` before running or recover the
serialized plan later from ``cube.compute_plan``. Named saved scenario
templates can be loaded from ``market_snapshot.metadata["scenario_templates"]``
by using ``{"scenario_template": "template_name"}`` inside ``scenarios(...)``,
and the executed cube can be projected into a stable pod-review payload with
``cube.to_batch_output()``. The same cube now also exposes
``cube.pnl_attribution()`` for scenario-by-scenario top-contributor ranking:

.. code-block:: python

   cube = (
       Pipeline()
       .instruments(book)
       .market_data(curve=curve)
       .scenarios(
           [
               {"name": "base", "shift_bps": 0},
               {"name": "up100", "shift_bps": 100},
           ]
       )
       .run()
   )

   cube["up100"].total_mv
   cube.scenario_specs["up100"]
   cube.compute_plan["scenario_count"]
   cube.book_ladder("total_mv").metadata["deltas"]["up100"]
   cube.position_ladder("mv")["10Y"]["up100"]
   cube.to_batch_output()["book_pnl"]["values"]["up100"]
   cube.pnl_attribution()["scenario_attribution"]["up100"]["top_contributors"][0]

The aggregation helpers preserve scenario provenance in their attached
``.metadata`` payload, so downstream explain code does not have to reconstruct
which scenario pack, shift template, or pipeline settings produced a ladder.
The published ``book_pnl`` and ``position_pnl`` payloads now put actual P&L
deltas in ``values`` and keep the underlying scenario levels under
``metadata["levels"]``.

For the first supported future-value workflow, Trellis now also exposes a
trade/date/path cube for vanilla interest-rate swaps through
``trellis.models.monte_carlo.simulation_substrate``:

.. code-block:: python

   from trellis.models.monte_carlo.simulation_substrate import (
       price_interest_rate_swap_future_value_cube,
   )

   cube = price_interest_rate_swap_future_value_cube(
       name="payer_swap",
       spec=swap_spec,
       market_state=market_state,
       n_paths=4000,
       n_steps=120,
       seed=7,
   )

   cube.position_names
   cube.observation_dates
   cube.values_for_position("payer_swap")
   cube.expected_positive_exposure()

This ``FutureValueCube`` is a clean-value surface with explicit ``post_event``
semantics on the shared floating-boundary observation grid. It is useful for
checked future-value workflows and validation projections, but it is not yet a
netting, collateral, or xVA engine.

The same swap workflow can now start from the admitted route-free execution
artifact instead of a hand-built ``SwapSpec``:

.. code-block:: python

   from trellis.execution import (
       build_future_value_cube_from_execution_ir,
       compile_static_leg_execution_ir,
   )

   execution_ir = compile_static_leg_execution_ir(static_leg_swap_contract_ir)
   cube = build_future_value_cube_from_execution_ir(
       execution_ir,
       market_state,
       position_name="payer_swap",
       n_paths=4000,
       n_steps=120,
       seed=7,
   )

Today that execution-backed future-value bridge is intentionally limited to the
admitted vanilla fixed-float IRS cohort. Basis swaps, bonds, scheduled strips,
and broader xVA-style aggregation are still later work.

For the first execution-backed precursor summaries on top of that bridge:

.. code-block:: python

   from trellis.execution import (
       summarize_discounted_execution_ir,
       summarize_future_value_execution_ir,
   )

   discounted = summarize_discounted_execution_ir(execution_ir, market_state)
   future_value = summarize_future_value_execution_ir(
       execution_ir,
       market_state,
       position_name="payer_swap",
       n_paths=4000,
       n_steps=120,
       seed=7,
   )

   discounted.present_value
   future_value.current_value
   future_value.expected_positive_exposure
   future_value.potential_future_exposure

These summaries are meant for reporting, validation, and later xVA-adjacent
plumbing. They are still pre-netting and pre-collateral outputs, not a full
counterparty-risk service.

For multiple swaps on one shared simulation, use
``price_interest_rate_swap_portfolio_future_value_cube(...)`` and provide a
name-to-``SwapSpec`` mapping or a ``Book`` of ``SwapPayoff`` positions. The
result is the same ``FutureValueCube`` contract, now populated on the union of
the portfolio's floating-boundary dates so later aggregation semantics remain
well-defined.

Collateral and netting-set semantics are now represented explicitly before
those later aggregation workflows run:

.. code-block:: python

   from trellis.analytics.counterparty import (
       CollateralAgreement,
       CounterpartySemanticContract,
       NettingSet,
       XVAAssumptionSet,
       aggregate_netting_set_exposures,
       compute_exposure_metrics,
       price_counterparty_xva,
       price_interest_rate_swap_cva_monte_carlo,
       price_interest_rate_swap_independent_cva,
       price_interest_rate_swap_wrong_way_cva,
       project_collateral_state,
       validate_counterparty_semantic_contract,
   )

   agreement = CollateralAgreement(
       agreement_id="csa_alpha",
       collateral_currency="USD",
       threshold=100_000.0,
       margin_period_of_risk_days=10,
   )
   netting_set = NettingSet(
       netting_set_id="ns_alpha",
       counterparty_id="bank_alpha",
       position_names=("payer_swap", "receiver_swap"),
       collateral_agreement_id="csa_alpha",
       exposure_currency="USD",
   )
   contract = CounterpartySemanticContract(
       contract_id="cp_alpha",
       netting_sets=(netting_set,),
       collateral_agreements=(agreement,),
       covered_position_names=("payer_swap", "receiver_swap"),
   )

   report = validate_counterparty_semantic_contract(contract)
   report.ok
   contract.to_dict()["runtime_semantics"]

   projection = project_collateral_state(
       cube,
       netting_set=netting_set,
       collateral_agreement=agreement,
   )
   projection.collateral_balance
   projection.collateralized_exposure

   exposure_cube = aggregate_netting_set_exposures(
       cube,
       netting_sets=(netting_set,),
       collateral_projections={"ns_alpha": projection},
   )
   exposure_cube.closeout_input_for_set("ns_alpha")

   metrics = compute_exposure_metrics(exposure_cube, pfe_levels=(0.95, 0.99))
   metrics.expected_exposure
   metrics.epe
   metrics.pfe[0.95]

   xva = price_counterparty_xva(
       cube,
       counterparty_contract=contract,
       assumptions=XVAAssumptionSet(
           counterparty_hazard_rate=0.02,
           counterparty_recovery_rate=0.40,
           own_hazard_rate=0.01,
           own_recovery_rate=0.40,
           funding_spread=0.005,
       ),
       pfe_levels=(0.95,),
   )
   xva.cva
   xva.dva
   xva.fva
   xva.total_xva

   swap_cva = price_interest_rate_swap_cva_monte_carlo(
       market_state,
       n_paths=1024,
       n_steps=72,
       seed=52,
   )
   independent = price_interest_rate_swap_independent_cva(market_state)
   wrong_way = price_interest_rate_swap_wrong_way_cva(
       market_state,
       default_exposure_correlation=0.35,
   )

The projection is deliberately explicit: held collateral is computed from
valuation-lagged netted values, and closeout values come from the margin-period
observation horizon. The netting-set exposure cube turns those per-set
projections into closeout-ready packets. The first metric output reports
portfolio and per-netting-set ``EE``/``EPE``/``PFE`` curves. The xVA workflow is
bounded to scalar flat-hazard ``CVA``/``DVA``/``FVA`` assumptions over that same
exposure stack. The IRS convenience helpers use the supported vanilla
fixed-float swap future-value cube and the same bounded xVA stack; the
wrong-way helper tilts default intensity pathwise from exposure and is intended
for controlled comparisons against the independent helper. It is not a
replacement for an enterprise counterparty-risk, capital, margin, or funding
platform.

The runtime analytics surface now also exposes spot ``delta`` and ``gamma``
plus roll-down ``theta`` through ``Session.analyze(...)``. Delta and gamma use
finite-difference repricing on one selected spot binding, while theta rolls the
market-state dates forward and reports ``V(t + dt) - V(t)`` for the requested
calendar-day step:

.. code-block:: python

   result = s.analyze(
       payoff,
       measures=[
           {"delta": {"bump_pct": 1.0}},
           {"gamma": {"bump_pct": 1.0}},
           {"theta": {"day_step": 1}},
       ],
   )

Delta and gamma require a usable spot binding. Trellis accepts either
``market_state.spot`` or one selected underlier spot from the backing market
snapshot. If no unambiguous spot binding exists, the runtime now raises an
explicit error instead of silently omitting the measure.

Those scalar outputs are float-like objects with attached provenance. In
practice that means ``result.delta.metadata["resolved_derivative_method"]``
reports ``"spot_central_bump"``, ``result.delta.metadata["resolved_spot_binding"]``
shows which spot binding was bumped, and ``result.theta.metadata["day_step"]``
records the calendar roll that produced theta.

When you request ``key_rate_durations`` through ``Session.price(...)``,
``Session.greeks(...)``, or ``Session.risk_report(...)``, Trellis now uses the
same interpolation-aware bucket engine as ``Session.analyze(...)`` and returns
numeric tenor keys on the active curve grid, for example ``{1.0: ..., 5.0:
...}`` instead of legacy string labels such as ``"KRD_5.0y"``.

Those risk surfaces are now dict-like objects with attached methodology
metadata. In practice that means you can inspect
``result.greeks["key_rate_durations"].metadata`` or
``result.scenario_pnl.metadata`` to see whether Trellis used direct
zero-curve bucket shocks or a rebuild-based quote-space workflow, which bucket
grid it used, and whether any fallback occurred.

For public ``YieldCurve`` inputs on the native tenor grid, the same metadata
now also records ``resolved_derivative_method="autodiff_public_curve"``.
Off-grid key-rate buckets still resolve through the interpolation-aware bucket
shock substrate instead, so the metadata tells you whether you got a traced
node-value sensitivity or a bucket-bump sensitivity.

For interpolation-aware custom KRD buckets, use ``Session.analyze(...)`` with
an explicit ``key_rate_durations`` measure configuration. The requested tenor
grid becomes the piecewise-linear risk grid, so off-grid buckets such as ``7Y``
no longer collapse to zero just because the base curve only carries ``5Y`` and
``10Y`` knots:

.. code-block:: python

   from trellis.core.payoff import DeterministicCashflowPayoff

   krd = s.analyze(
       DeterministicCashflowPayoff(bond),
       measures=[
           {
               "key_rate_durations": {
                   "tenors": (2.0, 5.0, 7.0, 10.0),
                   "bump_bps": 25.0,
               }
           }
       ],
   ).key_rate_durations

If the active discount curve came from a bootstrapped snapshot with recorded
``bootstrap_runs`` provenance, ``Session.analyze(...)`` can also request a
quote-space rebuild workflow:

.. code-block:: python

   rebuild_krd = s.analyze(
       DeterministicCashflowPayoff(bond),
       measures=[
           {
               "key_rate_durations": {
                   "methodology": "curve_rebuild",
                   "bump_bps": 25.0,
               }
           }
       ],
   ).key_rate_durations

   assert rebuild_krd.metadata["resolved_methodology"] == "curve_rebuild"

The same analytics surface now supports named twist and butterfly rate
scenarios through ``scenario_pnl``:

.. code-block:: python

   scenario_pnl = s.analyze(
       DeterministicCashflowPayoff(bond),
       measures=[
           {
               "scenario_pnl": {
                   "scenario_packs": ("twist", "butterfly"),
                   "bucket_tenors": (2.0, 5.0, 10.0, 30.0),
                   "pack_amplitude_bps": 25.0,
               }
           }
       ],
   ).scenario_pnl

When you request scenario packs without an explicit parallel-shift ladder,
Trellis now treats that as a pack-only request. Pass
``"include_parallel_shifts": True`` if you want both the named scenarios and
the parallel ``shifts_bps`` ladder in the same result.

Bootstrap-backed sessions can also run the named packs through the rebuild
workflow so the shocks follow the quoted curve instruments instead of only the
final zero curve:

.. code-block:: python

   rebuild_scenarios = s.analyze(
       DeterministicCashflowPayoff(bond),
       measures=[
           {
               "scenario_pnl": {
                   "methodology": "curve_rebuild",
                   "scenario_packs": ("twist", "butterfly"),
                   "bucket_tenors": (1.0, 2.0, 5.0, 10.0),
               }
           }
       ],
   ).scenario_pnl

Each named entry reports P&L relative to the base valuation while keeping the
bucket assumptions explicit in the scenario name, for example
``"twist_steepener_25bp"`` or ``"butterfly_belly_up_25bp"``. The attached
``.metadata`` payload records the resolved methodology, bucket conventions, and
any fallback reason when a rebuild request had to drop back to zero-curve
shocks. The saved ``scenario_templates`` emitted by that metadata now preserve
the concrete methodology as well, so replaying a rebuild-based saved template
through ``Pipeline.scenarios([{"scenario_template": ...}])`` stays in
quote-space instead of silently degrading to a zero-curve bump.

Bucketed vega now uses the same explicit substrate idea on the volatility
side. Request ``vega`` with both ``expiries`` and ``strikes`` to get a
dict-like expiry/strike surface instead of one coarse scalar:

.. code-block:: python

   vega_surface = s.analyze(
       payoff,
       measures=[
           {
               "vega": {
                   "expiries": (1.0, 1.5, 2.0),
                   "strikes": (90.0, 100.0, 110.0),
                   "bump_pct": 1.0,
               }
           }
       ],
   ).vega

   assert vega_surface[1.5][100.0] != 0.0
   assert vega_surface.metadata["bucket_convention"] == "expiry_strike"

The attached ``.metadata`` payload records the configured bucket grid, the
resolved derivative method, the resolved surface type, and any warnings. Two
warning codes are especially useful in practice:

- ``interpolated_surface_bucket`` means the requested bucket does not land on
  an observed surface node and was synthesized from the surrounding grid
- ``flat_surface_expanded`` means the runtime started from ``FlatVol`` and had
  to expand it onto the requested bucket grid before shocking it

When you omit ``expiries`` and ``strikes``, ``vega`` returns a float-like
scalar result with the same metadata pattern. ``FlatVol`` resolves through
``resolved_derivative_method="autodiff_flat_vol"``, ``GridVolSurface`` resolves
through ``"surface_parallel_bucket_bump"``, and unsupported custom surfaces now
record ``"representative_flat_vol_bump"`` plus a
``representative_surface_reduction`` warning instead of silently hiding the
surface reduction.

The supported pod-risk workflows now also have a checked throughput baseline in
``docs/benchmarks/pod_risk_workflows.md``. That report covers the shared
scenario-result cube path, rebuild-based rates-risk workflows, bucketed vega,
and the spot-risk measure bundle through the same public/runtime entrypoints
shown above.

Institutional exposure workflows have their own checked benchmark report in
``docs/benchmarks/counterparty_exposure_workflows.md``. It covers the supported
swap-portfolio future-value cube and the warm-started collateral/netting
``EE``/``EPE``/``PFE`` reduction path.

Callable-bond analytics now have two dedicated runtime measures as well:

- ``oas_duration`` reports effective duration on the callable tree, with an
  optional market-price anchor if you want the current OAS solved first
- ``callable_scenario_explain`` returns a callable-specific rate-shock ladder
  showing callable price, straight-bond reference price, and the implied call
  option value under each scenario

These callable measures are intentionally explicit about scope. Today they are
implemented for callable-bond payoffs with a real call schedule; non-callable
payoffs fail with a direct error instead of silently returning an empty field.

Trace Artifacts
---------------

When a request goes through the build loop, Trellis records a machine-readable analytical trace plus a Markdown rendering of the same build steps. The task result and persisted task-run record keep the trace paths even for reused analytical routes, so you can inspect route selection, decomposition, validation, fallback decisions, and cache/reuse behavior after the run.

For migrated semantic families, the platform trace also includes the selected
DSL route, the typed family IR payload, exact primitive/helper targets, and any
structured lowering errors. That makes it possible to see why a request
selected, for example, a CDS expected-first-event composition or an
nth-to-default analytical rank integration or sampled default-time composition
instead of a generic analytical or generic copula path.

The same trace now includes the compiled validation contract summary, including
deterministic check ids and normalized comparison relations such as
``within_tolerance``, ``<=``, and ``>=``. That makes comparison-task and
bound-check failures easier to replay without inferring intent from route names.

The trace also records semantic-validator failures tied to the compiled
primitive contract. If a generated adapter ignores a required checked helper,
the failure now shows up before the build is accepted instead of surfacing only
as a later comparison or runtime error.

For multi-curve market data, the compiled ``MarketState`` also remembers which
named curve was selected for the runtime path, so the trace can show both the
available curve set and the exact curve contract that was used to price the
request. That selection provenance is also repeated in the runtime contract and
task-run record so replay tools can explain the chosen discount, forecast, or
credit curve without re-resolving market data.

If an analytical trace stores that binding only under
``runtime_contract.snapshot_reference.selected_curve_names`` (instead of a
top-level ``selected_curve_names`` context field), replay summaries still read
the same names back. The replay/debug path therefore uses one curve-role
contract even when trace producers emit slightly different context layouts.

If the curves were bootstrapped from rate instruments, that source-selection
step is still preserved: the snapshot holds the named bootstrapped curves and
the runtime state records which one was actually used.

Basket-credit tranche pricing can also consume a calibrated correlation
surface from ``MarketState.correlation_surface`` when the contract does not
provide an explicit correlation. Explicit contract-level correlation still
wins; the materialized surface is the bounded fallback for exact
maturity/attachment/detachment nodes produced by the homogeneous calibration
workflow.

For lower-level homogeneous loss analysis, use the public composition
primitives directly. They accept default-count evidence and do not bind a CDO
product or hide market/cashflow conventions:

.. code-block:: python

   import numpy as np

   from trellis.models.copulas.correlation import equicorrelation_matrix
   from trellis.models.copulas.factor import FactorCopula
   from trellis.models.loss_layers import (
       bounded_layer_loss_fraction,
       homogeneous_pool_loss_fraction,
   )

   pool_size = 100
   counts, probabilities = FactorCopula(
       n_names=pool_size,
       correlation=0.30,
   ).loss_distribution(marginal_prob=0.05)

   # The same matrix constructor can be supplied to GaussianCopula or
   # StudentTCopula when sampled default-time evidence is required.
   correlation_matrix = equicorrelation_matrix(pool_size, 0.30)

   pool_loss = homogeneous_pool_loss_fraction(
       counts,
       pool_size=pool_size,
       recovery=0.40,
   )
   layer_loss = bounded_layer_loss_fraction(
       pool_loss,
       attachment=0.03,
       detachment=0.07,
   )
   expected_layer_loss = float(np.sum(layer_loss * probabilities))

``expected_layer_loss`` is a fraction of total pool notional, capped at the
layer width; it is not normalized by that width. For a sampled Student-t lane,
sum ``sample_default_times(...) <= horizon`` across names to obtain one count
per path, pass those counts through the same two loss functions, and average
the resulting layer losses. The T49 comparison route performs exactly those
two independent assemblies: analytical default-count probabilities for its
Gaussian target and spec-seeded default-time paths for its Student-t target.
Both multiply expected layer loss by resolved notional and discount factor.
Its reported fair spread is a bounded quarterly-annuity diagnostic, not a full
synthetic-CDO premium-leg valuation. The product-level tranche helper remains
available as compatibility/reference evidence but is excluded from generated
construction imports; this primitive API does not claim heterogeneous credit
or production base-correlation support.

Credit-index spread options have a bounded helper surface for task/eval
comparisons:

.. code-block:: python

   from trellis.models.credit_index_option import (
       CreditIndexOptionSpec,
       price_credit_index_option_black_on_spread,
       price_credit_index_option_monte_carlo,
   )

   spec = CreditIndexOptionSpec(
       notional=10_000_000.0,
       forward_spread=0.0125,
       strike_spread=0.0100,
       spread_volatility=0.30,
       maturity_years=1.25,
       index_annuity=4.2,
       option_type="call",
   )

   black = price_credit_index_option_black_on_spread(market_state, spec)
   mc = price_credit_index_option_monte_carlo(
       market_state,
       spec,
       n_paths=65_536,
       seed=55,
   )

This helper treats the credit index option as an option on quoted forward
spread times an explicit index annuity. It is not a replacement for index
curve calibration, tranche-loss modeling, or base-correlation workflows.

Missing Data Errors
-------------------

If required market data is missing, you get a helpful error:

.. code-block:: text

   MissingCapabilityError: Missing market data: ['black_vol_surface']
     Missing market data: 'black_vol_surface' — Black (lognormal) implied volatility surface.
       How to provide: Session(vol_surface=FlatVol(0.20))

Optional compiled pricing
-------------------------

A build with the optional C++ extension automatically accelerates standard
CRR American puts and European Heston ADI pricing. The checked-in American
put adapter and newly generated deterministic tree adapters can use compact
storage for scalar prices. Existing saved adapters that build a full lattice
remain valid. Keep using the same specifications, market inputs and methods. Set ``TRELLIS_DISABLE_NATIVE=1`` to compare with the Python
implementation. An installation without the extension uses Python.
