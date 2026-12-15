Task And Eval Loops
===================

The task and evaluation layer is how Trellis measures whether the agent and
knowledge system are actually improving over time.

Task Corpus
-----------

The pricing-task surface is split across:

- ``TASKS_BENCHMARK_FINANCEPY.yaml`` for FinancePy parity tasks
- ``TASKS_EXTENSION.yaml`` for Trellis-only nearby variants
- ``TASKS_MARKET_CONSTRUCTION.yaml`` for market-construction tasks
- ``TASKS_FPML_CONFORMANCE.yaml`` for deterministic imported/native evidence
- ``TASKS_NEGATIVE.yaml`` for clarification / honest-block tasks
- ``TASKS_PROOF_LEGACY.yaml`` for retained proof-only legacy tasks

``FRAMEWORK_TASKS.yaml`` still holds non-priceable framework/meta tasks.
``trellis.agent.task_runtime`` turns pricing-task entries into offline-ready
execution contexts, market states, method plans, and benchmarkable generated
modules.

Manifest Completeness Gate
--------------------------

Task selection is fail-closed at the structural manifest boundary. Before a
pricing, negative, or framework corpus is loaded, Trellis validates the YAML
shape, unique task ids, referenced market scenarios and FinancePy bindings,
and the corpus-specific contract envelopes. The modern corpora are strict at
that boundary:

- FinancePy rows require a typed supported pricing method, a named product
  with authored economics, and a finite non-negative percentage tolerance.
- Extension rows require typed supported pricing methods, a named product
  with authored economics, and a known validation policy.
- Negative rows must enumerate either missing fields or exact unsupported
  capabilities.
- FpML pricing rows require a source contract, independent native contract,
  and absolute/relative tolerances; expected blocks require exact blocker ids.
- Framework rows require a component outcome or an explicit trigger contract.

The retained legacy proof corpus is not silently declared valid. Its
field-level incompleteness is emitted deterministically and frozen by
``TASKS_PROOF_LEGACY_BASELINE.yaml``. The baseline stores the count and digest
of exact issue identities plus a normalized fingerprint of all legacy task
content. Any semantic edit, repair, regression, or added debt therefore
requires an intentional reviewed update. A matching baseline means only that
the reviewed inventory has not moved; it is not evidence that those legacy
rows are self-contained or priceable.

Run the standalone gate with::

   /Users/steveyang/miniforge3/bin/python3 scripts/validate_task_manifests.py

Use ``--show-legacy`` for the complete migration inventory or ``--json`` for a
machine-readable report. The ordinary pricing-task loader and the dedicated
FinancePy benchmark loader run the same preflight. The main task runner and
specific-id rerunner also reject a selected incomplete or non-pricing legacy
row before default market construction, payoff synthesis, code generation, or
LLM access. A legacy row may pass this selection boundary only as executable
pricing, a named proof fixture, or a fully validated
``expected_honest_block`` contract. Product-specific field sufficiency is
tightened in the individual semantic-contract repair tickets; a structurally
valid mapping does not by itself prove that every product convention has been
authored.

FpML Conformance Tasks
----------------------

``task_kind="fpml_conformance"`` branches before the ordinary builder,
code-generation, quant-review, model-validator, and recovery loop. The task
runner compiles the declared FpML fixture through ``make_fpml_request(...)``
and ``compile_platform_request(...)``, constructs an independent native oracle
using existing ``StaticLegContractIR`` or ``ContractIR`` values, and compares:

- versioned economic identity and the complete source-neutral projection
- structural declaration, callable, validation bundle, and market binding
- deterministic price under the same named market scenario
- invariance under non-economic trade-envelope labels, identifiers, and
  metadata

The positive cohort covers the currently admitted fixed-float swap, physical
European payer swaption, and scheduled cap strip. The negative cohort requires
exact blockers for missing valuation perspective, unsupported view/version,
incomplete swap economics, ``genericProduct``, and ``nonSchemaProduct``.
Expected blocks remain fail-closed with no price, but set
``passed_expectation=true`` only when the observed blocker ids exactly match
the manifest. Their persisted import summaries include content identity,
mapping provenance, and clarification evidence without retaining XML bodies.

Run the bounded pack without external model calls with::

   /Users/steveyang/miniforge3/bin/python3 scripts/run_tasks.py \
       --corpus fpml_conformance --status all --offline-local-agents all

Then scope remediation to that result file. Certified honest blocks must not
appear as actionable failures. This corpus is conformance evidence for the
published import cohort; it does not add product support, a pricing helper, a
cookbook entry, or a new route.

The public claim governed by that evidence is the versioned
:doc:`fpml_support_matrix`; a passing task pack cannot widen the matrix beyond
the exact paired contract shapes and deterministic normalization tests.

The runtime helpers cover:

- loading task ranges and statuses
- building default or task-specific mock market states
- reusing generated modules when available
- benchmarking cached task payoffs
- normalizing task descriptions into request/build inputs

Agent Composition Guardrails
----------------------------

Task generation is intentionally assembly-first. Route and backend-binding
catalogs should expose reusable primitives and binding surfaces; generated
adapters still own product-specific payoff assembly unless a checked helper is
explicitly selected as the exact backend binding.

Runtime quant and model-validator calls are oriented by the versioned contracts
described in :doc:`runtime_agent_orientation`. Repository ``AGENTS.md`` files
govern coding-agent workflows; they are not assumed to be visible to hosted
runtime calls. The quant contract points to semantic and method-selection
indexes, while the model-validator contract starts from executed validation
evidence. Both expose cookbook entries as read-only evidence and explicitly
exclude runtime promotion authority.

Version 2 resolves those indexes into bounded task-relevant content rather than
showing hosted roles paths they cannot open. Resolution reuses ranked knowledge
including validated/promoted lessons and generated-skill records, follows
actual quant-document sections, strips
builder-only code/helper authority, and records source identities plus a digest
without persisting excerpts. Deterministic quant selection and skipped model
validation record ``prompt_injected=false`` rather than claiming that an LLM
consumed the packet.

Slim installed wheels may omit the repository's top-level documentation tree.
Those calls retain packaged canonical knowledge and record unavailable document
resources as bounded omissions; invalid indexed children and escaping paths
still fail closed.

Typed Comparison Target Lifecycle
---------------------------------

Legacy admission validates an authored ``target_tolerances_pct`` map with the
same deterministic target/reference plan used by execution. Every comparator
must have an allowance unless an explicit global ``tolerance_pct`` supplies
the fallback; unknown targets and references, malformed values, and incomplete
coverage fail before market construction or building. A ``validation_policy``
label does not waive an invalid explicit map. Analytical reference declarations
and construct-only target lists use the same resolution rules at both boundaries.
Rows without a per-target map retain their existing acceptance behavior; removing
the legacy no-map 5% fallback is separately tracked by QUA-1252.

Manifest-declared pricing blocks
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Ordinary pricing manifests may declare ``expected_outcome: honest_block``
together with ``expected_blocker_ids`` and an ``honest_block_contract``. The
runtime turns that data into a certified blocker packet before task-specific
market resolution, payoff construction, or builder invocation; it does not
add a product-id branch. The batch runner may already have constructed its
shared default market. The contract records a reason, missing capabilities,
repair action, and optional follow-on issue. A declaration without concrete
blocker ids is not enough to skip construction. Retained legacy rows
additionally require ``task_disposition: expected_honest_block``, a
disposition reason, and a complete repair contract before selection admits
them. Hold and rewrite dispositions remain non-executable.

Resolved limitation ids are capability history, not valid task blockers. The
legacy T03, T83, and T85 rows therefore use explicit current dispositions
instead of ``blocked_by: L1/L2/L9``. T03 is a ``research_hold`` until a
reproducible trinomial-lattice experiment authors its market, model, grid,
metric, and tolerance. T83 is a ``proof_hold`` until a bond, settlement,
discount curve, KRD bucket grid, bump/interpolation policy, and tolerance are
authored. T85 is a ``rewrite_candidate`` until bond cashflows, settlement,
clean/dirty price basis, accrued-interest treatment, and yield conventions are
specified. Their ``missing_inputs`` fields are audit data; none of these
dispositions may cross the executable task-selection boundary. Specialized
default task collections must also omit governed holds; the analytical pricing
stress set excludes T83 for this reason.

The weighted nth-to-default extension task P006 previously used this honest-
block boundary while QUA-1237 owned the missing contract. It now carries
explicit comparison target contracts: the analytical/copula target binds
``nth_to_default_probability`` and exchangeable ranked exposure, while the
Monte Carlo target binds ``GaussianCopula`` and identity-preserving sampled
ranked exposure. Both publish native ``price`` and ``spread_cs01`` outputs.
``cross_validate.output_tolerances_pct`` requests the named sensitivity from
each artifact, retains it in the per-method task result, and makes disagreement
part of the comparison verdict. This prevents a single helper-backed artifact
from being reported as both methods and makes both binding and risk evidence
part of execution proof. The same explicit target-binding rule remains in
force for homogeneous relatives T50 and E26.

P006's ingress is also contract-first. ``TASKS_EXTENSION.yaml`` authors every
admitted economic and model coordinate, including currency, notional, rank,
ordered names and weights, maturity tenor, representative spread, common
recovery, Gaussian scalar equicorrelation, ACT/360, deterministic discounting,
terminal protection-only settlement, no premium leg, and the +1 bp risk bump.
The runtime constructs the typed nth-to-default semantic contract directly
from that mapping; rendered prose is only an audit mirror. Manifest and
semantic validation reject missing terms, heterogeneous name curves or
recoveries, correlation matrices, non-Gaussian dependence, premium legs, and
non-terminal settlement before a build attempt. The market scenario still
selects ``usd_ois`` and ``usd_ig``, but the authored spread intentionally
supersedes ``usd_ig`` for P006 marginal hazard. Both comparison lanes declare
path-dependent observation because default order and triggering-name identity
remain stateful even though the protection cashflow settles at maturity.

Comparison target contracts
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A comparison target name such as ``qe_heston``, ``antithetic_mc``, or
``spread_fft_2d`` is a label, not proof of what executed. Comparison tasks can
therefore declare ``cross_validate.target_contracts``. Each entry resolves to
an immutable ``ComparisonTargetContract`` carrying:

- the target id and canonical method family
- optional route, route-family, backend-binding, and validation-bundle ids
- method-variant parameters and target-specific spec overrides
- expected payoff, exercise, model, observation, and additional semantic axes
- an optional explicit equivalence group for targets that are intentionally
  represented by the same executable artifact

The manifest declaration is fail-closed. Unknown methods, malformed entries,
unused declarations, duplicate target ids, and duplicate non-empty contract ids
are task-contract errors. An explicit target-contract set must cover every
resolved target and every canonical method family in ``construct``. A
comparison harness may resolve at most one reference, and an explicit reference
target must name one of the resolved targets. Sparse legacy rows still receive a typed
fallback, but that fallback records ``explicit=false`` and
``resolution_source=legacy_target_inference`` rather than pretending that an
inferred target has exact route or variant authority.

An explicit one-target row is still a target-contract task even though no
two-price tolerance comparison is possible. The runtime carries that target's
full contract into construction and applies artifact coherence before the row
can pass. This is useful for a bounded validation claim such as a puttable
bond's holder-exercise and straight-bond lower-bound checks, but it must not be
described as an independent cross-method comparison.

The requested contract follows one target through harness planning,
platform-request compilation, and builder request metadata. Build results keep
that request in ``requested_comparison_target_contract`` and separately retain
the contract evidenced by the returned artifact in
``comparison_target_contract``. The executor also records method, route, route
family, backend binding, validation bundle, semantic axes, module, class, file,
and source identity. Cached reuse is subject to the same evidence contract as
fresh generation: an old class is not restamped with the current request.
Standard and thorough cached comparison builds re-execute a required validation
bundle before returning the class. Fast validation does not claim that evidence
and therefore cannot make a target requiring a bundle coherent.

If a cached adapter has no compatible declaration for the requested target,
the executor bypasses it and deterministically rematerializes the checked
binding into an isolated run artifact under
``task_runs/comparison_target_artifacts/``. It does not overwrite or promote
the admitted adapter. The request remains a request; only the declaration on
the rematerialized artifact can become comparison evidence. This fallback is
for exact checked bindings, not permission to add a task- or product-shaped
helper.

