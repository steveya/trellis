Lattice Algebra
===============

This note records the lattice algebra that Trellis ships and the general
framework under development. It is the lattice counterpart to
:doc:`contract_algebra`.

A Trellis lattice is a calibrated family of positive one-step pricing operators
on finite recombining state spaces. Contracts are linear cashflow claims wrapped
by finite-state overlays and single-controller obstacle operators.

The goal is not one universal tree implementation. The goal is one checked API
boundary that multiple lattice families can target, so that the semantic DSL,
route registry, and agent system interact with lattice pricing through
consistent, type-safe contracts rather than ad hoc per-product wiring.

Mathematical Foundation
-----------------------

The general lattice algebra is defined as a **finite-horizon positive Markov
pricing system on a recombining graded state graph**. Classical binomial and
trinomial trees are first-class specializations.

Fix a time grid :math:`\Pi = \{0=t_0 < t_1 < \cdots < t_n = T\}`. At each
time step :math:`m`, let :math:`E_m` be a finite state set. Each node carries:

- **Latent state** :math:`X_m : E_m \to \mathbb{R}^d` — where the model
  evolves and moment matching is defined.
- **Observable bundle** :math:`Y_m : E_m \to \mathcal{O}` — what contracts
  actually inspect.

The one-step pricing operator kernel is:

.. math::

   M_m(i,k) \ge 0, \qquad i \in E_m,\; k \in E_{m+1}

acting on a value vector :math:`f` defined on :math:`E_{m+1}` by:

.. math::

   (\mathcal{M}_m f)(i) = \sum_{k \in E_{m+1}} M_m(i,k)\, f(k)

Under the money-market numeraire, this factorizes as
:math:`M_m(i,k) = D_m(i) P_m(i,k)` with :math:`P_m(i,\cdot)` row-stochastic
and :math:`D_m(i) > 0`. The operator :math:`\mathcal{M}_m` is the true
invariant object; the factorization is one convenient special case.

**Recombination** means the state graph collapses exponentially many paths into
polynomially many nodes: :math:`|E_m| = O(m^q)` for fixed factor dimension.

**Local consistency** for diffusion-style families requires first- and
second-moment matching of the discrete transitions against the continuous-time
target process in latent-state space.

**Admissibility** requires positivity (:math:`P_m(i,k) \ge 0`) and
normalization (:math:`\sum_k P_m(i,k) = 1`). Silent probability clipping is a
fallback policy with diagnostics, not part of the mathematical definition.

Topology and Mesh
-----------------

Topology and numerical coordinates are separate objects.

**Topology** answers: which nodes exist at each step, which edges connect
parent to child, whether the graph recombines, and how indexing works.

**Mesh** provides coordinate maps
:math:`\chi_m : E_m \to \mathbb{R}^d` parameterized by step sizes, truncation
rules, and state transforms. Classical formulas like
:math:`x^{\text{bin}}_m(j) = (2j-m)\Delta x_m` are specific mesh instances.

This separation supports non-uniform grids, truncated lattices, log-spot
meshes, and product meshes for two-factor problems.

Observable State Mapping
~~~~~~~~~~~~~~~~~~~~~~~~

The observable bundle is obtained from the latent state through model-specific
maps:

- Additive normal: :math:`r_m(i) = \varphi_m + x_m(i)`
- Multiplicative lognormal: :math:`r_m(i) = \exp(\varphi_m + x_m(i))`
- Equity/spot: :math:`S_m(i) = \psi(x_m(i))`, often :math:`\psi(x) = e^x`