``comparison_binding_evidence_source`` and
``validation_binding_evidence_source`` state where the evidence came from.
Fresh compiler-bound generation, a cached artifact declaration, and the
deterministic proof artifact declaration are different authorities. Likewise,
``executed_validation_bundle`` means the bundle ran, while
``declared_proof_bundle_not_executed`` is only a proof-row label and must not be
reported as executed validation. If a target requires a validation bundle, any
source other than ``executed_validation_bundle`` fails semantic coherence even
when the selected bundle id matches.

Cross-validation applies semantic artifact coherence before constructing or
pricing the comparison payoffs. A successful build fails with
``semantic_artifact_mismatch`` when its actual method, route, binding,
validation bundle, or semantic axes contradict the target contract. Direct
variant/spec coordinates must reach the instantiated spec with the exact value.
A behavioral variant that is not a spec field requires a compatible
``__trellis_comparison_bindings__`` class declaration. Fresh, cached, and
deterministic proof artifacts use the same full-contract shape::

   __trellis_comparison_bindings__ = {
       "qe_heston": {"target_contract": comparison_contract_payload}
   }

Flat method/variant snippets are not sufficient artifact evidence. Reusing one
class across heterogeneous targets also fails unless either:

- every target declares the same non-empty equivalence group and has identical
  target-name-independent execution semantics; or
- the class declares compatible per-target bindings and the runtime verifies
  that the target-specific spec overrides reached the executable payoff.

Only coherent targets proceed to numerical tolerance or directional-relation
checks. Identical prices from one unbound artifact are therefore not a green
comparison. A declared reference that did not produce a price yields
``insufficient_results`` even when two non-reference targets priced
successfully. This gate identifies missing method-specific composition or
numerical primitives without creating a product helper to conceal the gap.

Stage-aware builder retrieval also preserves the compiled generation route.
Every live refresh scopes shared knowledge by pricing method, exact route id,
and declared route families before replacing the trace summary. A retry may
therefore refresh relevant evidence, but it cannot silently broaden a compiled
``analytical_black76`` request into an unrelated exact-helper hint from another
analytical route.

Current composition rules:

- identity inference treats product names such as ``autocallable``,
  ``autocall``, ``phoenix``, and ``snowball`` as stronger than barrier-trait
  words. A terminal protection or autocall barrier is a trait of an
  autocallable, not evidence that the product should be narrowed to
  ``barrier_option``.
- ordinary barrier-option requests add the ``single_barrier`` payoff trait
  unless they explicitly name lower-and-upper or double-barrier structure. The
  PDE lane prefers ``price_single_barrier_option_pde_result`` and the Monte
  Carlo lane prefers ``price_single_barrier_option_monte_carlo_result`` from
  ``trellis.models.single_barrier_option`` for zero-rebate single-barrier
  comparison targets.
- double-barrier requests add the ``double_barrier`` payoff trait. The PDE lane
  prefers ``trellis.models.double_barrier_option``'s
  ``price_double_barrier_option_pde_result`` and records the lower-level
  ``resolve_double_barrier_inputs``, ``Grid``, ``BlackScholesOperator``,
  ``theta_method_1d``, and ``terminal_double_barrier_payoff`` obligations. The
  Monte Carlo lane prefers ``price_double_barrier_option_monte_carlo_result``
  and records the ``GBM``, ``MonteCarloEngine``, and
  ``double_barrier_state_payoff`` path-monitor obligations.
- stochastic-volatility PDE requests with ``stochastic_vol`` traits can select
  the ``heston_adi_2d`` route. That route is still a ``pde_solver`` family
  route; the route id only supplies the Heston-specific ADI evidence signature
  and model-parameter binding contract.
- resolver primitives with role ``market_binding`` may satisfy deterministic
  market-access review checks. Generated code can call the resolver instead of
  duplicating every ``market_state`` lookup inline, as long as it uses the
  selected primitive surface.
- single-underlier autocallable MC proof routes select
  ``trellis.models.autocallable.price_autocallable_monte_carlo_result`` as the
  checked event contract. The pseudo target calls it with
  ``sampling="pseudo"``; the QMC target calls it with ``sampling="sobol"``.
  Sobol is therefore a QMC comparison-target obligation, not a base
  autocallable MC primitive.
- deterministic API guardrails reject known near-misses before runtime, such
  as ``GBM(spot=...)`` and importing ``SobolNormals``. Use ``GBM(mu=...,
  sigma=...)`` and pass the initial spot to simulation/path construction; use
  the function ``sobol_normals`` from ``trellis.models.monte_carlo`` or
  ``trellis.models.qmc``.

The non-integration pytest surface is also grouped into explicit reviewable
strata:

- ``crossval`` for independent-library cross-checks
- ``verification`` for numerical or analytical reference tests
- ``task_challenge`` for proof-style task challenge regressions under
  ``tests/test_tasks/``
- ``global_workflow`` for user-facing workflow tests that span modules
- ``legacy_compat`` for deprecated or compatibility-only behavior
- ``freshness`` for release-gate freshness contracts such as cassette age
  validation

The stale-test hygiene layer now sits alongside those strata rather than
replacing them. Use ``scripts/test_hygiene.py`` to inventory `skip`, `xfail`,
`importorskip`, and ``legacy_compat`` usage with approximate git-age buckets:

- ``quarantine`` for fresh markers
- ``stale`` for markers that have lingered for at least 30 days
- ``ancient`` for markers that are 90 days or older

Pytest collection also now rejects ancient ``xfail`` markers that do not carry
a linked ticket id such as ``QUA-123`` or ``CR-10``. That guard is
intentionally narrow: it keeps unticketed xfails visible without turning every
skip into a hard failure.

Operational Scripts
-------------------

The repo ships a small task-operations toolchain:

- ``scripts/run_tasks.py``: run a contiguous task block or all pending pricing tasks, optionally filtered by corpus
- ``scripts/render_task_batch_report.py``: turn one ``task_results_*.json`` tranche into a portable Markdown/JSON scorecard for GitHub summaries or artifact upload
- ``scripts/rerun_ids.py``: re-run specific task ids
- ``scripts/benchmark_tasks.py``: benchmark cached generated payoffs without rebuilding
- ``scripts/run_task_learning_benchmark.py``: run repeated non-canary passes at a fixed revision and emit a learning scorecard
- ``scripts/run_financepy_benchmark.py``: run the FinancePy parity corpus with timestamped run-history persistence
- ``scripts/run_negative_benchmark.py``: run the clarification / honest-block corpus with timestamped run-history persistence
- ``scripts/run_benchmark_history_scorecard.py``: build a repeated-run scorecard from append-only FinancePy or negative benchmark history
- ``scripts/remediate.py``: analyze actionable failures from the latest canonical task-run surface by default, inspect root-level ``task_results_*.json`` tranches with ``--source tranches``, or bound the scan to explicit result files with ``--results`` / ``--task-id`` / ``--skip-platform-traces``
- ``scripts/evaluate_shared_memory.py``: compare two task-result tranches and render a shared-memory improvement report
- ``scripts/should_run_canary.py``: decide whether current local changes justify the focused core canary gate
- ``scripts/test_hygiene.py``: report stale skip/xfail/quarantine markers for local test-hygiene triage

``run_task(...)`` defaults to ``recovery_mode="strict"`` for production-like
callers.  Task-operation scripts default to ``assisted`` and expose
``--recovery-mode strict|assisted|remediation``.  In assisted/remediation mode,
a failed target may receive one bounded intra-run retry with an ephemeral
``KnowledgePatchCandidate`` overlay derived from failure/reflection evidence
and deterministic contract evidence.  The candidate can carry structured
callable-signature records, required primitive obligations, and comparison
contract metadata; the prompt overlay is only the rendered form of that bounded
evidence.  The runtime scores ``contract_completeness`` before retrying.  A
candidate with only prose guidance is persisted as a skipped recovery attempt
with explicit ``skip_reasons`` and does not call the builder again.  The overlay
is not canonical cookbook knowledge and cannot promote itself.  It is persisted
as ``recovery_attempts`` / ``intra_run_learning`` evidence so diagnostics can
distinguish recovered candidate-knowledge retries, skipped candidates, and
ordinary build retries.

Assisted retries also persist a retry-attribution record.  The runtime records
whether the candidate was retryable, whether structured contract evidence was
present, whether deterministic retry inputs changed, which fields changed, and
whether the retry changed the observed result.  A retry is counted as
``contract_evidence_consumed`` only when the candidate's structured obligations
are carried into changed build inputs; this prevents task scorecards from
treating a retry attempt itself as evidence that learning helped.

The overlay is not only prompt text.  ``build_with_knowledge(...)`` forwards
retry overlays into ``build_payoff(...)`` and ``compile_build_request(...)``.
The compiler consumes available required-primitive and callable-signature
obligations into ``GenerationPlan`` module, symbol, reusable-primitive, and
helper-ref fields before validation contracts and route-binding authority are
computed.  The compiled request records
``intra_run_learning_overlay_consumption`` with candidate ids, target ids,
obligation kinds, applied inputs, and unapplied obligations.

Sparse proof rows may also bind directly to deterministic task-runtime
targets when the reusable library primitive already exists and code generation
would only create adapter noise.  The counterparty CVA proof rows use this path
for ``T52`` and ``T54``: ``T52`` compares the bounded IRS exposure-CVA helper
against its flat-hazard expected-exposure approximation, while ``T54`` declares
``independent_cva`` as the reference target and checks ``correlated_cva`` with
a directional ``>=`` relation.  Directional comparisons should be represented
with ``cross_validate.reference_target`` plus per-target ``relations`` rather
than forced through the median/equality harness.

The same deterministic-proof pattern applies to ``T55``.  The credit-index
option row binds ``black_on_spread`` and ``mc_credit_index`` to
``trellis.models.credit_index_option`` over a shared
``CreditIndexOptionSpec``.  Keep future spread-option tasks on that explicit
contract surface instead of asking generated adapters to infer spread forward,
spread volatility, annuity, and loss-convention fields from a sparse title.

``T59`` and ``T60`` use the same sparse-proof boundary.  ``T59`` binds
``dupire_pde`` and ``local_vol_mc`` to ``trellis.models.local_vol_option`` over
one ``LocalVolVanillaOptionSpec``.  ``T60`` executes the ``heston_mc`` target
through the checked Heston Monte Carlo helper but keeps ``slv_mc`` as a
certified honest block unless the task supplies an explicit leverage-function
contract.  The SLV/LSV blocker is expected evidence, not an actionable adapter
failure.

The repo root ``Makefile`` now exposes the explicit gate entrypoints:

- ``make gate-task-manifests`` for fail-closed task-contract validation
- ``make gate-pr`` for PR-ready validation
- ``make gate-canary`` for the focused live canary subset
- ``make gate-release`` for the broader replay/drift/freshness release gate

``make gate-pr`` now skips the slow proof/reference layers
(``tests/test_crossval/``, ``tests/test_verification/``, ``tests/test_tasks/``,
and cassette freshness) and keeps those in ``make gate-release`` instead. The
intent is to keep ordinary merge validation centered on core correctness while
still preserving the broader numerical/reference evidence before releases.
It includes ``gate-task-manifests`` so structural task-manifest regressions fail
the local and CI gates before ordinary task commands run.

GitHub Actions now runs that same PR surface as deterministic shards generated
by ``scripts/pr_gate_shard.py`` plus a separate tier-2 contract job, so PR wall
clock is no longer pinned to one serial pytest command.

For ad hoc monitoring, ``.github/workflows/task-batch-report.yml`` exposes a
manual ``workflow_dispatch`` runner for the pricing-task surface. It supports
three selection modes:

- ``ids`` for explicit task ids such as ``F001 P004 P006``
- ``range`` for one contiguous id block such as ``F001`` through ``F015``
- ``all`` for the full manifest surface after any status/corpus filter

The workflow also accepts optional corpus filters, ``pending`` versus ``all``
status selection, validation profile, reuse versus fresh-build controls, an
explicit generation policy, and the knowledge-light profile. Freshness and
generation are independent: ``fresh_build`` isolates the artifact path, while
``builder_synthesis_required`` proves that the builder produced model-generated
source. The GitHub Actions default model is
``openai/gpt-4.1`` because GitHub Models expects catalog model IDs such as
``openai/gpt-4.1`` rather than direct OpenAI API model names such as
``gpt-5.4-mini``. Each manual run emits:

- raw batch results JSON
- the deterministic summary JSON from ``summarize_task_results(...)``
- a portable Markdown plus JSON task-batch report
- a compact Markdown summary appended to the GitHub Actions run summary

The workflow is also explicitly gated on ``github.triggering_actor`` so only
the allowed GitHub login can dispatch or re-run it. That is a spend-control
guard for token-backed task batches; keep the allowed actor in the workflow
file aligned with the repository owner. The job itself now runs inside the
``paid-task-batch`` environment with ``deployment: false`` so the batch still
uses environment protection rules without creating a deployment record.

The hosted workflow is wired to GitHub Models, not the direct OpenAI API. It
uses the Actions ``GITHUB_TOKEN`` as ``OPENAI_API_KEY``, sets
``OPENAI_BASE_URL=https://models.github.ai/inference``, and grants only
``models: read`` plus ``contents: read`` permissions. Keep yourself as the
required reviewer for the ``paid-task-batch`` environment so the job is still
withheld until you approve it. Local runs can continue to use the direct
OpenAI API by leaving ``OPENAI_BASE_URL`` unset and providing a normal
``OPENAI_API_KEY``.

The uploaded report artifact is the right first monitoring surface because it
keeps the repo free of ad hoc benchmark noise while still leaving one durable
Markdown table per triggered run. If you later want Trellis GitHub Pages to
show the latest scorecard, publish that generated Markdown as a second step
instead of checking every manual run into ``docs/benchmarks/``.

Use ``scripts/should_run_canary.py`` before paying for the live canary subset.
The helper reads local changed files from git status by default and recommends
the focused ``core`` canary subset when runtime, pricing, task-manifest, or
canary-runner surfaces move.

The release gate keeps its canary evidence deterministic by replaying the
committed full-task cassettes and then calling ``--check-drift``. That drift
step still depends on a latest available decision checkpoint for the replayed
task, so the runner will explicitly report when no checkpoint exists yet and
the drift probe was skipped.

Decision checkpoints are now binding-first at the generation boundary. Fresh
artifacts emit a ``binding`` stage plus binding validation identity, while
legacy route-era checkpoint YAML is normalized on load so drift comparison can
still compare old and new runs without treating the stage rename itself as a
meaningful divergence.

For curated canaries specifically, ``scripts/run_canary.py`` now executes the
live task entry plus any richer canary-only fields from ``CANARY_TASKS.yaml``.
That lets sparse manifest rows keep their normal task-inventory shape while
the curated regression surface still carries the fuller descriptions or market
blocks needed to exercise canonical comparison cases honestly.

The same runner now also has full-task replay modes for diagnosis-heavy
canaries.  Cassette-backed replay is for canaries that still require recorded
LLM calls:

- record with
  ``PYTHONHASHSEED=0 python3 scripts/record_cassettes.py --task <task-id>``
- replay with
  ``PYTHONHASHSEED=0 python3 scripts/run_canary.py --task <task-id> --replay``
- full-task canary cassettes live under ``cassettes/full_task/``

The hash seed matters because the replay contract hashes the full prompt text.
Use ``PYTHONHASHSEED=0`` for both recording and replay so prompt surfaces that
still depend on iteration order stay stable across processes.
Run these commands with the repo-standard miniforge interpreter; if your shell
``python3`` resolves elsewhere, invoke the configured interpreter path from
``AGENTS.md`` directly.

Canaries whose manifest entry sets
``replay_mode: deterministic_exact_binding`` use a different zero-token replay
lane.  The runner executes the real ``run_task(...)`` surface under the
``deterministic_replay`` execution policy and the offline-local LLM guard. The
post-build policy suppresses reflection and consolidation before either stage
can call a model, while the guard remains a hard backstop for every other live
LLM path. The task must either complete through deterministic exact bindings or,
for an explicitly curated semantic-guard canary, fail in the one exact
``expected_failure_bucket`` declared by the canary. The latter keeps the raw
pricing ``success=false`` and records ``canary_passed_expectation=true`` only
when the bucket matches; an unexpected success or a different failure still
fails the canary. No cassette calls are consumed, so prompt-hash drift in old
recordings cannot block the replay.

Unlike the older tier-2 pipeline cassettes, the full-task canary path replays
the real ``run_task(...)`` surface. That means the replay still exercises the
runtime contract, comparison harness, task-run persistence, and diagnosis
packet/dossier writes, but it does not spend live model tokens.

Full-task canary replay remains strict about prompt hashes, call ordering, and
unexpected additional LLM calls. The canary runner does tolerate skipped or
unconsumed ``critic`` and ``unscoped`` calls, because those are optional
post-build review or learning stages that can be skipped between deterministic
method targets or after the runtime path has completed. Skipped or unconsumed
planning, binding, or generation calls still make the replay stale and fail the
run.

Full-task cassette sessions also keep the knowledge store read-only during
record and replay. Cassette replay is model-ineligible under the post-build
policy, so it skips reflection and consolidation rather than consuming optional
recorded calls. A cassette-record or live run may use those stages only when
the caller explicitly selects ``assisted`` or ``remediation``; that opt-in may
review a reused artifact as well as a freshly generated one. Read-only
knowledge storage still prevents recording runs from mutating later retrieval
inputs through lessons, cookbook candidates, or promotion candidates.

Every FinancePy benchmark run now also writes append-only timestamped records
under ``task_runs/financepy_benchmarks/`` with explicit ``run_started_at`` and
``run_completed_at`` fields so repeated reruns can be compared across code,
knowledge, and campaign revisions. The runner also emits a repeated-run
scorecard from the matching append-only history slice.

Those benchmark runs now keep any per-task run/diagnosis packets under an
isolated local store at ``task_runs/financepy_benchmarks/task_run_records/``
instead of rewriting the repo-wide canonical ``task_runs/latest`` surface.

Those repeated-run scorecards now include an ``agent_cycle`` block derived from
the same product-facing cycle surface returned by task results. The aggregate
tracks cycle-report availability, pass/fail/incomplete counts, stage trigger
rates, model-validator execution/skips/failures, blocker-bucket totals, and
residual limitation/risk counts. Use that block to monitor the
quant/critic/arbiter/model-validator loop; raw trace prose is not the stable
monitoring API.

Negative-task benchmark runs do the same under
``task_runs/negative_benchmarks/`` so clarification and honest-block behavior
can be tracked across repeated library and knowledge updates, again with a
scorecard generated from append-only history. Their per-task run packets now
live under ``task_runs/negative_benchmarks/task_run_records/`` for the same
reason.

Every canary batch now also writes a dedicated aggregate telemetry record under
``task_runs/canary_batches/``:

- ``task_runs/canary_batches/history/<batch_id>.json`` keeps the immutable
  per-batch history
- ``task_runs/canary_batches/latest/<scope>.json`` keeps the latest batch for a
  stable comparison scope such as ``live__full_curated__standard__default``

Canary batch summaries now also persist the repo revision and normalized
knowledge revision so replay and live batches can be compared against the
library/knowledge state that produced them.

Those records sit on top of the existing per-task run history. They do not
replace ``task_runs/history/``; instead they provide the trustworthy canary
view that raw task runs could not guarantee on their own.

Each batch record carries:

- explicit lineage for ``live`` versus ``cassette_replay`` execution
- whether the batch is benchmark-eligible
- the selection scope (full curated set, subset, or single task)
- aggregate pass/fail, elapsed-time, token, and attempt metrics
- per-canary entries with links back to the underlying task-run and diagnosis
  artifacts

For maintenance tooling, the deterministic loaders live in
``trellis.agent.task_run_store``:

- ``load_canary_batch_records()``
- ``load_canary_task_history()``

Use those loaders, not ad hoc scans over ``task_runs/history/``, when you want
to compare canary latency, token, or attempt trends over time. The batch store
excludes ordinary ad hoc task runs by construction and can filter replay-backed
history out of the benchmark view. Root-level pytest runs are also marked as
synthetic so they do not become accidental benchmark baselines, and synthetic
pytest batches no longer rewrite the stable ``task_runs/canary_batches/latest``
comparison files.

To compare against the ``2026-04-09`` full curated rerun baseline, treat that
date's documented ``14/14`` pass as the historical anchor and compare fresh
batch records that match the same live scope:

- ``execution_mode=live``
- ``batch_scope=full_curated``
- ``validation=standard``
- ``knowledge_profile=default``

Fresh partial-task reruns are still useful for diagnosis, but they should not
be described as replacements for the full curated baseline.

Evals And Stress Tasks
----------------------

``trellis.agent.evals`` provides deterministic graders around the build loop:

- generation-plan grading
- generated-import and semantic validation grading
- task-result classification and summarization
- stress-task preflight checks against the manifest in ``tests/evals/stress_tasks.yaml``
- baseline-versus-candidate comparison reports for shared-memory analysis

This is the main developer-facing evidence loop for changes to routing,
knowledge retrieval, or generation guardrails.

For the focused simple-derivative tranche, use
``scripts/run_knowledge_light_proving.py``. That harness keeps the
compiler-first, knowledge-light prompt surface but now emits a more explicit
reliability summary alongside the ordinary correctness outcomes:

- ``first_pass`` for task-level first-attempt success
- ``attempts_to_success`` for successful-task attempt counts
- ``retry_taxonomy`` for recovered successes bucketed by the triggering stage

The retry taxonomy is derived from the recorded platform trace events rather
than free-form closeout text, so a proving rerun can answer "what recovered?"
and "which stage missed first?" from the stored artifact alone.

For comparison tasks, ``attempts_to_success`` is normalized by the slowest
successful method leg, not by summing all nested attempts. Two methods that
both succeed on their first method-local attempt still count as a first-pass
task-level success.

The proving harness depends on the same ``ProductIR`` retrieval bridge as the
ordinary build loop. That bridge now carries market-data-derived retrieval
features plus a small set of IR-derived semantic text markers into lesson
selection. The intent is narrow: once a lesson is already broadly relevant by
method and feature overlap, the rerank can surface the lane-specific lesson
that actually matches the current analytical or helper-bound contract instead
of stopping at a more generic lesson from the same method family.

For broader short-term learning evidence, use
``scripts/run_task_learning_benchmark.py``. That runner selects a non-canary
cohort from the active pricing-task manifests and executes repeated passes at the same git
revision. The benchmark is asking a narrower question than a canary or stress
gate:

- do later passes fail less often?
- do first-pass success and attempts-to-success improve?
- do elapsed time and token usage fall?
- do those improvements line up with reused knowledge signals?

The runner defaults to ``fresh_build=True`` and
``generation_policy=builder_synthesis_required``. Both controls are necessary
for this benchmark. Reusing admitted adapters would swamp the signal, while a
fresh deterministic materialization would prove only compiler replay, not that
the builder navigated Trellis knowledge and composed source. Reuse mode still
exists for warm-path operational data, but it is incompatible with the
synthesis-required policy.

Each pass writes:

- a raw task-result file under ``task_runs/learning_benchmarks/raw/``
- a pass summary JSON beside that raw file
- a Markdown plus JSON scorecard under ``task_runs/learning_benchmarks/reports/``
- an isolated per-pass task-run ledger under
  ``task_runs/learning_benchmarks/task_run_records/``

The scorecard reports:

- success and failure counts
- task-level ``first_pass``
- ``attempts_to_success``
- ``retry_taxonomy``
- elapsed-time totals
- token-usage totals
- shared-knowledge reuse signals
- attribution buckets separating knowledge-assisted improvements from residual
  knowledge gaps, implementation gaps, and market/provider noise
- retry-learning attribution that separates genuine retry-learned recovery
  from first-pass deterministic reuse

Use it like this:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_task_learning_benchmark.py --limit 10 --passes 2

If you want to inspect the selected cohort first:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_task_learning_benchmark.py --list-tasks --limit 10

To prove the bounded intra-run retry path itself without live model calls, use
the seeded local fixture:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_task_learning_benchmark.py \
     --seeded-retry-fixture --passes 1 --knowledge-light \
     --report-name seeded_retry_learning

That fixture bypasses manifest selection and uses a local fake builder. The
first attempt fails on a checked callable signature, then the assisted retry
must consume structured contract evidence and recover. Its scorecard should
show a retry-learned recovery, not only a first-pass deterministic route reuse.

Task-run artifacts now preserve analytical trace paths alongside the existing
platform traces. When a build loop emits an analytical route, the stored task
record keeps both the JSON trace and the rendered Markdown path, including
reused or cached analytical routes that short-circuit before code generation,
so replay, diagnosis, and benchmark tooling can inspect the same build history
without rerunning the build.