Model Registry
~~~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 15 15 20 15 15 15

   * - Model
     - Latent State
     - Observable
     - Calibration
     - Topologies
     - Mean Reversion
   * - Hull-White 1F
     - additive Gaussian
     - :math:`r = \varphi + x`
     - term structure
     - bin, tri
     - explicit
   * - Ho-Lee
     - additive Gaussian
     - :math:`r = \varphi + x`
     - term structure
     - bin, tri
     - none
   * - BDT
     - additive latent
     - :math:`r = e^{\varphi+x}`
     - term structure
     - bin, tri
     - implied
   * - Black-Karasinski
     - additive latent
     - :math:`r = e^{\varphi+x}`
     - term structure
     - bin, tri
     - explicit
   * - CRR
     - log-spot
     - :math:`S = e^x`
     - analytical
     - bin
     - none
   * - Jarrow-Rudd
     - log-spot
     - :math:`S = e^x`
     - analytical
     - bin
     - none
   * - Local Vol
     - spot / log-spot
     - :math:`S`
     - vol surface
     - bin, tri
     - none

Calibration
-----------

Calibration is defined at the level of the lattice family as constrained
fitting of the pricing operator, not as a model-specific side procedure.

Arrow-Debreu state prices are forward propagation of the same one-step pricing
operators used in rollback:

.. math::

   q_0 = \delta_{i_0}, \qquad
   q_{m+1}(k) = \sum_{i \in E_m} q_m(i)\, M_m(i,k)

The calibration round-trip: :math:`P(0,t_m) = \sum_{k \in E_m} q_m(k)` matches
market discount factors at all calibrated maturities.

Three calibration regimes exist:

- **Term structure** (short-rate models): Arrow-Debreu exact fit, closed-form
  for additive-normal, Newton for lognormal.
- **Analytical** (CRR, Jarrow-Rudd): parameters from carry, vol, time step.
- **Vol surface** (local vol): ill-posed inverse problem with smoothing /
  regularization as part of calibration target.

The three-pass protocol (seed → calibrate drift → update probabilities →
re-calibrate) is a specific solver for one-factor rate trees, not the general
definition.

Contract Algebra
----------------

The general lattice algebra distinguishes three composition layers.

Linear Claim Layer
~~~~~~~~~~~~~~~~~~

Terminal payoff :math:`H_n`, node cashflows :math:`c_m(i)`, optional edge
cashflows :math:`g_m(i,k)`. Backward induction:

.. math::

   V_n(i) = H_n(i), \qquad
   U_m(i) = c_m(i) + \sum_k M_m(i,k)\bigl(g_m(i,k) + V_{m+1}(k)\bigr)

This layer is linear and closed under addition and scalar multiplication.

Single-Controller Obstacle Layer
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Nonlinear control wrappers around the continuation value:

.. math::

   V_m(i) = \begin{cases}
   U_m(i), & m \notin A \\
   \max\{E_m^{\mathrm{ex}}(i),\, U_m(i)\}, & \text{holder maximize} \\
   \min\{E_m^{\mathrm{ex}}(i),\, U_m(i)\}, & \text{issuer minimize}
   \end{cases}

This is the discrete obstacle / Snell-envelope structure. It is not part of the
linear cashflow algebra.

In the current code this is represented by:

- ``ControllerProtocol`` on the semantic contract
- ``ExerciseLatticeIR.control_style``
- ``trellis.models.trees.control.LatticeExercisePolicy``
- ``resolve_lattice_exercise_policy_from_control_style(...)``

Event-Overlay Layer
~~~~~~~~~~~~~~~~~~~

Event overlays enlarge the state space by a finite event state
:math:`z \in Z_m`. The augmented pricing operator is:

.. math::

   \widetilde{M}_m\bigl((i,z),(k,z')\bigr)
   = M_m(i,k)\,\Gamma_m(z,z' \mid i,k)

where :math:`\Gamma_m` is an event transition kernel conditioned on the edge
:math:`(i,k)`. The edge dependence is important: barrier and related overlays
depend on what happens between parent and child states, not only on node
labels.

Applicable to: knock-in/knock-out barriers, default/no-default with recovery,
range-accrual counters, coupon-memory and notice-state mechanics.

Closure and Boundary
~~~~~~~~~~~~~~~~~~~~

The framework is closed under:

1. Addition and scalar multiplication of linear claims.
2. Application of a single-controller obstacle wrapper.
3. Finite-state augmentation by an event overlay, provided recombination and
   polynomial node growth are preserved.

The framework is **not** closed under arbitrary nesting of nonlinear control
games.

Explicit inclusion criteria:

- Finite-horizon
- Markov after finite augmentation
- Recombining with polynomial node growth
- Factor count ≤ 2
- Single numeraire
- Single-controller obstacle problems only

Shipped Lattice Slice
---------------------

The current shipped lattice boundary is:

.. code-block:: text

   SemanticContract
     -> ProductIR
     -> LatticeRecipe
     -> compile_lattice_recipe()
     -> (LatticeTopologySpec, LatticeMeshSpec, LatticeModelSpec, LatticeContractSpec)
     -> build_lattice()
     -> price_on_lattice()

The shipped ``ExerciseLatticeIR`` covers tranche-1 strategic-rights products:

- callable bonds
- Bermudan swaptions

Timing And Phase Order
~~~~~~~~~~~~~~~~~~~~~~

Same-day ordering is first-class in the shipped lattice slice.

The default tranche-1 phase order is:

- ``EVENT``
- ``OBSERVATION``
- ``DECISION``
- ``DETERMINATION``
- ``SETTLEMENT``
- ``STATE_UPDATE``

The lattice lowering validates, at minimum:

- observation before decision
- decision before settlement
- settlement dates not earlier than decision dates

Bounded Rollback Observations
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The one-factor rollback API can expose node values at an explicit, bounded set
of lattice steps. This is a numerical composition surface, not a product
pricer. At each requested nonterminal step it distinguishes:

.. math::

   C_m(i) = \sum_k M_m(i,k)V_{m+1}(k), \qquad
   U_m(i) = C_m(i) + c_m(i), \qquad
   V_m(i) = \mathcal{G}_m(U_m(i), E_m(i))

where :math:`C_m` is discounted continuation, :math:`U_m` is the value after
the current node cashflow, and :math:`V_m` is the value after the holder,
issuer, or identity control. At the terminal step, all three captured vectors
equal the terminal payoff vector because no rollback phase has occurred.

``lattice_backward_induction_result(..., observation_steps=...)`` exposes this
contract at the low-level recombining-lattice boundary.
``value_on_lattice(..., observation_steps=...)`` exposes the same immutable
``LatticeRollbackResult`` through the generalized lattice algebra. Requested
steps are validated, deduplicated, sorted, and are the only node vectors kept;
ordinary ``lattice_backward_induction(...)`` and ``price_on_lattice(...)``
continue to return scalar root values.

The shipped observation surface is intentionally limited to one-factor
contracts with node cashflows and a single controller. Edge cashflows, event
overlays, and multidimensional contracts remain available through scalar
``price_on_lattice(...)`` but do not claim phase-aware observations. Agents
should use this bounded result when they need schedule or exercise-state
composition instead of open-coding backward induction or adding a
product-specific helper.

Short-Rate Lattice Market Binding
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``resolve_short_rate_lattice_inputs(...)`` is the product-neutral boundary
between market evidence and one-factor rate-lattice construction. Given a
positive horizon, a model name, optional volatility quote coordinates, and a
bounded discretization policy, it returns the frozen
``ResolvedShortRateLatticeInputs`` value:

- canonical ``model_name`` and ``volatility_type``;
- horizon and initial short rate :math:`r_0`;
- mean reversion and lattice volatility :math:`\sigma`;
- the resolved lattice step count.

Explicit parameters and calibrated model-parameter payloads associated with
the selected lattice model take precedence. A payload for another model family
is not reused as short-rate calibration evidence.
If neither supplies :math:`\sigma`, the resolver may bind a Black-style
volatility surface quote. For a normal model it converts that quote to absolute
rate volatility using

.. math::

   \sigma_{\mathrm{rate}}
   = \sigma_{\mathrm{Black}}\max\!\left(\lvert r_0\rvert, 10^{-6}\right),

whereas a lognormal model retains :math:`\sigma_{\mathrm{Black}}`. Missing
discount or volatility evidence, unsupported model names, non-positive
horizons, and invalid step policies fail closed.

The callable/puttable fixed-income and legacy Bermudan-swaption lattice
compositions consume this same permissive binding while retaining their own
schedule and payoff semantics.  The strict physical Bermudan route described
below instead requires an exact named Hull-White parameter set and does not
admit surface conversion or defaults.  Both forms use ``MODEL_REGISTRY``,
``TERM_STRUCTURE_TARGET(...)``, and ``build_lattice(...)`` without invoking a
product pricer.

Callable And Puttable Fixed-Income Composition
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Generated callable and puttable bond routes assemble the public primitives in
this order:

1. Resolve settlement with ``settlement_date_for_fixed_income_claim(...)`` and
   measure the positive maturity horizon.
2. Call ``resolve_short_rate_lattice_inputs(...)``, select the returned
   ``model_name`` from ``MODEL_REGISTRY``, and build the calibrated lattice from
   ``BINOMIAL_1F_TOPOLOGY``, ``UNIFORM_ADDITIVE_MESH``,
   ``TERM_STRUCTURE_TARGET(...)``, and ``build_lattice(...)``.
3. Build one ``EmbeddedFixedIncomeEventTimeline`` with
   ``build_embedded_fixed_income_event_timeline(...)``.
4. Pass that same timeline to
   ``compile_embedded_fixed_income_lattice_contract_spec(...)`` with
   ``expected_control_style="issuer_min"`` for an issuer call or
   ``expected_control_style="holder_max"`` for a holder put. A mismatched
   declaration fails closed.
5. Roll back with ``price_on_lattice(...)`` and evaluate the straight-bond
   reference with ``present_value_fixed_coupon_bond(...)``.
6. Enforce the economic reference relation: callable holder value is capped by
   the straight-bond value, while puttable holder value is floored by it.

The event compiler owns coupon-step mapping, quoted exercise-price conversion,
exercise dates, and min/max control. The generated adapter owns orchestration,
model selection, and the final reference-bound check. The public
``price_callable_bond_tree(...)`` wrapper remains callable for compatibility
and independent comparison, but it is excluded from generated construction
authority.

Bermudan Swaption Composition
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Trellis has two deliberately separate Bermudan rates surfaces.  The original
``bermudan_swaption`` lane is retained as legacy T04 compatibility evidence.
It uses one fixed-leg schedule, a par-floating-leg identity, and permissive
short-rate input resolution.  Generated construction on that legacy lane
follows this order:

1. Normalize the live exercise dates and build the underlying fixed-leg payment
   timeline.
2. Resolve settlement, model parameters, horizon, and step controls once with
   ``resolve_bermudan_swaption_tree_inputs(...)``.
3. Build the calibrated one-factor rate lattice from
   ``BINOMIAL_1F_TOPOLOGY``, ``UNIFORM_ADDITIVE_MESH``,
   ``TERM_STRUCTURE_TARGET``, and ``build_lattice(...)``.
4. Map exercise and payment times with ``lattice_step_from_time(...)``.
5. Represent fixed coupons and principal as a ``LatticeLinearClaimSpec`` and
   value that claim with
   ``value_on_lattice(..., observation_steps=exercise_steps)``.
6. Form payer or receiver swap values in the generated adapter, attach
   ``LatticeControlSpec(objective="holder_max", ...)``, and evaluate the option
   ``LatticeContractSpec`` with ``price_on_lattice(...)``.

Let :math:`C_m^{\mathrm{fixed}}(i)` denote the discounted fixed-leg continuation
value at exercise step :math:`m`, consistent with the phase notation above.
Under the admitted par-floating-leg representation, the payer and receiver
exercise underlyings are

.. math::

   S_m^{\mathrm{payer}}(i) = N - C_m^{\mathrm{fixed}}(i), \qquad
   S_m^{\mathrm{receiver}}(i) = -S_m^{\mathrm{payer}}(i).

The immediate holder value is :math:`\max(S_m(i), 0)`. The fixed-leg value must
come from ``LatticeRollbackObservation.continuation_values``. Using
``post_cashflow_values`` would include a fixed coupon paid at the exercise step
and can double count that coupon in the exercise underlying.

Its builder navigation entry is
``bermudan_swaption_rate_lattice_composition`` in the canonical API map. The
retained product pricing wrapper and product contract compiler are compatibility
and independent reference surfaces only; neither is admitted as generated
construction authority.  This lane must not be selected for a request that
declares physical delivery, separate discount and forecast curves, explicit
exercise-to-swap-start pairs, or independent fixed/floating conventions.

The strict ``physical_bermudan_swaption`` lane uses the distinct
``physical_bermudan_swaption_lattice`` route.  It requires all of the following
before generation:

* ordered exercise dates and an exact swap-start date for each exercise;
* one common co-terminal maturity;
* complete fixed and floating frequency, day-count, calendar,
  business-day-adjustment, stub, roll, and payment/reset/fixing-lag terms;
* a first adjusted fixed accrual start on or after each corresponding exercise
  date;
* separate named discount and forecast curves;
* an exact named, provenance-complete Hull-White parameter set containing
  finite non-negative ``mean_reversion`` and ``sigma``;
* ACT/365F model time, an exact shipped calendar, an authored lattice step
  count, and maximum date-mapping error; and
* physical settlement with the bounded
  ``static_additive_forward_basis`` projection policy.

For a floating accrual period :math:`[A,B]` with accrual fraction
:math:`\alpha`, the time-zero discount and forecast forwards are

.. math::

   L_d(0;A,B) = \frac{P_d(0,A)/P_d(0,B)-1}{\alpha}, \qquad
   L_f(0;A,B) = \frac{P_f(0,A)/P_f(0,B)-1}{\alpha}.

The checked bounded model holds
:math:`b(A,B)=L_f(0;A,B)-L_d(0;A,B)` fixed at every node.  At exercise
:math:`t_e`, conditional discount-bond values from the calibrated short-rate
lattice produce

.. math::

   L_d(t_e;A,B)=\frac{P_d(t_e,A)/P_d(t_e,B)-1}{\alpha},
   \qquad L_f(t_e;A,B)=L_d(t_e;A,B)+b(A,B).

The floating and fixed tails are valued coupon by coupon with their own
schedules and payment dates.  Immediate exercise is the positive part of the
payer or receiver signed swap-tail value; backward induction applies the
holder maximum at every authored exercise date.

The generated adapter compiles the strict semantic spec with
``compile_physical_bermudan_swap_tail_spec(...)``, binds
``NamedRateCurve`` instances, resolves only the named parameter set, builds the
generic Hull-White lattice, and calls
``price_physical_bermudan_swaption_lattice(...)``.  Every economically used
adjusted date must map within the authored tolerance, and two distinct dates
may not collide on one lattice step.  There is no Black-volatility conversion,
default mean reversion, European fallback, or legacy Bermudan helper on this
route.

This strict lane is still bounded to a one-factor, constant-parameter
Hull-White lattice, simple floating coupons, and deterministic additive basis.
ACT/ACT ICMA coupons are rejected until explicit quasi-coupon reference periods
exist, and parameterized day-of-month rolls or unimplemented calendar aliases
are not approximated. Seasoned or pre-started fixed tails are also rejected
when business-day adjustment moves the first fixed accrual start before
exercise, because the kernel has no accrued-settlement treatment. The separate
Bermudan rates Monte Carlo limitation remains unchanged.

``P005`` is the executable regression for this boundary.  Its dedicated
``usd_rates_smile_physical_bermudan`` scenario selects ``usd_ois``,
``USD-SOFR-3M``, and the mock calibrated-source
``usd_rates_smile_hw1f`` parameter fixture without exposing that pack to other
users of the shared rates scenario.  With the three declared exercise-to-start
pairs, 2030-11-15 co-terminal maturity, and 2,195 lattice
steps, the strict lattice lane returns approximately ``58,469.1044`` for a USD
1,000,000 payer contract struck at 3%.  That number is a deterministic
regression anchor for this exact task contract, not a claim that nearby
Bermudan conventions are equivalent.  The paired Monte Carlo target has no
admitted composition and therefore contributes no price or build attempt; the
lattice result remains visible while cross-validation reports insufficient
results.

Typed Contract Inputs
~~~~~~~~~~~~~~~~~~~~~

The current lattice slice relies on typed semantic inputs:

- ``SemanticTimeline``
- ``ObservableSpec``
- ``StateField``
- ``ObligationSpec``
- ``ControllerProtocol``

For callable bonds, the required typed observables include:

- ``discount_curve``
- ``cashflow_schedule``

For Bermudan swaptions, the required typed observables include:

- ``forward_rate``
- ``discount_curve``

Admissibility
~~~~~~~~~~~~~

Lattice admissibility is typed through ``RouteSpec.admissibility`` and checked
through ``BuildGateDecision``.

The lattice checks cover:

- topology/model compatibility
- calibration-target compatibility
- supported control styles (``holder_max``, ``issuer_min``, ``identity``)
- factor-count limits
- overlay state-growth limits
- event support
- Numba-compatibility of compiled rollback shape
- reporting and multicurrency limits

Primitive-Composed Equity Exercise Routes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Generated American and Bermudan vanilla equity adapters use the general
lattice algebra directly. The composition boundary is:

#. resolve scalar spot, discount rate, dividend carry, volatility, maturity,
   strike, and option type
   with ``resolve_single_state_diffusion_inputs(...)``;
#. declare ``equity_tree(...)`` and attach holder exercise through
   ``with_control(...)``;
#. map contractual Bermudan dates to explicit lattice steps when applicable;
#. call ``compile_lattice_recipe(...)``, ``build_lattice(...)``, and
   ``price_on_lattice(...)``.

The generated adapter owns contract and market composition. The library owns
tree probabilities, topology, and backward induction. The compatibility
``price_vanilla_equity_option_tree(...)`` wrapper remains useful as a reference
and migration surface, but it is not route authority for generated adapters.

Primitive-Composed European Swaption Trees
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The single-exercise European swaption tree lane also uses the general lattice
algebra directly. Its admitted boundary requires ``swap_start == expiry_date``
and composes the following public surfaces:

#. construct a one-exercise ``BermudanSwaptionTreeSpec``;
#. apply ``resolve_swaption_curve_basis_spread(...)`` to the tree strike;
#. call ``resolve_bermudan_swaption_tree_inputs(...)`` to bind settlement,
   schedule, short-rate seed, volatility, mean reversion, horizon, and step
   count;
#. build a Hull-White or BDT lattice from ``BINOMIAL_1F_TOPOLOGY``,
   ``UNIFORM_ADDITIVE_MESH``, ``TERM_STRUCTURE_TARGET(...)``, and
   ``build_lattice(...)``;
#. compile the one-exercise swap claim with
   ``compile_bermudan_swaption_contract_spec(...)``; and
#. evaluate the compiled contract with ``price_on_lattice(...)``.

``ResolvedBermudanSwaptionTreeInputs`` retains both ``mean_reversion`` and
``sigma`` so callers do not need to re-enter a product-method builder to
recover model parameters. ``price_swaption_tree(...)`` and
``build_swaption_tree_spec(...)`` remain compatibility and independent
reference surfaces, not generated construction authority.

Partial-Horizon Rollback And Discount-Bond Options
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``lattice_backward_induction(...)`` and
``lattice_backward_induction_result(...)`` accept an optional
``terminal_step``. It defaults to ``lattice.n_steps``; an earlier exact integer
applies the terminal payoff at that step and rolls only to the root.
``observation_steps`` are validated against the selected partial horizon, not
against unused later lattice storage.

The zero-coupon-bond option tree route uses this product-neutral boundary:

#. resolve dates, unit-face strike, direction, volatility, and model parameters
   with ``resolve_discount_bond_claim_inputs(...)``;
#. build one Ho-Lee or Hull-White lattice through ``MODEL_REGISTRY``,
   ``BINOMIAL_1F_TOPOLOGY``, ``UNIFORM_ADDITIVE_MESH``,
   ``TERM_STRUCTURE_TARGET(...)``, and ``build_lattice(...)``;
#. map expiry and maturity with ``lattice_step_from_time(...)``;
#. roll a unit bond from ``bond_step`` while observing the expiry nodes; and
#. roll the option payoff from ``expiry_step`` to the root.

Generated code must use the generic rollback API rather than duplicating its
loops. This lane is bounded to European one-factor Ho-Lee/Hull-White claims on
the selected lattice grid.

Compatibility And Reference Surfaces
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``trellis.models.callable_bond_tree.price_callable_bond_tree`` and
``trellis.models.bermudan_swaption_tree.price_bermudan_swaption_tree`` remain
public compatibility and independent-reference surfaces; neither is generated
route authority. ``trellis.models.zcb_option_tree.price_zcb_option_tree``
remains a checked compatibility/reference entry point. It composes the same
generic partial-horizon rollback internally but is not generated route
authority.

Target API Design
-----------------

The target API exposes the mathematical layers directly.

``LatticeTopologySpec``
   Pure graph structure: branching, node count, child/parent indices.
   No displacement or coordinates.

``LatticeMeshSpec``
   Coordinate maps, step sizes, metric functions, truncation rules,
   state transforms.

``LatticeModelSpec``
   Model family with pricing_operator_fn (first-class), observable_fn,
   numeraire, calibration strategy, state space type.

``LatticeLinearClaimSpec``
   Terminal payoff, node cashflows, edge cashflows.

``LatticeControlSpec``
   Objective (holder_max / issuer_min / identity), exercise steps,
   exercise value function.

``EventOverlaySpec``
   Edge-aware event transition kernel for barriers, defaults, accruals.

``LatticeContractSpec``
   Composite: claim + control + overlay + timeline.

``LatticeRecipe``
   Declarative agent-facing surface with named families and parameter
   objects. Compiled to internal specs via ``compile_lattice_recipe()``.

``CalibrationStrategy``
   Protocol with implementations: ``TermStructureCalibration``,
   ``AnalyticalCalibration``, ``LocalVolCalibration``.

Unified entry points:

- ``build_lattice(topology, mesh, model, calibration_target)``
- ``price_on_lattice(lattice, contract_spec)``
- ``value_on_lattice(lattice, contract_spec, observation_steps=...)`` for
  bounded node-phase evidence on the admitted one-factor path

Implemented Advanced Families
-----------------------------

The currently checked advanced extensions are:

- ``LocalVolCalibration`` on a recombining trinomial log-spot mesh, with
  structured probability diagnostics and validation against PDE/Monte Carlo
- ``product_binomial_2f`` for low-dimensional correlated spot products
- shared lattice/PDE adapters in ``trellis.models.grid_protocols`` for common
  spatial-grid and exercise-boundary concepts

These are still intentionally narrower than the full design appendix. The code
supports the shipped local-vol and two-factor contracts that fit the boundary;
it does not claim universal closure over every implied tree, hybrid, or PDE
scheme.

Two-Factor Extension
--------------------

A two-factor lattice uses product state sets
:math:`E_m = E_m^{(1)} \times E_m^{(2)}` with joint kernel satisfying
moment/covariance matching. Implementations may use decorrelation transforms
or sparse joint kernel construction. For trinomial × trinomial:
:math:`|E_m| = (2m+1)^2`, giving :math:`O(n^3)` total nodes.

Lattice-PDE Bridge
------------------

The common bridge is not "trees and PDEs are the same thing." The bridge is a
shared vocabulary:

- ``SpatialGrid`` adapters for lattice and PDE domains
- shared exercise-boundary objects for single-obstacle problems
- backend-specific rollback engines consuming the same obstacle semantics

The bridge is implemented for low-dimensional obstacle problems such as the
American put canary. It is not a claim that every lattice is literally an
explicit finite-difference scheme.

Proof Obligations
-----------------

The lattice algebra carries explicit proof obligations:

- **Operator positivity**: :math:`M_m(i,k) \ge 0` everywhere.
- **State-price consistency**: row-sums, Arrow-Debreu sums match discount
  factors.
- **Martingale test**: tradables are martingales under chosen numeraire.
- **Expressiveness**: all registered families through unified interface.
- **Closure**: overlay augmentation preserves well-formed lattice.
- **Cross-route agreement**: lattice vs analytical/PDE/MC within tolerance.
- **Refinement behavior**: convergence envelope at n, 2n, 4n steps;
  Richardson-style reference. Lattice convergence is often oscillatory.
- **Performance**: 1D fast paths stay within a bounded regression envelope
  relative to direct rollback; fallback is warned, not silent; overlays and
  non-fast-path multidimensional contracts are explicit.

Performance Contract
--------------------

The generalized API exposes the following pricing-path policy:

- ``fast_linear_*`` for plain 1D linear claims
- ``fast_obstacle_*`` for 1D single-controller obstacle problems
- ``fast_product_2d_*`` for terminal-only two-factor product claims
- ``python_*_fallback`` with a runtime warning for overlays and other
  contracts outside the compiled fast path

Carve-Outs
----------

The following families are explicitly outside the general lattice algebra:

- Non-recombining trees (HJM/LMM without Markov projection)
- Non-Markov trees (rough-vol, H < 0.5)
- High-dimensional baskets (5+ underlyings)
- Multi-controller game structures (callable-puttable-convertible)

See :doc:`../developer/lattice_algebra_boundary_adr` for the formal boundary.

Implementation Roadmap
----------------------

.. code-block:: text

   Wave 1 (Foundation):  QUA-484, QUA-506, QUA-487
   Wave 2 (Migration):   QUA-485, QUA-486, QUA-510
   Wave 3 (Advanced):    QUA-507, QUA-508, QUA-509
   Wave 4 (Validation):  QUA-488, QUA-489

References
----------

- Nelson & Ramaswamy (1990), *Simple Binomial Processes as Diffusion
  Approximations in Financial Models*
- Derman, Ergener & Kani (1995), *Enhanced Numerical Methods for Options
  with Barriers*
- Derman, Kani & Zou (1996), *The Local Volatility Surface*
- Kirkby, Dang & Nguyen (2020), *A General CTMC Approximation for
  Multi-Asset Option Pricing*
- See ``trellis_lattice_algebra_design.md`` for full reference list

American put rollback
---------------------

The optional C++ kernel prices an unrestricted one-factor CRR American put.
At each node it takes the larger of discounted continuation and intrinsic
value, including at the root. The scalar helper and eligible compiled
recipes compute powers of the up and down multipliers once and store two
value rows. This takes linear space and quadratic work in the step count.
The agent resolves the dividend yield, uses the rate less that yield for
the CRR probabilities and discounts at the full rate. The adapter retains
responsibility for expiry and notional.

For a scalar result, pass the compiled contract to the builder and pricer.

.. code-block:: python

   topology, mesh, model, contract = compile_lattice_recipe(recipe)
   lattice = build_lattice(
       topology, mesh, model, scalar_contract=contract,
       spot=spot, rate=rate, dividend_yield=dividend_yield,
       sigma=sigma, maturity=maturity, n_steps=n_steps,
   )
   price = price_on_lattice(lattice, contract)

The optional hint permits an immutable representation for a standard
American put with the built-in CRR model and calibration. The pricer checks
the actual contract again. A changed control or a request for observations
materializes the full lattice. Scheduled exercise, callbacks, overlays and
other models retain ordinary pricing. No new derivative rule is introduced.

Omit the hint to access or modify nodes. This always preserves the ordinary
lattice and its quadratic storage. Dense rollback uses the supplied states,
discounts and transition probabilities, including edits.