Every task run also writes a canonical diagnosis packet and Markdown dossier
under ``task_runs/diagnostics/``. The packet is the structured source of truth
for run diagnosis; the dossier is the human-facing view that opens first when
you need to understand a failure or confirm a success. The batch runner now
surfaces those packet paths directly on the task result so you do not have to
reconstruct them from traces or summary files.

Task-result rows also mirror the diagnosis packet's compact outcome fields:
``failure_bucket``, ``diagnosis_headline``, ``diagnosis_decision_stage``, and
``diagnosis_next_action``. The older ``task_diagnosis_*`` path/status fields
remain for compatibility, but remediation and batch summaries should prefer
the canonical aliases when they are present. ``scripts/remediate.py
--analyze-only`` uses those structured buckets before raw text heuristics, so
proof-task failures stay grouped as ``blocked``,
``comparator_build_failure``, or ``comparison_insufficient_results`` instead
of collapsing into a generic validation-failure bucket.

Sparse legacy proof rows can also carry a deterministic task-runtime contract
bridge before generation. The bridge is intentionally small and auditable:
``T25``, ``T26``, ``T31``, and ``T32`` default to a European SPX call
semantic contract for Monte Carlo numerical-method proof work. ``T25`` and
``T26`` lower the European terminal claim to
``price_single_state_terminal_claim_monte_carlo_result(...)`` plus an explicit
``terminal_intrinsic_from_resolved(...)`` callback. Their generated targets
bind Euler, Milstein, exact, log-Euler, antithetic, and control-variate choices
at the adapter boundary; control-variate targets also provide the
dividend-adjusted expected terminal spot. The product-level vanilla Monte
Carlo wrapper is not admitted target evidence, and strict offline replay uses
no LLM generation or recovery. ``T14`` uses an
American SPX put contract for the PDE/tree/LSM comparison. Its ``lsm_mc`` target
must compose the admitted single-state market resolver, GBM process, Monte Carlo
engine, intrinsic payoff primitive, and Longstaff-Schwartz exercise control.
The compatibility American LSM helper is excluded from generated target
evidence, so the task tests the agent's composition rather than product-helper
delegation. Its ``crr_tree`` and ``high_step_tree_2000`` targets follow the same
rule: generated code composes the neutral diffusion resolver with
``equity_tree``, ``with_control``, ``compile_lattice_recipe``, ``build_lattice``,
and ``price_on_lattice``. Bermudan variants map contract dates to exercise
steps before attaching control. The product-level tree helper remains a
compatibility/reference surface and is not admitted route evidence. ``F002``,
``T94``, and ``T108`` apply the same artifact-coherence rule to FX vanilla
pricing. Analytical targets must resolve the FX contract and call the raw
Garman-Kohlhagen kernel; Monte Carlo targets must construct GBM, the generic
Monte Carlo engine, and a terminal-only payoff explicitly. Product-level FX
vanilla wrappers cannot count as method evidence. ``fx_vanilla_gk_outputs``
remains independent benchmark-reporting evidence for native FinancePy Greeks,
not route pricing authority. Both legacy rows declare nondegenerate payoff
terms and select the shared ``flat_fx_gk`` scenario; ``T94`` additionally
keeps its explicit named-market and model-parameter bridge assertions. ``P003``
and legacy ``T109`` apply the same artifact-coherence
rule to FX single-barrier comparison: the analytical target resolves the FX
market contract and calls the scalar barrier kernel, while the Monte Carlo
target constructs GBM simulation plus an explicit reduced-state barrier
monitor and terminal payoff. Neither target may count a product-level FX
barrier wrapper as method evidence. The wrappers remain available to ordinary
callers as compatibility/reference APIs, and cookbook promotion remains owned
by quant/model-validator evidence rather than the route lowering. Legacy
``T109`` declares the nondegenerate FX barrier terms and market scenario in its
task manifest, so generic task-contract materialization supplies both targets
without a task-id-specific runtime patch. The modern ``P003`` contract is
stricter: it explicitly fixes zero rebate, daily discrete monitoring at 252
observations per year, 252 Monte Carlo steps, 120,000 paths, and seed 42.
Manifest validation rejects missing or changed controls, the generated schema
preserves them, and runtime simulation identity records the authored seed.
Trellis must not reinterpret this row as a continuous-monitoring request.
``T15``
uses a bounded CEV European call contract for the CEVOperator PDE versus CEV
tree comparison and binds ``cev_pde`` / ``cev_tree`` to deterministic local
proof adapters. The PDE adapter must consume CEV parameters through
``CEVOperator``; it should not silently reuse a Black-vol vanilla PDE helper
just because the payoff is also European vanilla. Its validation bundle is
``*:cev_option`` and intentionally skips Black-vol-surface sensitivity checks,
because CEV proof routes use explicit CEV model parameters rather than a Black
vol surface as the live model driver. ``T27`` defaults to an American SPX put
contract for the LSM basis comparison and binds the comparison target ids
``polynomial``, ``laguerre``,
``hermite``, ``chebyshev``, and ``high_step_tree_2000`` to deterministic local
proof adapters that compose the public Longstaff-Schwartz basis primitives and
CRR tree reference. They are task-runner proof contracts, not promoted
cookbooks or public pricing APIs. ``T18`` does not get a synthetic rate payoff;
it is certified as an expected honest block because the legacy row names a
log-space PDE transform for rate instruments without specifying the rate
payoff, schedule, strike/coupon terms, or settlement rule. Those bridge
decisions are task-runner contracts, not general natural-language parser
behavior.

Legacy ``T02``, ``T17``, and ``T89`` are executable only through the named
``usd_fixed_coupon_callable_bond_5pct_2025_2035_v1`` proof fixture and
``usd_callable_fixed_5pct_proof`` market scenario. Manifest loading hydrates
the complete economic contract before provenance is recorded; the fixture
schema version and digest are part of the legacy fingerprint, so changing the
shared fixture invalidates the checked debt baseline. Runtime construction
re-anchors the scenario curve, ``as_of``, and settlement date together, binds
the full callable-bond spec, carries the exact tree/PDE controls into generated
targets, and records per-target acceptance. The product-specific validator
rejects altered fields, missing units, changed references, or relaxed controls
as ``legacy.callable_bond_invalid_contract``.

``T89`` retains holder-PV price reporting in USD and declares its required
``effective_duration`` output separately in ``cross_validate.analytics_contract``.
The two pricing targets explicitly share the same Hull-White execution identity;
their analytics are ``OASDuration(None, 25bp)`` and ``Duration(25bp)``, not different
pricing models. The internal task-analytics bridge executes those public
measures over the bound payoff and validates finite non-boolean values, years,
successful status, the current-price denominator, the 25 bp shock and resolved
finite-difference provenance before extracting scalars. Per-output units and
provenance survive in ``output_metadata`` and target ``output_acceptance``.
The bridge checks the producer's execution metadata before adding the task's
denominator definition, risk coordinate and reference role. The OAS lane
requires its own measure identity, a numeric zero spread and a null market
price. Returning a bare number or the reference measure's output fails even
when the duration agrees. The report reader repeats these checks.
The built-in T89 price adapter evaluates the bound payoff and reports the
finite positive scalar under the admitted fixture's USD holder-PV terms.
It preserves and validates any metadata already attached to that price.
An injected ``price_fn`` must supply its own evidence. The runtime passes
the tagged anchor to both the measure and report validators, then records
its evidence under ``output_metadata[target]["price"]``.
Existing ``output_tolerances_pct`` performs the relative-duration comparison.
Missing, failed, non-finite, misunitized, or mismatched duration fails the task
even when both holder prices agree; no external oracle is claimed.
Direct ``run_task`` calls recognize the reserved, whitespace-normalized ``T89``
ID independently of mutable corpus/manifest labels and validate its exact
contract before deriving descriptions, semantics or comparison targets.
The runner uses the same normalized proof identity for validation, routing
and persistence. If the supplied ID, corpus or manifest differs, the result
retains the original labels under ``supplied_task_provenance``.
Malformed requests produce a persisted failure with zero attempts before
market construction. Contradictory task kinds cannot redirect T89 through
the early FpML dispatcher. Ordinary FpML requests retain their existing behavior.

``T09`` follows the same fail-closed boundary for a different reason. Its title
requests a step-up issuer-callable bond but the retained row does not author
the dated coupon rates or effective dates, and the checked callable-bond
cashflow routes accept only one scalar fixed coupon. The runtime therefore
emits the exact ``variable_coupon_schedule`` capability blocker with zero
builder attempts. The callable-bond title bootstrap is disabled for declared
honest blocks so it cannot replace the missing schedule with a flat 5% coupon.
``QUA-1251`` owns the reusable variable-coupon cashflow support and the future
T09 pricing contract.

For weighted scalar observations, agents now have a compact API-map entry named
``scheduled_observation_composition``. The required construction order is:

#. declare a ``WeightedObservationContract`` with explicit times and weights
#. choose a scalar-state process and a uniform grid that represents every
   contractual time exactly and distinctly
#. define derivative-specific settlement logic in the generated adapter
#. pass ``weighted_observation_payoff(...)`` to ``MonteCarloEngine`` with
   ``return_paths=False``
#. apply the task's discounting and market-binding conventions explicitly

The contract permits a time-zero observation and signed weights, but it never
normalizes weights or supplies strike, direction, notional, payoff branching,
or discounting. ``weighted_observation_sum(...)`` provides a direct path-array
check against the reduced-state result. Off-grid/aliased times, vector state,
non-finite path values, and malformed settlement output are deterministic
composition failures. They must not trigger a generated product helper.

This is reusable construction infrastructure only. Existing product routes and
compatibility wrappers remain unchanged until a separate migration proves
fresh primitive-composed source and strict replay evidence.

For weighted lognormal-sum approximations, use the API-map entry
``weighted_lognormal_sum_composition``.  The bounded analytical sequence is:

#. resolve contractual observation horizons, weights, initial levels, carries,
   and the log-return covariance authority
#. construct ``WeightedLognormalSumContract`` directly, or use
   ``single_factor_lognormal_sum_contract(...)`` for one constant-parameter GBM
#. call ``weighted_lognormal_sum_moments(...)`` and retain both raw moments as
   validation evidence
#. call ``match_lognormal_moments(...)`` only when non-negative weights and a
   strictly positive fitted mean make a lognormal approximation admissible
#. call ``black76_call`` or ``black76_put`` with the fitted mean and effective
   volatility, then apply discounting and notional explicitly
#. compare the approximation with an independently composed Monte Carlo result

The log-covariance matrix is a semantic input, not an arbitrary numerical
stabilizer.  It must be finite, symmetric, and positive semidefinite.  For one
GBM observed repeatedly, its entries are ``sigma**2 * min(t_i, t_j)``; using an
identity matrix would incorrectly erase shared Brownian history.  The fitted
distribution is approximate even though the first and second moments are
exact under the declared model.  The single-factor constructor and moment
pipeline preserve differentiable spot, carry, volatility, and weight values;
validation inspects their primal scalar values without coercing traced inputs.

The compatibility arithmetic-average analytical wrapper delegates to these
primitives, but remains a reference caller.  Runtime route/binding authority
does not move until fresh generated source and replay evidence pass the
separate migration gate.

For schedule-based consecutive returns, agents now have a compact API-map entry
named ``observation_return_composition``. The required construction order is:

#. declare an ``ObservationReturnContract`` from typed schedule/payoff terms
#. bind model-specific interval distributions or a scalar-state process
#. use ``bounded_observation_return_sum(...)`` under the bounded Gaussian
   expectation for an independent-normal analytical lane, or build
   ``observation_return_payoff(...)`` for reduced-state Monte Carlo
#. apply the task's discount and market-binding conventions explicitly

The contract refuses observation times that alias or are not represented
exactly on the selected uniform simulation grid, and the Gaussian expectation
refuses a tensor grid above its node budget.
Those failures are concrete numerical-composition evidence; they are not a
signal to generate a product helper or promote a cookbook entry. This
foundational surface does not itself change product route authority. A route is
migrated only when fresh generated source visibly composes these APIs and the
task remains green under strict replay.

Stochastic-volatility task runs also carry a ``computational_problem`` block
when the task target is Heston, Bates, SLV/LSV, or a related path-dependent
control shape. The block is copied into the task result,
``runtime_contract``, comparison-target request metadata, and the diagnosis
packet. It is meant for task triage and remediation: it records the
computational bucket, model-parameter semantics, validation bundle, and any
missing primitive or unsupported class before raw build exceptions dominate
the failure story. Path-dependent Heston control targets also preserve a
``path_dependent_control_contract`` so expected honest blocks identify the
missing path-state, event-monitor, payoff-summary, control-policy, and
stochastic-vol coupling abstractions directly.
The developer-facing contract for those terms lives in
:doc:`stochastic_vol_computational_ir`.

Task results now distinguish fail-closed pricing success from expectation
success. ``outcome_class="honest_block"`` plus ``passed_expectation=true``
means the route did not produce a price, but it satisfied a negative or
honest-block task by stopping with a concrete blocker. Batch summaries and
``scripts/remediate.py --analyze-only`` exclude those rows from actionable
failure counts while preserving the underlying ``success=false`` pricing
semantics.

That packet/checkpoint surface also now treats backend binding identity as the
primary implementation provenance. Compatibility route aliases may still
appear, but only as secondary metadata so replay, canary drift, and learning
artifacts no longer rely on route-primary checkpoint joins.

For canary replays, the task result and persisted task-run record now carry
explicit execution metadata:

- ``execution_mode`` is ``cassette_replay`` instead of ``live``
- ``execution_mode`` is ``deterministic_replay`` for exact-binding replay
  canaries that do not consume cassette calls
- ``llm_cassette`` records the cassette name, path, replay policy, and
  ``used=false`` for deterministic replay

That keeps replay runs obvious to humans and downstream tooling without
changing the packet or task-result schema that remediation and canary summary
tools already consume.

The task record and diagnosis packet also preserve post-build checkpoint
metadata. That metadata records the transition from a validated method build
into reflection, token-usage attachment, decision-checkpoint emission, and
background consolidation so silent post-build stalls can be bisected without
adding ad hoc logging.

Review policy is now explicit about critic cost. Standard validation keeps the
deterministic gates authoritative and treats critic as a bounded residual-risk
reviewer for high-risk routes. In practice that means standard runs use an
``advisory`` critic mode with a single JSON attempt and no JSON-to-text
fallback chain. The critic now selects from a bounded menu of deterministic
``check_id`` values instead of emitting open-ended review code on the standard
path. Thorough validation keeps the broader reviewer path for routes that
still need deep conceptual review.

Route-specific invariant packs now carry more of the rejection load. For
single-name CDS routes, deterministic validation checks quote normalization
and hazard sensitivity before generic price-sanity heuristics, so spread-unit
mistakes are rejected as contract violations instead of being left to a slow
reviewer stage.

For earlier request/build phases, set ``TRELLIS_LLM_WAIT_LOG_PATH`` during a
rerun. That emits a JSONL timeline of bounded LLM waits, keyed by stage and
request metadata, and the configured path is echoed into the task result and
diagnosis dossier so the run record points back to the live wait log.

For comparison tasks, the top-level task result also aggregates nested method
failures into a single failure list before remediation runs. That keeps the
analysis loop from losing the actual timeout, import, or implementation-gap
message behind a method-level success/failure split.

Comparison-target planning is now stricter about method-family labels as well.
Task-level construct hints such as ``credit`` or ``volatility`` are treated as
domain labels, not as canonical pricing methods, so they no longer bleed into
comparison-target routing. That keeps credit canaries such as ``T51`` on
the analytical CDS route instead of degrading into an unbound generic lane.

The same lower-layer authority rule now applies to instrument families. Once a
task, request, or compiled plan already knows the concrete family
(``zcb_option``, ``basket_option``, ``barrier_option``, and so on), lower
runtime layers must not fall back to a generic text heuristic such as
``european_option`` just because the description happens to contain words like
``European`` or ``option``. Planner specialization, cached-module schema
inference, and executor fallback inference now all follow the same rule:
explicit family beats generic heuristic unless the specialization is an
explicitly allowed refinement of that family.

The rate cap/floor stress lane now follows that same authority rule through a
dedicated semantic family rather than a classifier exception. Cap and floor
requests now draft into the canonical ``period_rate_option_strip`` semantic
contract. That semantic contract materializes the schedule-driven
rate-option-strip shape, required market inputs, and route surface before
generic semantic-gap handling runs. That keeps compare-ready tasks such as
``E22`` on the actual pricing route without teaching the generic classifier
any instrument-specific special cases.

Callable collar requests are a stricter boundary. ``P004`` authors its exact
irregular accrual, fixing, and payment dates together with the call controller,
termination action, already-fixed unpaid-period treatment, and settlement.
Product-specific manifest validation requires those fields and the named
control/continuation blockers. The task runtime recognizes the declared honest
block before task-specific market construction or builder invocation, while
the lower analytical and Monte Carlo strip helpers
independently raise when call terms reach them. This two-layer guard prevents a
static collar value from being reported as callable-collar evidence.

Comparison pricing now also prefers market-aligned smoke fixtures when the
route family needs them. For the supported quanto slice, the comparison
harness derives an at-the-money fixture strike from the resolved runtime
market state instead of relying on a generic hard-coded strike. That keeps the
analytical-versus-Monte-Carlo parity check focused on route differences rather
than on a distorted fixture contract.

Build-time validation preserves exact semantic identities as well. Synthetic
quanto markets project the declared underlier id, currency curve, volatility
surface keys, FX pair, and correlation key into the validation fixture. They do
not relax the resolver to generic aliases, so a route that cannot consume the
real named contract fails during validation rather than passing on a broader
fixture.

For exact comparison routes, deterministic materialization binds declared
comparison parameters to the admitted backend surface before open-ended adapter
synthesis. That surface may be a checked kernel or an explicit primitive
composition. Callable and puttable rate-tree targets use the latter: the
materializer emits the short-rate resolver, model registry, generic calibrated
lattice, embedded event-contract compiler, generic rollback, and straight-bond
bound check. It never emits the callable-bond compatibility wrapper. This keeps
comparison failures concentrated on real model/regime mismatches without
reintroducing route-local numerical defaults.

The lower-layer cleanup tranches now apply primitive composition to FX and
quanto routes as well. For quanto, the semantic compiler points analytical
builds to the exact market resolver, analytical support primitives, and
Black-76 kernels. Monte Carlo builds receive the resolver, rate conversion,
``CorrelatedGBM``, ``MonteCarloEngine``, and the terminal-payoff adapter; QMC
adds seeded two-factor ``sobol_normals`` through the same engine surface. The
checked-in adapters under ``trellis.instruments._agent`` demonstrate that
composition and contain no product-pricing wrapper call. The wrappers in
``trellis.models.quanto_option``, ``trellis.models.analytical.quanto``, and
``trellis.models.monte_carlo.quanto`` remain compatibility/reference APIs only.
The compact ``quanto_option_composition`` entry in ``canonical/api_map.yaml``
is the intended hot start for a fresh builder; exact symbols are then confirmed
through the import registry.

The F010 analytical digital lane follows the same authority boundary without
adding a numerical abstraction. Canonical route and exact-binding records now
select the shared single-state diffusion resolver, forward/discount/payoff
support primitives, and four Black-76 cash/asset digital basis kernels. The
checked adapter visibly composes payout selection and scaling from those
product-neutral APIs and rejects unknown settlement types. The older product
function remains available only for cash-digital compatibility comparison. The
helper-authority audit must therefore find no analytical digital helper in the
route, binding, or checked adapter, while route and adapter tests preserve
cash/asset and call/put basis selection.

F009 uses the same boundary for the scalar Reiner-Rubinstein barrier formula.
``barrier_option_price(...)`` is a ``pricing_kernel``, not a ``route_helper``:
it consumes explicit scalar inputs and does not resolve a market state, choose
the contractual barrier direction, or apply notional. The generated adapter
therefore owns spot, rate/carry, volatility, time, monitoring, rebate, payoff
direction, and settlement binding. Required-primitive validation still rejects
an analytical F009 artifact that omits the kernel; changing the role does not
turn it into an optional hint.

The equity and FX route/binding records also mark this scalar formula with
``owns_engine_family: true``. That flag is narrower than ``pricing_kernel``:
it means a call is itself complete evidence for the selected numerical method.
Terminal or inner kernels used inside Monte Carlo and PDE construction leave
the flag false, so they cannot hide a missing path engine, mesh, operator, or
time-stepping implementation from semantic validation.

The deterministic digital spec schema includes ``dividend_yield``. Benchmark
``dividend_rate`` aliases therefore survive spec-override filtering when an
adapter is regenerated, rather than silently reverting the analytical forward
to zero carry.

Package-level primitive APIs remain discoverable rather than merely importable.
The import registry's static package-export inventory records the same digital
support symbols and is merged with live module introspection. Route validation
therefore fails if documentation names a package-level composition primitive
that a fresh builder cannot confirm through symbol lookup.

The compiled metadata preserves this distinction. ``dsl_target_refs`` and
``lowering_target_refs`` list all selected primitive targets. ``dsl_helper_refs``,
``lowering_helper_refs``, and backend ``helper_refs`` contain only primitives
whose canonical role is actually ``route_helper``. Validators require every
admitted quanto primitive to be called and reject wrapper-only or
method-substituted source even when its numeric output happens to be close.

The bounded P001 Bermudan rainbow proof uses the same compatibility-shell
discipline, but its target is execution IR rather than an exact helper module.
``trellis.instruments._agent.rainbowoption`` delegates to
``trellis.execution.price_bermudan_best_of_basket_from_compat_spec(...)`` for
both Monte Carlo and lattice task targets. Task validation treats explicit
vector vol fields on that generated spec as the volatility authority when it
runs vega checks, so the proof validates the actual shim inputs instead of a
market-state flat-vol field the shim does not consume.

Fresh-build proving keeps a stricter artifact boundary than ordinary
supported-route reuse. When a task or canary is run with
``fresh_build=True``, the executor bypasses the admitted checked-in adapter and
writes the result to an isolated fresh-build path. Fresh build does not by
itself prove agent synthesis: an admitted deterministic exact binding may still
materialize that isolated adapter with zero model calls. A report may claim
fresh artifact construction from this mode, but it may claim fresh agent
synthesis only when ``generation_policy=builder_synthesis_required`` bypasses
semantic shims and deterministic exact materialization and the executor records
model-generated source.

Artifact freshness and generation origin
-----------------------------------------

The task runtime persists these as separate contracts:

- ``fresh_build`` controls adapter reuse and output-path isolation only.
- ``generation_policy=deterministic_allowed`` preserves production-safe reuse,
  semantic shims, deterministic exact materialization, and model generation as
  a final fallback.
- ``generation_policy=builder_synthesis_required`` requires an isolated fresh
  path and bypasses checked adapters, semantic shims, and deterministic exact
  materializers before calling the builder.
- ``artifact_origin`` records ``reused_adapter``, ``semantic_shim``,
  ``deterministic_materialization``, ``model_generated_source``, or a bounded
  deterministic proof artifact.
- ``agent_synthesis_attempted`` and ``agent_synthesis_observed`` distinguish a
  failed builder call from returned model source. Observed synthesis does not
  imply that validation passed or that the artifact should be admitted.

Synthesis-required execution fails closed when ``fresh_build`` is false, when
recovery mode is ``strict``, or when execution mode is offline or cassette
replay. Direct builder entry points apply the same rule to active LLM
overrides: generic/local overrides and cassette replay cannot prove model
source, while cassette record is explicitly marked as observable because it
wraps a live provider call. Live or cassette-record execution remains an
explicit assisted or remediation action. For example:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_tasks.py \
       --task-id T20 --status all --fresh-build \
       --generation-policy builder_synthesis_required \
       --recovery-mode assisted

Task records, diagnosis packets, batch summaries, and platform events expose
the policy, origin, and synthesis flags. Promotion candidates are considered
only for validated fresh artifacts whose origin is
``model_generated_source`` and whose synthesis was observed. A deterministic
fresh build remains valid zero-token replay evidence but is never reported as
model source synthesis or promoted as model-authored source. Learning reports
separately label first-pass model synthesis, deterministic origin, and unknown
origin instead of inferring synthesis from freshness or success.

The same rule applies to tranche-style basket-credit and typed
loss-distribution comparison routes. T49 now declares two explicit target
contracts. ``gaussian_copula`` selects the ``copula`` method and requires
``FactorCopula.loss_distribution`` evidence. ``student_t_copula`` selects the
``monte_carlo`` method and requires ``StudentTCopula.sample_default_times``
with spec-bound degrees of freedom, path count, and seed. A generated artifact
that calls the compatibility tranche helper, swaps those evidence families, or
omits the shared pool/layer projection fails semantic validation.

The public ``equicorrelation_matrix``, ``homogeneous_pool_loss_fraction``, and
``bounded_layer_loss_fraction`` functions provide the common numerical
composition. Both targets first use ``resolve_credit_basket_inputs``; Gaussian
weights projected layer losses by analytical default-count probabilities,
while Student-t counts horizon defaults per path and averages the same
projection. The deterministic materializer owns only the explicit adapter
assembly: terminal-loss discounting and named expected-loss/fair-spread
diagnostics. It does not claim a production premium leg. Fresh offline T49
replay is valid raw-composition evidence only when artifact coherence confirms
the distinct target binding and zero model calls.

For the supported single-exercise European swaption tree slice, the comparison
harness now binds an explicit generic lattice composition. The generated
artifact constructs a one-exercise contract, applies the curve basis, resolves
the short-rate inputs, builds the calibrated lattice, compiles the swaption
contract, and calls ``price_on_lattice(...)``. The semantic gate requires
``swap_start == expiry_date`` and fails closed otherwise. The retained
``price_swaption_tree(...)`` surface remains independent comparison evidence,
not the generated artifact identity.

The underlying permissive market binding is product-neutral. The ``rate_lattice`` API
card exposes ``resolve_short_rate_lattice_inputs(...)`` together with
``MODEL_REGISTRY``, ``TERM_STRUCTURE_TARGET(...)``, and ``build_lattice(...)``.
The resolver records canonical model and volatility units, gives explicit or
calibrated parameters precedence over surface-derived defaults, and fails
closed when discount or volatility evidence is absent. Callable-bond and
legacy Bermudan-swaption builders share this binding.  The strict physical
Bermudan route intentionally does not: it calls
``resolve_named_hull_white_parameter_set(...)`` and requires the task contract
to name a provenance-complete parameter set.  This separation prevents a
physical dual-curve request from inheriting a Black-volatility conversion or
default mean reversion through the compatibility lane.

Helper-authority inventory
--------------------------

Helper retirement uses a deterministic repository audit rather than text
searches or hand-maintained totals:

.. code-block:: console

   python scripts/audit_helper_authority.py
   python scripts/audit_helper_authority.py --json

The report keeps four evidence surfaces separate:

- required ``route_helper`` declarations on promoted canonical routes;
- required ``route_helper`` declarations on exact backend bindings;
- route-only and binding-only declarations, compared as a multiset without
  normalizing away condition differences;
- imported ``price_*`` calls executed by checked-in ``_agent`` adapters, with
  calls to currently authoritative symbols marked separately.

The adapter scan uses Python AST import resolution, including local aliases,
module aliases, and relative imports resolved against the checked-adapter
package. Bindings are resolved per lexical scope: an import inside a nested
function cannot overwrite the module binding seen by an outer reference, and
a parameter or ordinary local binding shadows an outer import. Within one
scope, source order selects the last unconditional binding, whether it is an
import, assignment, deletion, or function/class definition; assignment
right-hand sides are evaluated against the preceding binding. An annotation
without a value establishes function-local ownership when applicable but does
not replace a live module or class binding. Conditional
bindings remain conservative candidates. Wildcard imports from a namespace
that contains required authority fail closed because the imported names cannot
be resolved safely. Unresolved dynamic attribute/subscript access such as
``helpers.__dict__[name]`` or ``helpers.__getattribute__(name)`` retains the
imported authority-module root instead of disappearing inside the chain.
Direct or aliased zero-argument calls to ``globals()`` in an adapter module
with active required-authority imports also fail closed, including when the
alias is carried by aligned tuple/list unpacking or enters a callable through
a parameter default: the returned mapping exposes those imports to opaque
string-keyed lookup even when no imported-name AST node remains at the eventual
call site. Chained ``globals.__call__()`` is equivalent. ``locals()`` and
``vars()`` calls apply the same rule to active
required authority in their executing lexical scope. Source-ordered replacement
of an import before the namespace call removes that binding from the exposed
authority set. Imports assigned through a ``global`` declaration are inspected
as module-namespace bindings and are not misclassified as function locals.
Named expressions in short-circuited Boolean operands or conditional-expression
branches remain conditional binding candidates rather than guaranteed
replacements. Namespace-callable aliases returned by conditional or Boolean
expressions are resolved conservatively across every possible result.
Named expressions in comprehension filters or results are attributed to the
containing scope. A generator expression defers its filters and result, so a
namespace walrus binding in those positions remains a possible candidate even
after a later enclosing-scope rebinding. Always-evaluated control-flow headers
are processed before their conditional branches. Starred positional or keyword
expansions on a namespace callable are treated as potentially empty and
therefore as possible zero-argument introspection calls. Fixed prefix and suffix
targets around a starred tuple/list assignment retain their aligned namespace
values.
Imports redirected by ``global`` or ``nonlocal`` declarations are projected as
conditional candidates into the owning scope so a call outside the importing
function cannot escape the audit, including after later owner-scope rebindings.
Definition-time decorators, defaults, annotations, class bases, and lambda
defaults contribute their enclosing-scope rebindings before the new definition
is bound. Calls that resolve to builtin ``eval`` or ``exec`` through direct
names, imports, or aliases always fail closed: their effective lexical
namespaces may contain active authority, and their dynamic source can import
authority independently. The common builtin resolver preserves provenance
through statically resolvable tuple/list/dict selection, container aliases, and
literal or unresolved ``getattr(module, name)`` attribute selection,
``module.__dict__[name]``, or
``vars(module)[name]`` selection from supported builtin-bearing modules, plus
the implicit ``__builtins__[name]`` mapping through source-ordered aliases. A
local replacement of ``__builtins__`` shadows that implicit mapping. An
unresolved module-mapping key retains every supported dangerous builtin that
the module can expose. Literal module recovery through
``sys.modules[module]`` or ``sys.modules.get(module)`` participates in ordinary
authority resolution even after the original import name is rebound. Bindings
inside ``assert`` remain conditional because ``python -O`` removes the entire
statement; bindings in ``finally`` are unconditional for code reached after the
try statement. The first context-manager target is also unconditional on
fall-through, while later manager targets remain conservative. Dangerous
builtins returned by a statically visible lambda, function, async function, or
class method keep that provenance when the returned callable is invoked later,
including across ``await``. Plain ``yield`` values and statically visible
``yield from`` containers consumed through ``next`` or ``anext`` retain the
same provenance. Named literal containers passed as call arguments are
traversed rather than hiding their dangerous members, and the implicit builtins
mapping remains visible through ``globals()["__builtins__"]``.
Selecting a dangerous member from ``vars(module)`` or ``module.__dict__`` via
a subscript or a keyed value-returning method such as ``get``, ``pop``,
``setdefault``, or ``__getitem__`` preserves the same provenance.
``object.__getattribute__`` and ``__getattribute__`` bound to a supported
imported module are treated as equivalent reflective access to builtin
``getattr`` when they select a dangerous member.
Dynamic loaders reached through builtin ``__import__`` or
``importlib.import_module`` aliases fail closed when a literal module reaches
authority or the module name cannot be resolved statically. Namespace builtins
passed as first-class positional, keyword, or unpacked container arguments fail
closed even when the caller exposes no authority: the receiving callable can
use that namespace accessor to expose an authority import in its own scope.
Dynamic import loaders, dynamic-code builtins, and reflection accessors passed
first-class fail closed for the same callee-scope reason.
``vars()`` of the current adapter module, including a statically resolvable
module-object alias, is treated as global namespace exposure.
Class bodies follow Python's source-ordered name fallback: a reference before a
later class-local binding still resolves through the enclosing scope, while an
active unconditional class binding shadows the outer name; deleting that class-local
binding restores the enclosing lookup. A nested function, lambda,
or generator expression may execute after its enclosing scope advances, so the
scan retains every enclosing import that can be active from that deferred
scope's creation onward.
Immediate list, set, and dictionary comprehensions use their creation position.
A locally defined function or an unused import is not counted as delegation.
Authority is the declared module-and-symbol pair; an additional public
re-export path must be declared explicitly if it is intended to carry the same
authority rather than being inferred from a matching basename.

Use ``--fail-on-drift`` when route and backend-binding parity is an explicit
gate. The ordinary command remains read-only and returns the complete report
even when drift exists. Counts are repository-state observations, not desired
constants: migrations should reduce real product/method authority while
preserving legitimate reusable kernels and making any route/binding movement
explicit.

Zero-adapter-authority closeout
-------------------------------

The QUA-1166 migration cohort reached its first durable zero baseline after the
T49 Gaussian/Student-t tranche migration. The 2026-08-26 merged closeout
snapshot is:

- ``0`` checked-adapter calls matching required route or binding authority;
- ``0`` indirect checked-adapter references to required authority;
- ``8`` imported ``price_*`` calls across ``8`` checked-adapter files;
- ``36`` required canonical route references and ``40`` exact-binding
  references; and
- ``0`` route-only and ``4`` binding-only references.

The zero applies to *executed checked-adapter delegation*, not to every symbol
whose current catalog role is ``route_helper``. The 36/40 references remain a
mixed inventory of reusable engines, bounded method runtimes, and helper-backed
routes outside the completed adapter cohort. They are future audit input, not a
claim that universal helper retirement is complete.

The ordinary PR gate now preserves the zero baseline:

.. code-block:: console

   python scripts/audit_helper_authority.py --fail-on-adapter-authority
   make gate-helper-authority
   make gate-pr

``--fail-on-adapter-authority`` returns nonzero when any top-level checked
``_agent`` adapter executes an imported symbol that is required by a promoted
route or exact binding, or uses that symbol as a first-class value. Assignment
aliases, callbacks, container references, chained attributes such as
``helper.__call__``, and imported authority modules used as dynamic values
therefore cannot bypass the delegation gate. Wildcard imports from authority
namespaces fail closed, as do unresolved dynamic attribute/subscript chains
that retain an authority-module root, including ``__getattribute__`` lookup.
Adapter-global namespace access through a direct, aliased, or chained
``globals()`` call likewise fails closed when the module has active required
authority. Zero-argument ``locals()`` and ``vars()`` calls fail closed for
active authority imports in their current lexical scope; a source-ordered
replacement before the call is not reported as exposed authority.
Relative imports normalize to the same absolute identity, while same-name
imports remain confined to their lexical scope and later ordinary bindings
supersede imports in source order, while annotation-only statements preserve
the active runtime binding. Early class-body references fall through to
enclosing bindings until the class-local binding is active and again after
that binding is deleted. Deferred nested
scopes retain the enclosing bindings that may be active at any later
invocation. Authority matching is module-qualified, so an unrelated module
that happens to export the same function basename does not fail the gate. It is deliberately
independent of ``--fail-on-drift``: exact bindings may carry intentional
conditional specialization even while no checked adapter delegates to it.

The eight residual imported pricing calls require semantic interpretation; a
non-match is not automatically approval:

.. list-table:: Residual checked-adapter pricing calls at closeout
   :header-rows: 1
   :widths: 30 28 42

   * - Adapter cohort
     - Imported call
     - Closeout disposition
   * - European and Bermudan swaption comparators
     - ``price_swaption_black76_raw`` (two calls)
     - Raw resolved-input pricing kernel. Schedule selection and product
       semantics remain visible in the adapter.
   * - American equity tree and callable/puttable fixed income
     - ``price_on_lattice`` (three calls)
     - Generic lattice rollback kernel after explicit model, mesh, market,
       event, contract, and control composition.
   * - European single-state Monte Carlo
     - ``price_single_state_terminal_claim_monte_carlo_result``
     - Generic estimator accepting an explicit terminal payoff callback and
       resolved diffusion inputs.
   * - P001 Bermudan rainbow compatibility artifact
     - ``price_bermudan_best_of_basket_from_compat_spec``
     - Intentional compatibility shell that recompiles the legacy spec into
       route-free execution IR and dispatches to checked generic visitors.
       Fresh construction proving bypasses the shell.
   * - E23 local-vol legacy proof artifact
     - ``price_vanilla_equity_option_pde``
     - ``proof_only_hold`` residue, not admitted Monte Carlo evidence and not
       part of the migrated cohort. Reactivation must replace it with
       method-true local-vol composition or certify an honest block.

This gate cannot by itself prove method coherence. Target contracts, artifact
identity, source-policy checks, algorithm validators, and numerical comparison
still have to reject a PDE artifact presented as Monte Carlo, a compatibility
reference presented as fresh synthesis, or a raw kernel used without its
required market and settlement composition.

Semantic composition gaps versus helper gaps
---------------------------------------------

Task execution must preserve declared contract refinements before selecting a
route. ``benchmark_contract`` and ``extension_contract`` payloads are rendered
into the effective request description, including exercise style and explicit
schedules. A broad instrument identity such as ``swaption`` cannot erase a
narrower ``style=bermudan`` contract.

If semantic compilation rejects a requested method, the executor must not fall
back to broad text decomposition. It records a
``semantic_method_composition_gap`` with:

- the semantic family and requested method;
- reusable capabilities already present in the repository;
- the missing composition capabilities;
- the methods that remain admitted for the contract.

This classification is intentionally different from ``missing_helper``. The
repair target is a reusable computational or API surface, not a new function
named after the failing product and method. A product-method helper may remain
as compatibility evidence, but it cannot turn an incompatible route green.

Explicit comparison targets are compiled in two stages. Natural-language
decomposition supplies the base product, then the target contract projects its
declared payoff, exercise, model, observation, and numerical-dimension axes
onto that ``ProductIR`` before method routing. This ordering matters because
the target appendix contains method labels and serialized declarations that
are execution evidence, not product prose. The compiler removes incompatible
path/ranked traits when an explicit target declares terminal observation and
derives structural traits such as ``two_asset_terminal_basket`` or ``spread``
from declared dimensions and method semantics. It never dispatches on a task
ID or target name.

Terminal basket tasks demonstrate the intended repair loop. T102 and T126
lower through the public resolver, raw Stulz/Kirk/Gauss-Hermite kernels, generic
correlated-GBM engine composition, engine-neutral payoff algebra, and the
joint-characteristic-function plus Hurd-Zhou FFT pair. Their generated
artifacts contain no ``price_basket_option_*`` or ranked-observation pricing
call. The analytical artifact also contains no Monte Carlo import: shared
payoff algebra lives in ``trellis.models.payoffs`` so using intrinsic value
does not falsely claim another engine family.

T102 is also an authored ingress proof rather than a title bootstrap. Its
structured contract fixes the ordered SPX/NDX underliers, one-year European
best-of call, USD notional 10, strike 100, flat 5% discounting, 20% component
volatilities, zero carries, 0.35 correlation, and exact seeded terminal Monte
Carlo controls (40,000 paths, one step, seed 42). The Stulz lane is the
analytical reference and the Monte Carlo lane has an explicit 2% relative
tolerance. Rendering, semantic synthesis, spec hydration, and route selection
all consume that structure before task title text, so renaming the task cannot
change its economics. Exact ingress validation rejects drifted or extra T102
fields before construction.

Use ``terminal_basket_option_composition`` in ``canonical/api_map.yaml`` as the
navigation entry point. Route and backend cards must agree on the same
primitive roles, while the three historical basket pricing wrappers remain
excluded ``compatibility_reference`` entries. The semantic validator blocks
those wrappers and ranked-observation calls when a generated source claims the
terminal-basket composition surface.

``P005`` is the proving case for the strict
``physical_bermudan_swaption_lattice`` route. Semantic drafting must retain
every exercise-to-swap-start pair, the common maturity, both leg convention
bundles, separate curve names, the named Hull-White parameter source, and the
authored grid controls. Deterministic lowering compiles that contract, binds
only those named market objects, constructs the generic calibrated lattice,
and delegates swap-tail rollback to the reusable pricing kernel. Unsupported
or missing terms block before generation; the runtime must not borrow the T04
legacy helper or the European Black comparator. The Monte Carlo lane remains
blocked until the generic rates-MC composition surface can map the irregular
exercise schedule, apply pathwise numeraire discounting, and feed pathwise swap
values into the early-exercise controller.

The P005 runtime preflights each comparison lane against that semantic
contract.  ``physical_bermudan_swaption_lattice`` is allowed to compile and
price, while ``physical_bermudan_swaption_monte_carlo`` becomes the exact
zero-attempt blocker
``missing_composition_surface:physical_bermudan_swaption:monte_carlo`` before
the build pipeline is entered.  The result keeps the successful tree price,
sets cross-validation to ``insufficient_results``, and records an expected
``honest_block`` outcome.  It must not erase the usable tree evidence merely
because the second lane is unavailable, and it must not turn one successful
lane into a completed comparison.

Transform proving now also distinguishes model families explicitly. The thin
vanilla transform helper surface is only used for ``equity_diffusion`` claims;
stochastic-volatility tasks such as the Heston smile canary stay on a checked
Heston transform helper under the same route family. That helper resolves
underlier spot plus ``market_state.model_parameters`` into the existing
FFT/COS kernels and keeps Black volatility surfaces out of live Heston pricing
unless a calibration bridge explicitly owns the conversion. Unsupported
transform methods such as Heston Gauss-Laguerre produce a repair packet instead
of falling back to a vanilla Black-vol adapter. T114-style targets also carry a
``quadrature_transform_contract`` so the repair packet names the missing
Heston characteristic-function quadrature kernel, integration requirements,
diagnostics, and validation bundle explicitly.

Jump-diffusion transform targets follow that same separation. Merton comparison
targets such as ``merton_fft`` and ``merton_cos`` now bind to
``trellis.models.merton_jump_diffusion_option.price_merton_jump_diffusion_option_transform``,
and ``merton_mc`` binds to the sibling terminal Monte Carlo helper. The
``ProductIR`` keeps the product shape as a European vanilla option, but adds
``model_family=jump_diffusion`` and ``jump_parameters`` as required runtime
evidence. Validation fixtures must include those jump parameters instead of
trying to reinterpret the task as an ordinary Black-vol vanilla route.

Variance Gamma, CGMY, and Kou targets use the same ProductIR discipline.
Sparse task labels such as ``vg_cos``, ``vg_mc``,
``madan_carr_chang_reference``, ``cgmy_cos``, ``cgmy_mc``,
``cgmy_reference_values``, ``kou_fft``, ``kou_mc``, and
``kou_reference_values`` remain European vanilla options, but their
``model_family`` narrows to ``variance_gamma``, ``cgmy``, or ``kou`` and
their market evidence narrows to explicit ``model_parameters``. The
deterministic exact-binding wrappers should call the checked
``trellis.models.levy_option`` helpers. Validation should not run generic
Black-vol vega checks for these routes unless a separate calibration problem
explicitly owns a Black-vol-to-Levy-parameter bridge.

Bates comparison targets keep the same product-shape discipline. A task such
as ``bates_fft`` versus ``bates_mc`` remains a European vanilla option in
``ProductIR`` and narrows by ``model_family=bates`` plus both
``model_parameters`` and ``jump_parameters``. The FFT target binds through
``trellis.models.bates_option.price_bates_option_transform`` and the MC target
binds through ``trellis.models.bates_option.price_bates_option_monte_carlo``.
Generated wrappers should call those helpers rather than composing Heston
paths and jump aggregation locally.

SABR comparison targets keep the same product-shape discipline. A task such as
``sabr_mc`` versus ``sabr_hagan_analytical`` remains a European vanilla
forward-style option in ``ProductIR`` and narrows by ``model_family=sabr`` plus
``model_parameters``. The Hagan target binds through
``trellis.models.sabr_option.price_sabr_forward_option_hagan`` and the MC
target binds through
``trellis.models.sabr_option.price_sabr_forward_option_monte_carlo``. The
generated wrapper must not inherit a ``black_vol_surface`` requirement from the
generic Black76 skeleton; SABR parameters are the runtime evidence unless a
separate calibration problem explicitly owns the Black-vol-to-SABR conversion.

The Monte Carlo lane now follows the same model-family separation for European
Heston vanilla options. ``euler_heston`` and ``heston_mc`` targets bind to
``trellis.models.monte_carlo.stochastic_vol.price_heston_option_monte_carlo``
with ``scheme="euler"``, while ``qe_heston`` binds to the same helper with
``scheme="heston_qe"``. The helper consumes explicit Heston model parameters
and reports the ``heston:monte_carlo`` validation bundle, so the task runtime no
longer treats Andersen QE as a missing generated-adapter primitive. It still
does not recalibrate Heston parameters from a bumped Black vol surface unless a
separate calibration problem owns that conversion.

The Heston ADI PDE target uses the same model-parameter boundary. The
``heston_adi_pde`` comparison target should bind through
``trellis.models.pde.heston_adi.resolve_heston_adi_pde_inputs`` and price with
``price_heston_option_adi_pde_result``. Agents should not call
``resolve_heston_transform_inputs`` with payoff arguments such as ``strike``;
FFT/COS transform calls are optional diagnostics, not the ADI market-binding
contract.

Double-barrier PDE and Monte Carlo targets use the same helper-owned contract
style. When the compiled primitive plan selects
``price_double_barrier_option_pde_result`` or
``price_double_barrier_option_monte_carlo_result`` as the required route
helper, a generated adapter should stay thin and call that helper with
``market_state`` plus the original spec-like object. Semantic validation treats
the checked helper as owning its internal grid, operator, barrier monitor,
terminal payoff, and discounting obligations, but it still rejects adapters
that skip the helper or invent alternate raw inputs such as ``spot`` or barrier
keywords.

Single-barrier PDE and Monte Carlo targets follow the same helper-owned
contract for the ordinary zero-rebate barrier cohort. When the compiled
primitive plan selects ``price_single_barrier_option_pde_result`` or
``price_single_barrier_option_monte_carlo_result``, a generated adapter should
delegate directly to that helper with ``market_state`` plus the original spec.
The helper owns the absorbing barrier boundary, far vanilla boundary,
single ``BarrierMonitor``, notional convention, and deterministic discounting.
Rebate-bearing barriers should remain on the analytical Rubinstein route until
the PDE/MC rebate contract is implemented.

Some proof targets retain exact helper wrappers where the checked numerical
contract still lives at that boundary. Fixed-lookback analytical and Monte
Carlo targets, arithmetic-Asian Monte Carlo targets, and the admitted
variance-swap targets no longer do. The
fixed-lookback analytical target assembles the scalar-diffusion resolver,
contractual time, normalized call/put semantics, discounting, and the public
univariate Gaussian CDF. Generated code owns the closed-form branches,
historical/runtime extreme invariants, analytic zero-carry limit, expiry
settlement, and notional. Its FinancePy binding requests product-neutral
``bump_and_reprice`` Delta evidence. The Monte Carlo target assembles the same
market and option semantics with one conditional bridge-extremum contract,
exact constant-parameter GBM, and the generic Monte Carlo engine. Generated
adapter code supplies the prior running extremum and owns expiry settlement,
strike, notional, discounting, and estimator checks. Both lanes admit only
European fixed-strike continuous monitoring and fail closed instead of
substituting a different lookback contract.
The retained ``T30`` and ``T96`` proof rows exercise exactly that bounded
contract against ``equity_barrier_smile``. Each names the analytical lane as
the reference, relates the conditional-bridge Monte Carlo result by
``within_tolerance``, and authors ``n_paths=80000``, ``n_steps=96``, and
``seed=42``. Their 1.25% relative tolerance is a statistical acceptance
contract, not a new pricing guarantee: it is a rounded four-standard-error
envelope over the checked seeded estimate and remains materially tighter than
the historical 5% runtime fallback.
The rows use the ``conze_viswanathan_analytical`` target name because the
admitted fixed-strike formula is the Conze-Viswanathan branch; the former
Goldman-Sosin-Gatto label described a different lookback formula family and
was not a valid identifier for this contract. ``lookback_option`` also has an
explicit semantic-concept entry, so exact requests no longer fall through to
the vanilla-option ambiguity path before route selection.
The same id is registered with the typed semantic-contract compiler. An
explicit contract created with ``make_lookback_option_contract(...)`` validates
and compiles to either the ``analytical`` or ``monte_carlo`` method surface;
method specialization preserves the fixed-strike, continuous-monitoring,
running-extreme contract instead of rebuilding it as a vanilla option. This
compiler entry does not widen product support: non-equity, multi-underlier,
floating-strike, discrete-monitoring, non-European, and non-scalar-diffusion
contracts still fail validation.
The support-contract pass records missing strike/monitoring semantics and
known unsupported variants as structured primitive blockers. Those blockers
stop the build before code generation even when the generic Monte Carlo route
would otherwise be a candidate.

The variance-swap Monte Carlo target assembles the scalar market resolver,
squared-log-return reducer, GBM, and generic engine. Its analytical comparison
target assembles ``year_fraction(...)``, ``linear_interp(...)``, and
``discount_factor_from_zero_rate(...)``. Generated code parses and validates
the strike/volatility quote grid, samples the Black surface only when explicit
volatility quotes are absent, computes the bounded FinancePy-compatible
smile-slope fair strike, and owns expiry outputs plus one-time discount and
notional application. Duplicate, descending, non-finite, nonpositive, or
misaligned grids fail closed. The retained analytical and Monte Carlo wrappers
remain comparison evidence; they do not count as generated-route
implementation, and the analytical lane does not claim full log-contract
replication.

The arithmetic-Asian MC target assembles the single-state resolver, weighted
observation contract/payoff, GBM, and generic Monte Carlo engine. The
Turnbull-Wakeman-style target assembles weighted lognormal moments, moment
matching, and a Black-76 call or put kernel. Both Asian lanes use the same
explicit observation schedule, discounting, and notional contract. Sparse
legacy task text may use cross-validation target names to recover product
identity, but geometric, floating-strike, multi-asset, non-European, or
nonrepresentable-grid semantics fail closed instead of inheriting the
arithmetic fixed-strike lane. Retained lookback and Asian pricing wrappers are
compatibility and independent-comparison references only.

The ranked-observation basket target follows the same primitive-first rule.
Generated code resolves constituents, spots, volatilities, correlation, and
the observation schedule with ``resolve_basket_semantics(...)``; converts the
domestic discount factor with ``implied_zero_rate(...)``; constructs
``CorrelatedGBM`` and ``MonteCarloEngine`` directly; and combines
``build_ranked_observation_basket_state_payoff(...)`` with
``terminal_ranked_observation_basket_payoff(...)``. The payoff and engine must
share one explicit time grid, while the adapter owns expiry settlement,
discounting, and notional application. The retained
``price_ranked_observation_basket_monte_carlo(...)`` function is an excluded
compatibility reference: semantic validation rejects it as construction
authority even though older callers can still import it.

Capped/floored cliquet comparisons are now a primitive-composed task lane. The
analytical target builds an ``ObservationReturnContract`` and combines bounded
return accumulation with a node-budgeted product expectation; the unbounded
reset form instead assembles explicit Black-76 optionlets. The Monte Carlo
target combines the same contract with ``observation_return_payoff``,
``PiecewiseConstantGBM``, and ``MonteCarloEngine`` using reduced-state
execution. Each reset interval keeps its own drift and Black volatility instead
of flattening the final-maturity quote across the path. Fresh generated source
must show those obligations directly. Retained cliquet pricing functions are
comparison references and do not count as route implementation evidence. The
generic volatility monotonicity invariant is not enforced for
``cliquet_option`` because local/global caps and floors can make the capped
return value non-monotone in Black volatility; volatility sensitivity remains
part of the validation pack.

The ADI helper also owns its variance-grid domain. The grid upper bound is
based on the CIR variance-process dispersion, not a raw ``xi * sqrt(T)`` move;
otherwise high vol-of-vol fixtures place the initial variance too close to the
lower boundary and bias the finite-difference price high. T20-style ADI
comparisons should therefore use the checked helper instead of rebuilding the
variance grid in generated code.

Offline local-agent reruns can use ``--offline-local-agents`` on
``scripts/run_tasks.py`` or ``scripts/rerun_ids.py``. That mode marks each task
as ``deterministic_replay``; the task execution policy then suppresses
reflection and consolidation without post-build skip environment variables.
Deterministic review policy disables LLM-backed critic/model-validator review,
and the LLM override guard remains active as a hard backstop. Batch summaries
report expectation semantics separately from pricing success: an expected
honest block remains fail-closed with no price, but prints as ``HONEST_BLOCK``
and counts toward ``passed_expectation`` rather than actionable failure.

The reference no-LLM closeout pack for the contract-backed task-learning work
is:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_tasks.py \
     --task-id T20 --task-id T22 --task-id T105 --task-id T107 --task-id E27 \
     --status all --offline-local-agents --recovery-mode assisted \
     --validation standard \
     --output task_results_qua1143_offline_closeout_20260702.json

That run reported ``5/5`` passed expectations in ``95s``: ``T20``, ``T22``,
``T105``, and ``T107`` were ``compare_ready`` pricing successes; ``E27`` was an
``honest_block``; token usage was zero; and bounded remediation reported zero
failures.  The expected healthy shape is now first-pass deterministic reuse,
not repeated retry recovery.

That route family now also has its own lowered contract boundary. Transform
tasks compile onto ``TransformPricingIR`` before admissibility, so the canaries
no longer have to rely on the broader upstream ``vanilla_option`` semantics
when the numerical lane only needs a terminal-only characteristic-function
contract. In practice this is what keeps transform canaries such as ``T39`` and
``T40`` from failing on irrelevant option-family tags like ``holder_max`` or
``recombining_safe``.

For the analytical benchmark side of those canaries, the runtime now also
materializes a deterministic exact wrapper around the checked Black76 kernels.
The same rule applies to sparse transform and credit comparison targets:
``fft``/``cos`` GBM lanes delegate to
``price_vanilla_equity_option_transform(...)``, digital ``fft``/``cos`` lanes
delegate to ``price_equity_digital_option_transform(...)``, while
``credit_default_swap`` targets materialize the static ``CDSSpec`` around the
generic default-event and contingent-cashflow composition. Analytical and
Monte Carlo target contracts bind
``expected_first_event_weights(...)`` and
``sample_first_event_weights(...)`` respectively, with survival to the first
live interval carried as ``initial_survival_weight`` for forward-start targets.
These are task-runtime exact
bindings, not cookbook-authored generated adapters; under
``--offline-local-agents`` they should complete without spec-design,
code-generation, critic, or model-validator LLM calls.
That wrapper binds ``year_fraction(...)``, discounting, and expiry-vol lookup
through the actual runtime market-state protocols instead of asking the build
loop to regenerate a tiny analytical adapter for every transform comparison.

Analytical traces also carry a structured instruction-lifecycle payload. The
``GenerationPlan`` now includes a resolved instruction set, the trace emits a
dedicated ``instruction_lifecycle`` step, and the persisted task-run summary
surfaces the effective, dropped, and conflicting instruction counts. That
means route guidance is visible as structured trace data instead of only
appearing as rendered prompt prose.

Semantic traces now carry the same kind of concept-level metadata. The
semantic contract summary includes the canonical concept registry entry,
including the semantic id, version, compatibility wrappers, and extension
policy. The registry distinguishes product contracts from supporting atoms and
market-input concepts, so gap and extension traces can tell whether the request
reused an existing concept, needed a new attribute on that concept, fell back
to a thin wrapper, or pointed at a genuinely new concept. Supporting atoms are
only surfaced when the request is actually about that semantic layer rather
than just a novel product request that mentions the atom as a secondary detail.

That summary now also carries the registered semantic family key plus the
resolved method-surface summary when the contract family is registry-backed.
In practice this makes the trace payload show both the semantic identity and
the exact family/method surface that the lower compiler layers are expected to
honor, which is useful when debugging admissible-method questions without
diffing request-layer branch logic.

Semantic role ownership is recorded on top of that contract metadata. The
request metadata and platform traces now carry a stage-specific ownership
summary that makes the handoff explicit: gap classification, bounded quant
route assembly, payoff/model validation, and trace handoff are all owned by
different roles, and quant/model_validator stay bounded to assembly and
validation instead of inventing new semantic grammar. If no role can safely
own a stage, the metadata marks the extension as fail-closed instead of
silently continuing.

For analytical FX routes, the trace now also makes the basis assembly visible:
the FX vanilla route records the forward bridge, the Black76 basis claims, and
the terminal payoff assembly step so the knowledge system can distinguish a
thin adapter from an explicit analytical decomposition. In practice the trace
reads like a small basis-assembly proof: map spot and curves to a forward,
evaluate the reusable terminal basis claims, assemble the vanilla payoff, and
then record the final PV and validation checks.

The same provenance rule applies to multi-curve rates work: when a snapshot is
compiled into a runtime market state, Trellis keeps the selected curve names
alongside the curve objects and repeats that provenance in the runtime
contract, task result, and persisted task-run record so later debugging can
tell which named discount or forecast curve was actually chosen.

Replay summaries follow the same rule. For analytical traces, selected curve
names are read from either ``context.selected_curve_names`` or the nested
``context.runtime_contract.snapshot_reference.selected_curve_names`` payload,
so trace consumers do not need to re-resolve snapshot inputs to recover the
executed curve-role binding.

If the market snapshot was built from bootstrapped rate instruments, the
resolver keeps that assembly step visible too: named bootstrap buckets become
named curves in the snapshot, and the chosen curve name is preserved in the
runtime state and replay metadata for validation.

The same rule now applies to the seeded mock market path. When a task or
proving run uses ``source="mock"``, the runtime contract and market-context
provenance preserve the synthetic prior seed plus the nested
``prior_parameters.synthetic_generation_contract`` payload. That means replay
and proving tooling can recover not only which named curves or surfaces were
selected, but also which bounded synthetic rates, credit, and volatility
authority pack produced those runtime objects.

For market-parameter sourcing specifically, downstream tooling should read the
stable ``market_parameter_trace`` summary carried in ``market_context``,
``runtime_contract``, and ``runtime_contract.snapshot_reference``. That compact
surface is the replay/report contract for selected parameter packs: it records
the chosen parameter-set name, the source kind, the selected source reference,
the parameter keys, and the source-family-specific details that matter for
review. Bootstrap entries expose their originating curve buckets, empirical
entries expose estimator/sample metadata, calibration entries expose workflow
plus quote-family / quote-subject / quote-unit metadata, and seeded mock runs
collapse to a synthetic-prior trace with the governing contract version and
seed.

Lower-layer family identity now follows the same provenance rule. Task runtime
records both ``instrument_type`` and ``instrument_identity_source`` on the
request metadata, runtime contract, simulation identity payload, task result,
and persisted run record. That gives later executor, cached-selection, and
validation slices a stable signal for whether family identity came from an
explicit field or from a single ingress fallback, instead of forcing them to
re-parse raw title text again.

Executor-side validation and helper-binding paths now prefer that threaded
family identity over raw-description fallback whenever the request metadata,
runtime contract, or ``ProductIR`` already supplies the family. Description
heuristics remain only as the final fallback when no structural family signal
exists yet. The residual text-pattern table is intentionally narrower now:
generic ``bond`` and ``swap`` wording no longer produce a family on their own,
and an explicit family such as ``zcb_option`` no longer gets silently redrafted
into a generic ``vanilla_option`` semantic contract just because the request
text contains phrases like ``European call option``. That keeps exact helper
binding on the intended family-first path for the short-rate comparison cohort,
so ingress fallback only fires for phrases that still correspond to defended
task families rather than widening broad desk summaries into a pricing schema.

Option-family identity follows the same rule without requiring every combination
to become a new product family. Semantic contracts and ``ProductIR`` now carry
``derivative_family="option"``, ``payoff_family`` such as ``vanilla_option``,
the underlier asset class and identifiers, ``exercise_style``, and
``option_type`` when a call/put side is defined. Route and validation selection
must consume those axes before accepting an adapter, so an American equity put
can remain a vanilla-option payoff while still selecting early-exercise
artifacts, and an FX vanilla adapter cannot satisfy a quanto or equity option
only because the terminal payoff is numerically vanilla-shaped.

Suggested Validation Order
--------------------------

When changing platform behavior:

1. run the targeted unit tests for the affected area
2. run the relevant task block or rerun ids
3. inspect remediation analysis if failures cluster by pattern
4. compare candidate task results to the baseline when the change is meant to improve the platform

Useful commands:

.. code-block:: bash

   /Users/steveyang/miniforge3/bin/python3 scripts/run_tasks.py T13 T24
   /Users/steveyang/miniforge3/bin/python3 scripts/rerun_ids.py T54 T62
   /Users/steveyang/miniforge3/bin/python3 scripts/remediate.py --analyze-only
   /Users/steveyang/miniforge3/bin/python3 scripts/remediate.py --analyze-only --results task_results_rerun_failed_pack_20260623.json --skip-platform-traces
   /Users/steveyang/miniforge3/bin/python3 -m pytest tests -x -q -m "crossval and not integration"
   /Users/steveyang/miniforge3/bin/python3 -m pytest tests -x -q -m "verification and not integration"
   /Users/steveyang/miniforge3/bin/python3 -m pytest tests -x -q -m "task_challenge and not integration"
   /Users/steveyang/miniforge3/bin/python3 -m pytest tests -x -q -m "global_workflow and not integration"

Related Reading
---------------

- :doc:`audit_and_observability`
- :doc:`../quant/knowledge_maintenance`
