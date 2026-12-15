"""Fail-closed validation for task manifests and their external references."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from trellis.agent.knowledge.methods import is_known_method
from trellis.agent.proof_fixtures import (
    ProofFixture,
    load_proof_fixtures,
    materialize_task_proof_fixture,
)


LEGACY_TASKS_MANIFEST = "TASKS_PROOF_LEGACY.yaml"
LEGACY_BASELINE_MANIFEST = "TASKS_PROOF_LEGACY_BASELINE.yaml"

_COMMON_REQUIRED_FIELDS = ("id", "title", "status")
_VALID_STATUSES = frozenset({"pending", "done", "blocked"})
_VALID_LEGACY_DISPOSITIONS = frozenset(
    {
        "executable_pricing",
        "named_proof_fixture",
        "expected_honest_block",
        "research_hold",
        "proof_hold",
        "rewrite_candidate",
    }
)
_NON_PRICING_LEGACY_DISPOSITIONS = frozenset(
    {"expected_honest_block", "research_hold", "proof_hold", "rewrite_candidate"}
)
_VALID_EXTENSION_POLICIES = frozenset({"invariants_and_cross_method"})


@dataclass(frozen=True, order=True)
class TaskManifestIssue:
    """One stable, machine-readable task-manifest validation finding."""

    manifest: str
    code: str
    message: str
    task_id: str = ""
    path: str = ""

    @property
    def key(self) -> str:
        """Return a stable identity suitable for checked debt baselines."""
        return ":".join(
            (
                self.manifest,
                self.task_id or "<manifest>",
                self.code,
                self.path or "<root>",
            )
        )


@dataclass(frozen=True)
class TaskManifestValidationReport:
    """Strict failures plus visible, checked legacy contract debt."""

    blocking_issues: tuple[TaskManifestIssue, ...]
    legacy_issues: tuple[TaskManifestIssue, ...]
    legacy_task_fingerprint: str = ""

    @property
    def issue_count(self) -> int:
        return len(self.blocking_issues) + len(self.legacy_issues)


class TaskManifestValidationError(ValueError):
    """Raised when task selection would cross an invalid manifest boundary."""

    def __init__(self, report: TaskManifestValidationReport):
        self.report = report
        preview = "\n".join(
            f"- {issue.key}: {issue.message}" for issue in report.blocking_issues[:12]
        )
        remaining = len(report.blocking_issues) - 12
        suffix = f"\n- ... and {remaining} more" if remaining > 0 else ""
        super().__init__(
            f"task-manifest validation failed with {len(report.blocking_issues)} "
            f"blocking issue(s):\n{preview}{suffix}"
        )


def legacy_issue_digest(issues: Sequence[TaskManifestIssue]) -> str:
    """Digest the exact stable identity set for known legacy contract debt."""
    payload = "\n".join(sorted(issue.key for issue in issues)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def legacy_task_fingerprint(
    tasks: Sequence[Mapping[str, Any]],
    *,
    proof_fixtures: Mapping[str, ProofFixture] | None = None,
) -> str:
    """Digest normalized legacy task content, including authored semantics."""
    fixtures_payload = {
        fixture_id: {
            "schema_version": fixture.schema_version,
            "fixture_digest": fixture.fixture_digest,
            "task_fields": fixture.materialized_fields(),
        }
        for fixture_id, fixture in sorted(dict(proof_fixtures or {}).items())
    }
    payload = yaml.safe_dump(
        {
            "proof_fixtures": fixtures_payload,
            "tasks": [dict(task) for task in tasks],
        },
        allow_unicode=True,
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def audit_task_manifests(
    *,
    root: Path,
    manifest_names: Sequence[str],
    legacy_baseline_name: str = LEGACY_BASELINE_MANIFEST,
) -> TaskManifestValidationReport:
    """Audit selected corpora without hiding known legacy incompleteness."""
    blocking: list[TaskManifestIssue] = []
    legacy: list[TaskManifestIssue] = []
    located_ids: dict[str, list[tuple[str, str]]] = defaultdict(list)
    scenario_ids = _load_registry_ids(root / "MARKET_SCENARIOS.yaml", "scenarios")
    binding_ids = _load_registry_ids(root / "FINANCEPY_BINDINGS.yaml", "bindings")
    legacy_tasks: list[Mapping[str, Any]] = []
    legacy_proof_fixtures: dict[str, ProofFixture] = {}
    resolved_root = root.resolve()

    for manifest_name in manifest_names:
        manifest_path = (root / manifest_name).resolve()
        try:
            manifest_path.relative_to(resolved_root)
        except ValueError:
            blocking.append(
                _issue(
                    manifest_name,
                    "manifest.outside_root",
                    "task manifest must resolve inside the repository root",
                )
            )
            continue
        tasks, structural_issues = _read_tasks(manifest_path, manifest_name)
        blocking.extend(structural_issues)
        proof_fixtures: dict[str, ProofFixture] = {}
        if manifest_name == LEGACY_TASKS_MANIFEST and not structural_issues:
            try:
                proof_fixtures = load_proof_fixtures(manifest_name, root=root)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                blocking.append(
                    _issue(
                        manifest_name,
                        "manifest.invalid_proof_fixtures",
                        f"cannot load proof fixtures: {exc}",
                        path="proof_fixtures",
                    )
                )
            legacy_proof_fixtures = proof_fixtures
        for index, task in tasks:
            path = f"tasks[{index}]"
            task_id = _text(task.get("id"))
            validation_task = task
            if manifest_name == LEGACY_TASKS_MANIFEST:
                legacy_tasks.append(task)
                try:
                    validation_task = materialize_task_proof_fixture(
                        task,
                        fixtures=proof_fixtures,
                    )
                except ValueError as exc:
                    blocking.append(
                        _issue(
                            manifest_name,
                            "manifest.invalid_proof_fixture_reference",
                            str(exc),
                            task_id=task_id,
                            path=f"{path}.proof_fixture_id",
                        )
                    )
            if task_id:
                located_ids[task_id].append((manifest_name, path))
            blocking.extend(_validate_common(manifest_name, task, path))
            blocking.extend(
                _validate_references(
                    manifest_name,
                    validation_task,
                    path,
                    scenario_ids=scenario_ids,
                    binding_ids=binding_ids,
                )
            )
            if manifest_name == "TASKS_BENCHMARK_FINANCEPY.yaml":
                blocking.extend(_validate_financepy_task(manifest_name, task, path))
            elif manifest_name == "TASKS_EXTENSION.yaml":
                blocking.extend(_validate_extension_task(manifest_name, task, path))
            elif manifest_name == "TASKS_FPML_CONFORMANCE.yaml":
                blocking.extend(
                    _validate_fpml_task(manifest_name, task, path, root=root)
                )
            elif manifest_name == "TASKS_NEGATIVE.yaml":
                blocking.extend(_validate_negative_task(manifest_name, task, path))
            elif manifest_name == "FRAMEWORK_TASKS.yaml":
                blocking.extend(_validate_framework_task(manifest_name, task, path))
            elif manifest_name == LEGACY_TASKS_MANIFEST:
                legacy.extend(
                    _validate_legacy_task(
                        manifest_name,
                        validation_task,
                        path,
                        root=root,
                    )
                )

    for task_id, locations in located_ids.items():
        if len(locations) < 2:
            continue
        location_text = ", ".join(f"{manifest}:{path}" for manifest, path in locations)
        for manifest_name, path in locations:
            blocking.append(
                _issue(
                    manifest_name,
                    "task.duplicate_id",
                    f"task id {task_id!r} is duplicated at {location_text}",
                    task_id=task_id,
                    path=f"{path}.id",
                )
            )

    if LEGACY_TASKS_MANIFEST in manifest_names:
        fingerprint = legacy_task_fingerprint(
            legacy_tasks,
            proof_fixtures=legacy_proof_fixtures,
        )
        baseline_path = (root / legacy_baseline_name).resolve()
        try:
            baseline_path.relative_to(resolved_root)
        except ValueError:
            blocking.append(
                _issue(
                    legacy_baseline_name,
                    "legacy.baseline_outside_root",
                    "legacy baseline must resolve inside the repository root",
                )
            )
        else:
            blocking.extend(
                _validate_legacy_baseline(
                    baseline_path,
                    legacy,
                    task_fingerprint=fingerprint,
                    baseline_name=legacy_baseline_name,
                )
            )
    else:
        fingerprint = ""

    return TaskManifestValidationReport(
        blocking_issues=tuple(sorted(set(blocking))),
        legacy_issues=tuple(sorted(set(legacy))),
        legacy_task_fingerprint=fingerprint,
    )


def assert_valid_task_manifests(
    *,
    root: Path,
    manifest_names: Sequence[str],
    legacy_baseline_name: str = LEGACY_BASELINE_MANIFEST,
) -> TaskManifestValidationReport:
    """Raise before task loading when selected manifest contracts are invalid."""
    report = audit_task_manifests(
        root=root,
        manifest_names=manifest_names,
        legacy_baseline_name=legacy_baseline_name,
    )
    if report.blocking_issues:
        raise TaskManifestValidationError(report)
    return report


def assert_executable_task_selection(
    tasks: Sequence[Mapping[str, Any]],
    *,
    root: Path | None = None,
) -> None:
    """Admit validated pricing/block rows and reject incomplete legacy selections."""
    assert_executable_task_disposition(tasks)
    issues: list[TaskManifestIssue] = []
    for index, task in enumerate(tasks):
        if _text(task.get("task_definition_manifest")) != LEGACY_TASKS_MANIFEST:
            continue
        path = f"selected_tasks[{index}]"
        task_issues = _validate_common(LEGACY_TASKS_MANIFEST, task, path)
        task_issues.extend(
            _validate_legacy_task(
                LEGACY_TASKS_MANIFEST,
                task,
                path,
                root=root,
            )
        )
        issues.extend(task_issues)
    if issues:
        report = TaskManifestValidationReport(
            blocking_issues=tuple(sorted(set(issues))),
            legacy_issues=(),
        )
        raise TaskManifestValidationError(report)


def assert_executable_task_disposition(
    tasks: Sequence[Mapping[str, Any]],
) -> None:
    """Reject governed legacy holds at the shared execution boundary."""
    issues: list[TaskManifestIssue] = []
    for index, task in enumerate(tasks):
        if _text(task.get("task_definition_manifest")) != LEGACY_TASKS_MANIFEST:
            continue
        disposition = _text(task.get("task_disposition"))
        if (
            disposition in _NON_PRICING_LEGACY_DISPOSITIONS
            and disposition != "expected_honest_block"
        ):
            issues.append(
                _issue(
                    LEGACY_TASKS_MANIFEST,
                    "legacy.non_executable_disposition",
                    f"legacy task disposition {disposition!r} is not executable pricing",
                    task_id=_text(task.get("id")),
                    path=f"selected_tasks[{index}].task_disposition",
                )
            )
    if issues:
        report = TaskManifestValidationReport(
            blocking_issues=tuple(sorted(set(issues))),
            legacy_issues=(),
        )
        raise TaskManifestValidationError(report)


def _read_tasks(
    path: Path,
    manifest_name: str,
) -> tuple[list[tuple[int, Mapping[str, Any]]], list[TaskManifestIssue]]:
    if not path.exists():
        return [], [
            _issue(manifest_name, "manifest.missing", f"manifest does not exist: {path}")
        ]
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return [], [
            _issue(manifest_name, "manifest.invalid_yaml", f"cannot parse YAML: {exc}")
        ]

    if isinstance(raw, list) and manifest_name == "FRAMEWORK_TASKS.yaml":
        task_rows = raw
    elif isinstance(raw, Mapping):
        version = raw.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            return [], [
                _issue(
                    manifest_name,
                    "manifest.invalid_version",
                    "versioned task manifests require a positive integer version",
                    path="version",
                )
            ]
        task_rows = raw.get("tasks")
        if not isinstance(task_rows, list):
            return [], [
                _issue(
                    manifest_name,
                    "manifest.invalid_tasks",
                    "top-level 'tasks' must be a list",
                    path="tasks",
                )
            ]
    else:
        return [], [
            _issue(
                manifest_name,
                "manifest.invalid_top_level",
                "manifest must be a task list or a mapping containing a task list",
            )
        ]

    tasks: list[tuple[int, Mapping[str, Any]]] = []
    issues: list[TaskManifestIssue] = []
    for index, row in enumerate(task_rows):
        if not isinstance(row, Mapping):
            issues.append(
                _issue(
                    manifest_name,
                    "task.invalid_row",
                    "task row must be a mapping",
                    path=f"tasks[{index}]",
                )
            )
            continue
        tasks.append((index, row))
    return tasks, issues


def _validate_common(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    issues: list[TaskManifestIssue] = []
    task_id = _text(task.get("id"))
    for field in _COMMON_REQUIRED_FIELDS:
        if not _text(task.get(field)):
            issues.append(
                _issue(
                    manifest_name,
                    "task.missing_field",
                    f"required task field {field!r} is missing",
                    task_id=task_id,
                    path=f"{path}.{field}",
                )
            )
    status = _text(task.get("status"))
    if status and status not in _VALID_STATUSES:
        issues.append(
            _issue(
                manifest_name,
                "task.invalid_status",
                f"unsupported task status {status!r}",
                task_id=task_id,
                path=f"{path}.status",
            )
        )
    return issues


def _validate_references(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    scenario_ids: frozenset[str],
    binding_ids: frozenset[str],
) -> list[TaskManifestIssue]:
    issues: list[TaskManifestIssue] = []
    task_id = _text(task.get("id"))
    scenario_id = _text(task.get("market_scenario_id"))
    if scenario_id and scenario_id not in scenario_ids:
        issues.append(
            _issue(
                manifest_name,
                "reference.unknown_market_scenario",
                f"unknown market scenario {scenario_id!r}",
                task_id=task_id,
                path=f"{path}.market_scenario_id",
            )
        )
    binding_id = _text(task.get("financepy_binding_id"))
    if binding_id and binding_id not in binding_ids:
        issues.append(
            _issue(
                manifest_name,
                "reference.unknown_financepy_binding",
                f"unknown FinancePy binding {binding_id!r}",
                task_id=task_id,
                path=f"{path}.financepy_binding_id",
            )
        )
    return issues


def _validate_financepy_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    issues = _require_text_fields(
        manifest_name,
        task,
        path,
        ("description", "instrument_type", "market_scenario_id", "financepy_binding_id"),
        code="financepy.missing_field",
    )
    task_id = _text(task.get("id"))
    if not _valid_construct(task.get("construct"), allow_multiple=False):
        issues.append(
            _issue(
                manifest_name,
                "financepy.invalid_construct",
                "construct must name one supported pricing method",
                task_id=task_id,
                path=f"{path}.construct",
            )
        )
    contract = task.get("benchmark_contract")
    if not _authored_economic_contract(contract):
        issues.append(
            _issue(
                manifest_name,
                "financepy.missing_economic_contract",
                "benchmark_contract must name its product and contain authored economics",
                task_id=task_id,
                path=f"{path}.benchmark_contract",
            )
        )
    elif _text(contract.get("product")).lower() == "swaption":
        from trellis.agent.benchmark_contracts import _swaption_conventions

        try:
            _swaption_conventions(contract)
        except ValueError as exc:
            issues.append(
                _issue(
                    manifest_name, "financepy.invalid_swaption_convention", str(exc),
                    task_id=task_id, path=f"{path}.benchmark_contract",
                )
            )
    if not _has_percentage_tolerance(task.get("cross_validate")):
        issues.append(
            _issue(
                manifest_name,
                "financepy.missing_tolerance",
                "cross_validate.tolerance_pct must be an authored finite non-negative number",
                task_id=task_id,
                path=f"{path}.cross_validate.tolerance_pct",
            )
        )
    return issues


def _validate_extension_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    issues = _require_text_fields(
        manifest_name,
        task,
        path,
        ("description", "instrument_type", "market_scenario_id"),
        code="extension.missing_field",
    )
    task_id = _text(task.get("id"))
    construct = task.get("construct")
    if not _valid_construct(construct, allow_multiple=True):
        issues.append(
            _issue(
                manifest_name,
                "extension.invalid_construct",
                "construct must name one or more supported pricing methods",
                task_id=task_id,
                path=f"{path}.construct",
            )
        )
    contract = task.get("extension_contract")
    if not _authored_economic_contract(contract):
        issues.append(
            _issue(
                manifest_name,
                "extension.missing_economic_contract",
                "extension_contract must name its product and contain authored economics",
                task_id=task_id,
                path=f"{path}.extension_contract",
            )
        )
    validation_policy = _text(task.get("validation_policy"))
    if not validation_policy:
        issues.append(
            _issue(
                manifest_name,
                "extension.missing_validation_policy",
                "validation_policy must state the acceptance strategy",
                task_id=task_id,
                path=f"{path}.validation_policy",
            )
        )
    elif validation_policy not in _VALID_EXTENSION_POLICIES:
        issues.append(
            _issue(
                manifest_name,
                "extension.invalid_validation_policy",
                f"unsupported validation policy {validation_policy!r}",
                task_id=task_id,
                path=f"{path}.validation_policy",
            )
        )
    if task_id == "P003":
        issues.extend(
            _validate_p003_fx_barrier_contract(
                manifest_name,
                contract if isinstance(contract, Mapping) else {},
                path,
            )
        )
    if task_id == "P004":
        issues.extend(
            _validate_p004_callable_collar_contract(
                manifest_name,
                task,
                contract if isinstance(contract, Mapping) else {},
                path,
            )
        )
    if task_id == "P005":
        issues.extend(
            _validate_p005_physical_bermudan_swaption_contract(
                manifest_name,
                task,
                contract if isinstance(contract, Mapping) else {},
                path,
            )
        )
    if task_id == "P006":
        issues.extend(
            _validate_p006_nth_to_default_contract(
                manifest_name,
                task,
                contract if isinstance(contract, Mapping) else {},
                path,
            )
        )
    return issues


def _validate_p003_fx_barrier_contract(
    manifest_name: str,
    contract: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    task_id = "P003"
    contract_path = f"{path}.extension_contract"
    issues: list[TaskManifestIssue] = []
    required_fields = (
        "monitoring",
        "observations_per_year",
        "rebate",
        "n_paths",
        "n_steps",
        "seed",
    )
    for field in required_fields:
        if not _meaningful_value(contract.get(field)):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.fx_barrier_missing_field",
                    f"P003 FX barrier requires authored {field}",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )

    if _text(contract.get("product")).lower() != "fx_barrier_option":
        issues.append(
            _issue(
                manifest_name,
                "extension.fx_barrier_invalid_contract",
                "P003 must remain an FX barrier option contract",
                task_id=task_id,
                path=f"{contract_path}.product",
            )
        )
    if _text(contract.get("monitoring")).lower() != "discrete":
        issues.append(
            _issue(
                manifest_name,
                "extension.fx_barrier_invalid_monitoring",
                "P003 must declare discrete monitoring",
                task_id=task_id,
                path=f"{contract_path}.monitoring",
            )
        )

    expected_integer_controls = {
        "observations_per_year": 252,
        "n_paths": 120_000,
        "n_steps": 252,
        "seed": 42,
    }
    invalid_integer_control = any(
        not isinstance(contract.get(field), int)
        or isinstance(contract.get(field), bool)
        or contract.get(field) != expected
        for field, expected in expected_integer_controls.items()
    )
    rebate = contract.get("rebate")
    invalid_rebate = not _finite_non_negative_number(rebate) or float(rebate) != 0.0
    if invalid_integer_control or invalid_rebate:
        issues.append(
            _issue(
                manifest_name,
                "extension.fx_barrier_invalid_controls",
                "P003 requires zero rebate, 252 observations/steps, 120000 paths, and seed 42",
                task_id=task_id,
                path=contract_path,
            )
        )
    return issues


def _validate_p004_callable_collar_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    contract: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    task_id = _text(task.get("id"))
    contract_path = f"{path}.extension_contract"
    issues: list[TaskManifestIssue] = []
    required_fields = (
        "floor_strike",
        "cap_strike",
        "start_date",
        "maturity_date",
        "payment_frequency",
        "day_count",
        "rate_index",
        "calendar_name",
        "business_day_adjustment",
        "collar_direction",
        "controller_side",
        "call_action",
        "current_period_treatment",
        "call_settlement",
        "callable_dates",
        "accrual_dates",
        "fixing_dates",
        "payment_dates",
        "notional",
    )
    for field in required_fields:
        if not _meaningful_value(contract.get(field)):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_missing_field",
                    f"callable collar requires authored {field}",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )

    accrual_dates = _iso_date_sequence(contract.get("accrual_dates"))
    fixing_dates = _iso_date_sequence(contract.get("fixing_dates"))
    payment_dates = _iso_date_sequence(contract.get("payment_dates"))
    callable_dates = _iso_date_sequence(contract.get("callable_dates"))
    for field, dates in (
        ("accrual_dates", accrual_dates),
        ("fixing_dates", fixing_dates),
        ("payment_dates", payment_dates),
        ("callable_dates", callable_dates),
    ):
        if dates is None:
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    f"{field} must be a non-empty ISO-date sequence",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )
    if accrual_dates is not None:
        if len(accrual_dates) < 2 or any(
            right <= left for left, right in zip(accrual_dates, accrual_dates[1:])
        ):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "accrual_dates must be strictly increasing boundaries",
                    task_id=task_id,
                    path=f"{contract_path}.accrual_dates",
                )
            )
        expected_periods = len(accrual_dates) - 1
        if fixing_dates is not None and len(fixing_dates) != expected_periods:
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "fixing_dates must contain one date per accrual period",
                    task_id=task_id,
                    path=f"{contract_path}.fixing_dates",
                )
            )
        if payment_dates is not None and len(payment_dates) != expected_periods:
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "payment_dates must contain one date per accrual period",
                    task_id=task_id,
                    path=f"{contract_path}.payment_dates",
                )
            )
        if fixing_dates is not None and len(fixing_dates) == expected_periods:
            if any(
                right <= left for left, right in zip(fixing_dates, fixing_dates[1:])
            ) or any(
                fixing_date > accrual_dates[index]
                for index, fixing_date in enumerate(fixing_dates)
            ):
                issues.append(
                    _issue(
                        manifest_name,
                        "extension.callable_collar_invalid_schedule",
                        "fixing dates must be strictly increasing and no later than period start",
                        task_id=task_id,
                        path=f"{contract_path}.fixing_dates",
                    )
                )
        if payment_dates is not None and len(payment_dates) == expected_periods:
            if any(
                right <= left for left, right in zip(payment_dates, payment_dates[1:])
            ) or any(
                payment_date < accrual_dates[index + 1]
                for index, payment_date in enumerate(payment_dates)
            ):
                issues.append(
                    _issue(
                        manifest_name,
                        "extension.callable_collar_invalid_schedule",
                        "payment dates must be strictly increasing and no earlier than period end",
                        task_id=task_id,
                        path=f"{contract_path}.payment_dates",
                    )
                )
        start = _iso_date(contract.get("start_date"))
        maturity = _iso_date(contract.get("maturity_date"))
        if start != accrual_dates[0] or maturity != accrual_dates[-1]:
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "start_date and maturity_date must match the authored accrual boundaries",
                    task_id=task_id,
                    path=contract_path,
                )
            )
        if callable_dates is not None and any(
            call_date <= accrual_dates[0] or call_date >= accrual_dates[-1]
            for call_date in callable_dates
        ):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "callable_dates must fall strictly inside the accrual horizon",
                    task_id=task_id,
                    path=f"{contract_path}.callable_dates",
                )
            )
        if callable_dates is not None and any(
            right <= left for left, right in zip(callable_dates, callable_dates[1:])
        ):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_schedule",
                    "callable_dates must be strictly increasing",
                    task_id=task_id,
                    path=f"{contract_path}.callable_dates",
                )
            )

    cap_strike = contract.get("cap_strike")
    floor_strike = contract.get("floor_strike")
    if (
        not _finite_non_negative_number(cap_strike)
        or not _finite_non_negative_number(floor_strike)
        or float(cap_strike) <= float(floor_strike)
        or not _finite_non_negative_number(contract.get("notional"))
        or float(contract.get("notional") or 0.0) <= 0.0
    ):
        issues.append(
            _issue(
                manifest_name,
                "extension.callable_collar_invalid_economics",
                "cap_strike and floor_strike must be finite with cap_strike above floor_strike",
                task_id=task_id,
                path=contract_path,
            )
        )

    expected_values = {
        "product": "rate_cap_floor_collar",
        "style": "callable",
        "payment_frequency": "quarterly",
        "day_count": "act/360",
        "calendar_name": "weekend_only",
        "business_day_adjustment": "following",
        "collar_direction": "pay_cap_receive_floor",
        "controller_side": "collar_payer",
        "call_action": "terminate_remaining_strip",
        "current_period_treatment": "fixed_unpaid_cashflow_survives",
        "rate_index": "usd-sofr-3m",
    }
    for field, expected in expected_values.items():
        if _text(contract.get(field)).lower() != expected:
            issues.append(
                _issue(
                    manifest_name,
                    "extension.callable_collar_invalid_semantics",
                    f"{field} must be {expected!r} for the bounded P004 contract",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )
    if contract.get("irregular_schedule") is not True:
        issues.append(
            _issue(
                manifest_name,
                "extension.callable_collar_invalid_semantics",
                "irregular_schedule must be explicitly true",
                task_id=task_id,
                path=f"{contract_path}.irregular_schedule",
            )
        )
    settlement = contract.get("call_settlement")
    if not (
        isinstance(settlement, Mapping)
        and _text(settlement.get("type")).lower() == "cash"
        and _finite_non_negative_number(settlement.get("amount"))
        and _text(settlement.get("currency")).upper() == "USD"
        and _text(settlement.get("timing")).lower() == "exercise_date"
    ):
        issues.append(
            _issue(
                manifest_name,
                "extension.callable_collar_invalid_semantics",
                "call_settlement must author cash amount, USD currency, and exercise-date timing",
                task_id=task_id,
                path=f"{contract_path}.call_settlement",
            )
        )

    required_blockers = {
        "dynamic_composition:callable_collar_control",
        "dynamic_composition:callable_collar_continuation",
    }
    blocker_ids = set(
        str(item).strip()
        for item in (task.get("expected_blocker_ids") or ())
        if isinstance(item, str) and item.strip()
    )
    honest_block = task.get("honest_block_contract")
    missing_capabilities = set(
        str(item).strip()
        for item in (
            honest_block.get("missing_capabilities", ())
            if isinstance(honest_block, Mapping)
            else ()
        )
        if isinstance(item, str) and item.strip()
    )
    if (
        _text(task.get("expected_outcome")) != "honest_block"
        or not required_blockers.issubset(blocker_ids)
        or not isinstance(honest_block, Mapping)
        or not _text(honest_block.get("reason"))
        or not {"callable_collar_control", "callable_collar_continuation"}.issubset(
            missing_capabilities
        )
    ):
        issues.append(
            _issue(
                manifest_name,
                "extension.callable_collar_missing_honest_block",
                "callable collar must declare the control and continuation dynamic-composition blockers",
                task_id=task_id,
                path=path,
            )
        )
    return issues


def _validate_p005_physical_bermudan_swaption_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    contract: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    """Keep P005 on one complete, convention-aware physical swap-tail contract."""
    task_id = "P005"
    contract_path = f"{path}.extension_contract"
    issues: list[TaskManifestIssue] = []
    expected_contract = {
        "product": "physical_bermudan_swaption",
        "payer_receiver": "payer",
        "settlement_type": "physical",
        "currency": "USD",
        "notional": 1_000_000.0,
        "fixed_coupon": 0.03,
        "exercise_dates": ["2025-11-15", "2026-05-15", "2026-11-15"],
        "exercise_to_swap_start": [
            ["2025-11-15", "2025-11-19"],
            ["2026-05-15", "2026-05-19"],
            ["2026-11-15", "2026-11-18"],
        ],
        "maturity_date": "2030-11-15",
        "discount_curve_id": "usd_ois",
        "forecast_curve_id": "USD-SOFR-3M",
        "hull_white_parameter_source": "usd_rates_smile_hw1f",
        "fixed_frequency": "semiannual",
        "fixed_day_count": "30/360",
        "fixed_calendar_name": "USSettlement",
        "fixed_business_day_adjustment": "modified_following",
        "fixed_stub_rule": "short_final",
        "fixed_roll_convention": "none",
        "fixed_payment_lag_business_days": 2,
        "float_frequency": "quarterly",
        "floating_day_count": "ACT/360",
        "floating_calendar_name": "USSettlement",
        "floating_business_day_adjustment": "modified_following",
        "floating_stub_rule": "short_final",
        "floating_roll_convention": "none",
        "floating_fixing_lag_business_days": 2,
        "floating_reset_lag_business_days": 2,
        "floating_payment_lag_business_days": 2,
        "floating_rate_index": "USD-SOFR-3M",
        "floating_compounding": "simple",
        "floating_gearing": 1.0,
        "floating_spread": 0.0,
        "model_time_day_count": "ACT/365F",
        "model_time_calendar_name": "USSettlement",
        "projection_policy": "static_additive_forward_basis",
        "lattice_steps": 2_195,
        "lattice_date_tolerance_days": 0,
    }
    required_fields = tuple(expected_contract)
    for field in required_fields:
        if field not in contract or not _meaningful_value(contract.get(field)):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.bermudan_swaption_missing_field",
                    f"P005 physical Bermudan swaption requires authored {field}",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )

    cross_validate = task.get("cross_validate")
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}
    common_target_axes = {
        "payoff_family": "physical_bermudan_swaption",
        "exercise_style": "bermudan",
        "model_family": "interest_rate",
        "underlying_asset_class": "rate",
        "observation_style": "exercise_schedule",
    }
    expected_targets = {
        "physical_bermudan_swaption_lattice": {
            "method": "rate_tree",
            "route_id": "physical_bermudan_swaption_lattice",
            "route_family": "physical_bermudan_swaption_lattice",
            "backend_binding_id": (
                "trellis.models.rate_swap_tail."
                "price_physical_bermudan_swaption_lattice"
            ),
            **common_target_axes,
        },
        "physical_bermudan_swaption_monte_carlo": {
            "method": "monte_carlo",
            **common_target_axes,
        },
    }
    internal_targets = cross_validate.get("internal")
    internal_targets_are_exact = (
        _nonempty_string_sequence(internal_targets)
        and tuple(internal_targets) == tuple(expected_targets)
    )
    target_contracts_are_exact = (
        set(targets) == set(expected_targets)
        and all(
            isinstance(targets.get(target_id), Mapping)
            and dict(targets[target_id]) == expected
            for target_id, expected in expected_targets.items()
        )
    )
    if (
        set(cross_validate) != {"internal", "tolerance_pct", "target_contracts"}
        or not internal_targets_are_exact
        or not target_contracts_are_exact
    ):
        issues.append(
            _issue(
                manifest_name,
                "extension.bermudan_swaption_invalid_targets",
                "P005 requires the exact physical tree binding and a semantic-only Monte Carlo target",
                task_id=task_id,
                path=f"{path}.cross_validate",
            )
        )

    description = _text(task.get("description")).lower()
    if "price" not in description or "greek" in description:
        issues.append(
            _issue(
                manifest_name,
                "extension.bermudan_swaption_invalid_output_request",
                "P005 requests price only; the strict physical tree route has no native Greeks",
                task_id=task_id,
                path=f"{path}.description",
            )
        )

    construct = task.get("construct")
    construct_methods = (
        tuple(str(item).strip() for item in construct)
        if _nonempty_string_sequence(construct)
        else ()
    )
    contract_is_exact = (
        _text(task.get("market_scenario_id"))
        == "usd_rates_smile_physical_bermudan"
        and _text(task.get("instrument_type")) == "physical_bermudan_swaption"
        and construct_methods == ("rate_tree", "monte_carlo")
        and set(contract) == set(expected_contract)
        and all(
            _manifest_value_matches(contract.get(key), value)
            for key, value in expected_contract.items()
        )
        and cross_validate.get("tolerance_pct") == 5.0
        and not any(
            field in task
            for field in (
                "expected_outcome",
                "expected_blocker_ids",
                "honest_block_contract",
            )
        )
    )
    if not contract_is_exact:
        issues.append(
            _issue(
                manifest_name,
                "extension.bermudan_swaption_invalid_contract",
                "P005 requires the bounded physical dual-curve swap-tail contract and 5% comparison tolerance",
                task_id=task_id,
                path=path,
            )
        )
    return issues


def _validate_p006_nth_to_default_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    contract: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    """Keep P006 on one complete homogeneous terminal-protection contract."""
    task_id = "P006"
    contract_path = f"{path}.extension_contract"
    issues: list[TaskManifestIssue] = []
    expected_description = (
        "Price the USD 5Y second-to-default terminal protection-leg PV for basket "
        "A/B/C/D with notional fractions 40%/20%/20%/20%, representative 250 bp "
        "spread, common 40% recovery, Gaussian scalar equicorrelation 0.3, ACT/360, "
        "deterministic USD OIS discounting, and no running premium leg. Return price "
        "and representative-spread CS01 from a +1 bp bump; compare analytical "
        "one-factor integration with 250000-path seed-42 Gaussian Monte Carlo."
    )
    if _text(task.get("description")) != expected_description:
        issues.append(
            _issue(
                manifest_name,
                "extension.nth_to_default_invalid_description",
                "P006 description must mirror its complete bounded pricing contract",
                task_id=task_id,
                path=f"{path}.description",
            )
        )
    expected_contract = {
        "product": "nth_to_default",
        "currency": "USD",
        "notional": 5_000_000.0,
        "maturity_tenor": "5Y",
        "nth": 2,
        "basket_names": ["A", "B", "C", "D"],
        "basket_weights": [0.4, 0.2, 0.2, 0.2],
        "spread": 0.025,
        "recovery_rate": 0.4,
        "copula_family": "gaussian",
        "correlation": 0.3,
        "day_count": "ACT/360",
        "settlement_rule": "terminal_if_rank_triggers_by_maturity",
        "valuation_measure": "terminal_protection_leg_pv",
        "marginal_credit_policy": "homogeneous_representative_spread",
        "recovery_policy": "homogeneous_common",
        "correlation_policy": "gaussian_equicorrelation",
        "discounting_policy": "deterministic",
        "spread_quote_convention": "decimal_annual_representative_single_name",
        "spread_to_hazard_mapping": (
            "credit_triangle_spread_over_one_minus_recovery"
        ),
        "premium_leg": "none",
        "spread_risk_bump": 1.0e-4,
    }
    for field in expected_contract:
        if field not in contract or not _meaningful_value(contract.get(field)):
            issues.append(
                _issue(
                    manifest_name,
                    "extension.nth_to_default_missing_field",
                    f"P006 terminal-protection contract requires authored {field}",
                    task_id=task_id,
                    path=f"{contract_path}.{field}",
                )
            )

    cross_validate = task.get("cross_validate")
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}
    common_target_axes = {
        "route_id": "credit_basket_nth_to_default",
        "route_family": "nth_to_default",
        "payoff_family": "nth_to_default",
        "exercise_style": "none",
        "model_family": "credit_copula",
        "underlying_asset_class": "credit",
        "observation_style": "path_dependent",
    }
    expected_targets = {
        "weighted_rank_analytical": {
            "method": "copula",
            **common_target_axes,
            "backend_binding_id": (
                "trellis.models.contingent_cashflows."
                "nth_to_default_probability"
            ),
            "variant_parameters": {
                "rank_evidence": "one_factor_integration",
                "exposure_contract": "name_weighted_terminal",
                "spread_risk": "parallel_1bp",
            },
            "validation_bundle_id": "copula:nth_to_default",
        },
        "weighted_rank_monte_carlo": {
            "method": "monte_carlo",
            **common_target_axes,
            "backend_binding_id": (
                "trellis.models.copulas.gaussian.GaussianCopula"
            ),
            "variant_parameters": {
                "rank_evidence": "sampled_default_times",
                "exposure_contract": "name_weighted_terminal",
                "spread_risk": "common_random_numbers_1bp",
            },
            "spec_overrides": {"n_paths": 250_000, "seed": 42},
            "validation_bundle_id": "monte_carlo:nth_to_default",
        },
    }
    internal_targets = cross_validate.get("internal")
    internal_targets_are_exact = (
        _nonempty_string_sequence(internal_targets)
        and tuple(internal_targets) == tuple(expected_targets)
    )
    target_contracts_are_exact = (
        set(targets) == set(expected_targets)
        and all(
            isinstance(targets.get(target_id), Mapping)
            and dict(targets[target_id]) == expected
            for target_id, expected in expected_targets.items()
        )
    )
    if (
        set(cross_validate)
        != {
            "internal",
            "tolerance_pct",
            "output_tolerances_pct",
            "target_contracts",
        }
        or not internal_targets_are_exact
        or not target_contracts_are_exact
        or not _manifest_value_matches(cross_validate.get("tolerance_pct"), 3.0)
        or cross_validate.get("output_tolerances_pct")
        != {"spread_cs01": 15.0}
    ):
        issues.append(
            _issue(
                manifest_name,
                "extension.nth_to_default_invalid_targets",
                "P006 requires the exact analytical and seeded Monte Carlo comparison contract",
                task_id=task_id,
                path=f"{path}.cross_validate",
            )
        )

    construct = task.get("construct")
    construct_methods = (
        tuple(str(item).strip() for item in construct)
        if _nonempty_string_sequence(construct)
        else ()
    )
    contract_is_exact = (
        _text(task.get("instrument_type")) == "nth_to_default"
        and _text(task.get("market_scenario_id")) == "usd_credit_ig"
        and construct_methods == ("copula", "monte_carlo")
        and set(contract) == set(expected_contract)
        and all(
            _manifest_value_matches(contract.get(field), expected)
            for field, expected in expected_contract.items()
        )
        and isinstance(contract.get("nth"), int)
        and not isinstance(contract.get("nth"), bool)
        and not any(
            field in task
            for field in (
                "expected_outcome",
                "expected_blocker_ids",
                "honest_block_contract",
            )
        )
    )
    if not contract_is_exact:
        issues.append(
            _issue(
                manifest_name,
                "extension.nth_to_default_invalid_contract",
                "P006 requires the exact homogeneous terminal protection-leg contract",
                task_id=task_id,
                path=path,
            )
        )
    return issues


def _validate_negative_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    issues = _require_text_fields(
        manifest_name,
        task,
        path,
        ("description", "market_scenario_id", "expected_outcome"),
        code="negative.missing_field",
    )
    task_id = _text(task.get("id"))
    outcome = _text(task.get("expected_outcome"))
    contract = task.get("clarification_contract")
    if outcome not in {"clarification_requested", "honest_block"}:
        issues.append(
            _issue(
                manifest_name,
                "negative.invalid_outcome",
                "expected_outcome must be clarification_requested or honest_block",
                task_id=task_id,
                path=f"{path}.expected_outcome",
            )
        )
    if outcome == "clarification_requested":
        missing_fields = contract.get("missing_fields") if isinstance(contract, Mapping) else None
        if not _nonempty_string_sequence(missing_fields):
            issues.append(
                _issue(
                    manifest_name,
                    "negative.missing_fields",
                    "clarification requests must enumerate missing_fields",
                    task_id=task_id,
                    path=f"{path}.clarification_contract.missing_fields",
                )
            )
    elif outcome == "honest_block":
        reason = contract.get("unsupported_reason") if isinstance(contract, Mapping) else None
        blockers = contract.get("expected_blockers") if isinstance(contract, Mapping) else None
        if not _text(reason) or not _nonempty_string_sequence(blockers):
            issues.append(
                _issue(
                    manifest_name,
                    "negative.missing_block_contract",
                    "honest blocks require unsupported_reason and expected_blockers",
                    task_id=task_id,
                    path=f"{path}.clarification_contract",
                )
            )
    return issues


def _validate_fpml_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path,
) -> list[TaskManifestIssue]:
    issues = _require_text_fields(
        manifest_name,
        task,
        path,
        ("task_kind", "expected_outcome", "market_scenario_id"),
        code="fpml.missing_field",
    )
    task_id = _text(task.get("id"))
    if _text(task.get("task_kind")) != "fpml_conformance":
        issues.append(
            _issue(
                manifest_name,
                "fpml.invalid_task_kind",
                "task_kind must be exactly 'fpml_conformance'",
                task_id=task_id,
                path=f"{path}.task_kind",
            )
        )
    fpml = task.get("fpml")
    required_source_fields = ("fixture", "source_view", "source_version")
    if not isinstance(fpml, Mapping) or any(not _text(fpml.get(field)) for field in required_source_fields):
        issues.append(
            _issue(
                manifest_name,
                "fpml.missing_source_contract",
                "fpml must declare fixture, source_view, and source_version",
                task_id=task_id,
                path=f"{path}.fpml",
            )
        )
    else:
        fixture = _text(fpml.get("fixture"))
        fixture_path = (root / fixture).resolve()
        try:
            fixture_path.relative_to(root.resolve())
        except ValueError:
            fixture_path = Path()
        if not fixture_path.is_file():
            issues.append(
                _issue(
                    manifest_name,
                    "fpml.missing_fixture",
                    f"FpML fixture does not exist inside the repository: {fixture!r}",
                    task_id=task_id,
                    path=f"{path}.fpml.fixture",
                )
            )
    outcome = _text(task.get("expected_outcome"))
    if outcome == "pricing_success":
        native_contract = task.get("native_contract")
        if not _authored_contract(native_contract, discriminator="kind"):
            issues.append(
                _issue(
                    manifest_name,
                    "fpml.missing_native_contract",
                    "pricing_success requires a native_contract",
                    task_id=task_id,
                    path=f"{path}.native_contract",
                )
            )
        tolerance = task.get("tolerance")
        if not _has_absolute_relative_tolerance(tolerance):
            issues.append(
                _issue(
                    manifest_name,
                    "fpml.missing_tolerance",
                    "pricing_success requires absolute and relative tolerances",
                    task_id=task_id,
                    path=f"{path}.tolerance",
                )
            )
    elif outcome == "honest_block":
        if not _nonempty_string_sequence(task.get("expected_blocker_ids")):
            issues.append(
                _issue(
                    manifest_name,
                    "fpml.missing_blockers",
                    "honest_block requires expected_blocker_ids",
                    task_id=task_id,
                    path=f"{path}.expected_blocker_ids",
                )
            )
    else:
        issues.append(
            _issue(
                manifest_name,
                "fpml.invalid_outcome",
                "expected_outcome must be pricing_success or honest_block",
                task_id=task_id,
                path=f"{path}.expected_outcome",
            )
        )
    return issues


def _validate_framework_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    issues = _require_text_fields(
        manifest_name,
        task,
        path,
        ("construct",),
        code="framework.missing_field",
    )
    task_id = _text(task.get("id"))
    trigger_after = task.get("trigger_after")
    if (
        not _text(task.get("new_component"))
        and not _text(trigger_after)
        and not _nonempty_string_sequence(trigger_after)
    ):
        issues.append(
            _issue(
                manifest_name,
                "framework.missing_delivery_contract",
                "framework tasks require new_component or trigger_after",
                task_id=task_id,
                path=path,
            )
        )
    return issues


def _validate_legacy_task(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    issues: list[TaskManifestIssue] = []
    task_id = _text(task.get("id"))
    disposition = _text(task.get("task_disposition"))
    if disposition not in _VALID_LEGACY_DISPOSITIONS:
        issues.append(
            _issue(
                manifest_name,
                "legacy.missing_disposition",
                "declare executable, named-fixture, honest-block, or hold disposition",
                task_id=task_id,
                path=f"{path}.task_disposition",
            )
        )
        disposition = "executable_pricing"

    if task_id in {"T30", "T96"}:
        issues.extend(
            _validate_legacy_lookback_comparison_contract(
                manifest_name,
                task,
                path,
                root=root,
            )
        )

    if task_id == "T102":
        issues.extend(
            _validate_legacy_terminal_basket_comparison_contract(
                manifest_name,
                task,
                path,
                root=root,
            )
        )

    if task_id == "E22":
        issues.extend(
            _validate_legacy_cap_strip_comparison_contract(
                manifest_name, task, path, root=root,
            )
        )

    if task_id in {"T02", "T17", "T89"}:
        issues.extend(
            _validate_legacy_callable_bond_comparison_contract(
                manifest_name,
                task,
                path,
                root=root,
            )
        )

    if task_id == "T73":
        issues.extend(
            _validate_legacy_swaption_comparison_contract(
                manifest_name,
                task,
                path,
                root=root,
            )
        )

    if disposition == "expected_honest_block":
        issues.extend(_validate_legacy_expected_honest_block(manifest_name, task, path))
        return issues

    if disposition in _NON_PRICING_LEGACY_DISPOSITIONS:
        if not _text(task.get("disposition_reason")):
            issues.append(
                _issue(
                    manifest_name,
                    "legacy.missing_disposition_reason",
                    "non-pricing dispositions require disposition_reason",
                    task_id=task_id,
                    path=f"{path}.disposition_reason",
                )
            )
        return issues

    if not _text(task.get("description")):
        issues.append(
            _issue(
                manifest_name,
                "legacy.missing_description",
                "executable tasks require an authored pricing request",
                task_id=task_id,
                path=f"{path}.description",
            )
        )
    if disposition == "named_proof_fixture":
        has_economics = bool(_text(task.get("proof_fixture_id")))
    else:
        has_economics = any(
            _authored_economic_contract(task.get(field))
            for field in ("benchmark_contract", "extension_contract")
        )
    if not has_economics:
        issues.append(
            _issue(
                manifest_name,
                "legacy.missing_economic_contract",
                "executable tasks require authored economics or a named proof fixture",
                task_id=task_id,
                path=path,
            )
        )
    if not any(
        (
            _text(task.get("market_scenario_id")),
            _nonempty_mapping(task.get("market")),
            _nonempty_mapping(task.get("comparison_regime")),
        )
    ):
        issues.append(
            _issue(
                manifest_name,
                "legacy.missing_market_contract",
                "executable tasks require an authored market contract",
                task_id=task_id,
                path=path,
            )
        )
    if not _has_acceptance_contract(task):
        issues.append(
            _issue(
                manifest_name,
                "legacy.missing_acceptance_contract",
                "executable tasks require an authored tolerance or validation policy",
                task_id=task_id,
                path=path,
            )
        )
    return issues


def matches_t73_swaption_contract(contract: Mapping[str, Any]) -> bool:
    """Check the exact exercise-value terms before projecting any fields."""
    expected_contract = {
        "product": "swaption",
        "style": "european",
        "payer_receiver": "payer",
        "exercise_value_convention": "positive_payer_underlying_swap_npv",
        "currency": "USD",
        "notional": 1_000_000.0,
        "settle_date": "2024-11-15",
        "exercise_date": "2025-11-15",
        "swap_start_date": "2025-11-15",
        "maturity_date": "2030-11-15",
        "fixed_coupon": 0.03,
        "fixed_coupon_unit": "decimal_annual_rate",
        "fixed_frequency": "semi_annual",
        "fixed_day_count": "30/360",
        "float_frequency": "quarterly",
        "float_day_count": "ACT/360",
        "model_time_day_count": "30/360",
        "rate_index": "USD-SOFR-3M",
        "discount_curve_id": "usd_ois",
        "forecast_curve_id": "USD-SOFR-3M",
        "black_vol_surface_id": "usd_rates_smile",
        "comparison_model_name": "hull_white_1f",
        "comparison_model_parameter_set": "t73_hull_white_1f",
        "comparison_mean_reversion": 0.05,
        "comparison_sigma": 0.01,
        "comparison_sigma_unit": "absolute_decimal_rate",
        "comparison_quote_family": "implied_vol",
        "comparison_quote_convention": "black",
        "comparison_quote_subject": "swaption",
        "valuation_measure": "holder_present_value",
        "output_unit": "currency_amount",
        "output_currency": "USD",
        "tolerance_unit": "percent_of_reference_price",
    }
    return set(contract) == set(expected_contract) and _manifest_value_matches(
        contract, expected_contract
    )


def _validate_legacy_swaption_comparison_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    """Keep T73 on its exact authored European swaption proof contract."""
    contract = task.get("benchmark_contract")
    cross_validate = task.get("cross_validate")
    contract = contract if isinstance(contract, Mapping) else {}
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}

    common_target = {
        "payoff_family": "swaption",
        "exercise_style": "european",
        "model_family": "interest_rate",
        "underlying_asset_class": "rate",
        "observation_style": "fixed_schedule",
    }
    expected_targets = {
        "black76": {
            "method": "analytical",
            "route_id": "analytical_black76",
            "route_family": "analytical",
            "backend_binding_id": (
                "trellis.models.rate_style_swaption.price_swaption_black76_raw"
            ),
            "variant_parameters": {
                "pricing_model": "black76",
                "model_parameter_set": "t73_hull_white_1f",
                "mean_reversion": 0.05,
                "sigma": 0.01,
                "quote_family": "implied_vol",
                "quote_convention": "black",
                "quote_subject": "swaption",
            },
            "validation_bundle_id": "analytical:swaption",
            **common_target,
        },
        "hw_tree": {
            "method": "rate_tree",
            "route_id": "rate_tree_backward_induction",
            "route_family": "rate_lattice",
            "backend_binding_id": "trellis.models.trees.algebra.price_on_lattice",
            "variant_parameters": {
                "pricing_model": "hull_white_1f",
                "model_parameter_set": "t73_hull_white_1f",
                "mean_reversion": 0.05,
                "sigma": 0.01,
            },
            "spec_overrides": {"tree_steps": 120},
            "validation_bundle_id": "rate_tree:swaption",
            **common_target,
        },
        "hw_mc": {
            "method": "monte_carlo",
            "route_id": "monte_carlo_paths",
            "route_family": "monte_carlo",
            "backend_binding_id": (
                "trellis.models.monte_carlo.event_aware."
                "price_event_aware_monte_carlo"
            ),
            "variant_parameters": {
                "process": "hull_white_1f",
                "model_parameter_set": "t73_hull_white_1f",
                "mean_reversion": 0.05,
                "sigma": 0.01,
                "sampling": "pseudo_random",
            },
            "spec_overrides": {"n_paths": 20_000, "n_steps": 64, "seed": 42},
            "validation_bundle_id": "monte_carlo:swaption",
            **common_target,
        },
    }
    expected_cross_validate = {
        "internal": ["black76", "hw_tree", "hw_mc"],
        "reference_target": "hw_tree",
        "relations": {
            "black76": "within_tolerance",
            "hw_mc": "within_tolerance",
        },
        "target_tolerances_pct": {"black76": 0.1, "hw_mc": 3.0},
        "tolerance_unit": "percent_of_reference_price",
        "output_unit": "currency_amount",
        "output_currency": "USD",
        "target_contracts": expected_targets,
    }

    repository_root = root or Path(__file__).resolve().parents[2]
    scenario_valid = False
    canonical_market_matches = task.get("market") is None
    try:
        from trellis.agent.market_scenarios import load_market_scenario_contracts

        scenario = load_market_scenario_contracts(root=repository_root).get(
            "usd_european_swaption_proof"
        )
        scenario_valid = bool(
            scenario is not None
            and scenario.source == "mock"
            and scenario.as_of.isoformat() == "2024-11-15"
            and scenario.valuation_date is not None
            and scenario.valuation_date.isoformat() == "2024-11-15"
            and scenario.constructor_kind == "flat_rates"
            and scenario.domestic_rate == 0.04
            and scenario.forecast_rate == 0.0425
            and scenario.forecast_curve_name == "USD-SOFR-3M"
            and scenario.black_vol == 0.2
            and dict(scenario.selected_components)
            == {
                "discount_curve": "usd_ois",
                "forecast_curve": "USD-SOFR-3M",
                "vol_surface": "usd_rates_smile",
            }
            and _manifest_value_matches(
                scenario.model_parameter_sets,
                {
                    "t73_hull_white_1f": {
                        "parameter_set_name": "t73_hull_white_1f",
                        "model_family": "hull_white",
                        "mean_reversion": 0.05,
                        "sigma": 0.01,
                        "sigma_unit": "absolute_decimal_rate",
                        "source_kind": "explicit_proof_fixture",
                    }
                },
            )
        )
        market = task.get("market")
        if scenario is not None and isinstance(market, Mapping):
            expected_market = {
                "source": scenario.source,
                "as_of": scenario.as_of.isoformat(),
                **dict(scenario.selected_components),
                "scenario_contract": scenario.to_payload(),
                "scenario_digest": scenario.scenario_digest,
                "scenario_schema_version": scenario.schema_version,
                "scenario_constructor_kind": scenario.constructor_kind,
            }
            benchmark_inputs = scenario.financepy_inputs()
            if benchmark_inputs:
                expected_market["benchmark_inputs"] = benchmark_inputs
            canonical_market_matches = _manifest_value_matches(
                dict(market),
                expected_market,
            )
    except (OSError, ValueError, yaml.YAMLError):
        scenario_valid = False
        canonical_market_matches = False

    construct = task.get("construct")
    valid = all(
        (
            _text(task.get("task_disposition")) == "executable_pricing",
            _text(task.get("description"))
            == (
                "Price the authored USD payer European swaption exercise-value proof with "
                "Black76, a Hull-White tree, and seeded Hull-White Monte Carlo. "
                "Report holder present value in USD and compare Black76 and Monte "
                "Carlo with the Hull-White tree under their authored target tolerances."
            ),
            _text(task.get("instrument_type")) == "swaption",
            _text(task.get("market_scenario_id"))
            == "usd_european_swaption_proof",
            _text(task.get("validation_policy")) == "invariants_and_cross_method",
            construct == ["analytical", "lattice", "monte_carlo"],
            task.get("new_component") is None,
            "comparison_regime" not in task,
            not any(
                field in task
                for field in (
                    "expected_outcome",
                    "expected_blocker_ids",
                    "honest_block_contract",
                    "seed",
                    "simulation_seed",
                )
            ),
            scenario_valid,
            canonical_market_matches,
            matches_t73_swaption_contract(contract),
            set(cross_validate) == set(expected_cross_validate),
            set(targets) == set(expected_targets),
            _manifest_value_matches(cross_validate, expected_cross_validate),
        )
    )
    if valid:
        return []
    return [
        _issue(
            manifest_name,
            "legacy.swaption_invalid_contract",
            "T73 requires the exact authored European swaption comparison contract",
            task_id="T73",
            path=path,
        )
    ]


def _validate_legacy_cap_strip_comparison_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    """Admit only the authored unadjusted Black-forward E22 proof."""
    from trellis.agent.market_scenarios import load_market_scenario_contracts

    boundaries = [
        date(2025 + (1 + 3 * i) // 12, (1 + 3 * i) % 12 + 1, 15).isoformat()
        for i in range(21)
    ]
    expected_contract = {
        "product": "period_rate_option_strip", "cap_floor": "cap",
        "currency": "USD", "notional": 1000000.0, "strike": 0.04,
        "valuation_date": "2024-11-15",
        "start_date": "2025-02-15", "end_date": "2030-02-15",
        "payment_frequency": "quarterly", "day_count": "ACT/360",
        "model_time_day_count": "ACT/365", "calendar_name": "weekend_only",
        "discount_curve_day_count": "ACT/ACT ISDA",
        "forecast_curve_day_count": "ACT/ACT ISDA",
        "business_day_adjustment": "unadjusted",
        "fixing_rule": "accrual_start", "payment_rule": "accrual_end",
        "fixing_lag_days": 0, "payment_lag_days": 0,
        "accrual_dates": boundaries, "fixing_dates": boundaries[:-1],
        "payment_dates": boundaries[1:], "rate_index": "USD-SOFR-3M",
        "model": "black",
        "mc_distribution": "independent_lognormal_forward_marginals",
        "sampling": "antithetic", "n_paths": 100000, "seed": 42,
        "valuation_measure": "holder_present_value",
        "output_unit": "currency_amount", "output_currency": "USD",
    }
    axes = {
        "payoff_family": "period_rate_option_strip", "exercise_style": "none",
        "model_family": "interest_rate", "observation_style": "fixed_schedule",
    }
    expected_comparison = {
        "internal": ["analytical", "monte_carlo"], "reference_target": "analytical",
        "relations": {"monte_carlo": "within_tolerance"}, "tolerance_pct": 0.5,
        "tolerance_unit": "percent_of_reference_price",
        "output_unit": "currency_amount", "output_currency": "USD",
        "target_contracts": {
            "analytical": {
                "method": "analytical", **axes, "variant_parameters": {"model": "black"},
                "route_family": "analytical",
                "backend_binding_id": "trellis.models.rate_cap_floor.price_rate_cap_floor_strip_analytical",
                "validation_bundle_id": "analytical:cap",
            },
            "monte_carlo": {
                "method": "monte_carlo", **axes,
                "route_family": "monte_carlo",
                "backend_binding_id": "trellis.models.rate_cap_floor.price_rate_cap_floor_strip_monte_carlo",
                "validation_bundle_id": "monte_carlo:cap",
                "variant_parameters": {
                    "distribution": "independent_lognormal_forward_marginals",
                    "sampling": "antithetic",
                },
                "spec_overrides": {"n_paths": 100000, "seed": 42},
            },
        },
    }
    selected = {
        "discount_curve": "usd_ois", "forecast_curve": "USD-SOFR-3M",
        "vol_surface": "usd_rates_smile",
    }
    scenario_valid = canonical_market_matches = False
    try:
        scenarios = load_market_scenario_contracts(**({"root": root} if root else {}))
        scenario = scenarios.get("usd_rates_smile")
        scenario_valid = bool(
            scenario is not None and scenario.source == "mock"
            and scenario.as_of.isoformat() == "2024-11-15"
            and scenario.valuation_date == date(2024, 11, 15)
            and scenario.constructor_kind == "flat_rates"
            and scenario.domestic_rate == 0.04 and scenario.forecast_rate == 0.0425
            and scenario.forecast_curve_name == "USD-SOFR-3M"
            and scenario.black_vol == 0.2
            and dict(scenario.selected_components) == selected
        )
        market = task.get("market")
        canonical_market_matches = market is None
        if scenario is not None and isinstance(market, Mapping):
            expected_market = {
                "source": scenario.source, "as_of": scenario.as_of.isoformat(),
                **dict(scenario.selected_components),
                "scenario_contract": scenario.to_payload(),
                "scenario_digest": scenario.scenario_digest,
                "scenario_schema_version": scenario.schema_version,
                "scenario_constructor_kind": scenario.constructor_kind,
                "benchmark_inputs": scenario.financepy_inputs(),
            }
            canonical_market_matches = _manifest_value_matches(market, expected_market)
    except (OSError, ValueError, yaml.YAMLError):
        pass
    expected_description = (
        "Price the authored USD cap strip under the named rates scenario. Compare "
        "discounted Black-76 caplets with seeded antithetic Monte Carlo of independent "
        "lognormal caplet forward marginals, reporting holder present value in USD."
    )
    valid = all((
        task.get("task_disposition") == "executable_pricing",
        task.get("instrument_type") == "period_rate_option_strip",
        task.get("market_scenario_id") == "usd_rates_smile",
        task.get("validation_policy") == "invariants_and_cross_method",
        task.get("description") == expected_description,
        _manifest_value_matches(task.get("construct"), ["analytical", "monte_carlo"]),
        _manifest_value_matches(task.get("benchmark_contract"), expected_contract),
        _manifest_value_matches(task.get("cross_validate"), expected_comparison),
        _manifest_value_matches(task.get("market_assertions"), {
            "requires": ["discount_curve", "forward_curve", "black_vol_surface"],
            "selected": selected,
        }),
        scenario_valid, canonical_market_matches,
        not any(k in task for k in (
            "comparison_regime", "financepy_binding_id", "proof_fixture_id",
            "expected_outcome", "expected_blocker_ids", "honest_block_contract",
            "seed", "simulation_seed",
        )),
    ))
    return [] if valid else [_issue(
        manifest_name, "legacy.cap_strip_invalid_contract",
        "E22 requires the exact authored Black caplet and sampled-forward proof contract",
        task_id=_text(task.get("id")), path=path,
    )]


def _validate_legacy_callable_bond_comparison_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    """Keep callable price/duration proofs on one exact, reusable fixture."""
    task_id = _text(task.get("id"))
    contract = task.get("benchmark_contract")
    cross_validate = task.get("cross_validate")
    contract = contract if isinstance(contract, Mapping) else {}
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}
    repository_root = root or Path(__file__).resolve().parents[2]

    fixture_metadata_valid = False
    try:
        fixture = load_proof_fixtures(
            LEGACY_TASKS_MANIFEST,
            root=repository_root,
        ).get("usd_fixed_coupon_callable_bond_5pct_2025_2035_v1")
        fixture_metadata_valid = bool(
            fixture is not None
            and task.get("proof_fixture_schema_version") == fixture.schema_version
            and _text(task.get("proof_fixture_digest")) == fixture.fixture_digest
        )
    except (OSError, ValueError, yaml.YAMLError):
        fixture_metadata_valid = False

    expected_contract = {
        "product": "callable_bond",
        "currency": "USD",
        "notional": 100.0,
        "coupon": 0.05,
        "start_date": "2025-01-15",
        "end_date": "2035-01-15",
        "call_dates": ["2028-01-15", "2030-01-15", "2032-01-15"],
        "call_price": 100.0,
        "frequency": "semi_annual",
        "day_count": "ACT/365",
        "valuation_measure": "holder_present_value",
        "output_unit": "currency_amount",
        "output_currency": "USD",
        "coupon_rate_unit": "decimal_annual_rate",
        "call_price_quote_unit": "price_points_per_100_par",
        "tolerance_unit": "percent_of_reference_price",
    }
    common_target = {
        "validation_bundle_id": "rate_tree:callable_bond",
        "payoff_family": "callable_fixed_income",
        "exercise_style": "issuer_call",
        "model_family": "interest_rate",
        "observation_style": "exercise_schedule",
    }
    if task_id == "T02":
        expected_description = (
            "Price the named USD fixed-coupon callable-bond proof fixture with "
            "BDT and Hull-White short-rate trees. Report holder present value "
            "in USD for 100 face and compare BDT with the Hull-White reference "
            "under the authored one-percent relative-price tolerance."
        )
        expected_construct = "lattice"
        expected_cross_validate = {
            "internal": ["bdt_tree", "hull_white_tree"],
            "reference_target": "hull_white_tree",
            "relations": {"bdt_tree": "within_tolerance"},
            "tolerance_pct": 1.0,
            "tolerance_unit": "percent_of_reference_price",
            "output_unit": "currency_amount",
            "output_currency": "USD",
            "target_contracts": {
                "bdt_tree": {
                    "method": "rate_tree",
                    "route_id": "exercise_lattice",
                    "route_family": "rate_lattice",
                    "backend_binding_id": "trellis.models.trees.algebra.price_on_lattice",
                    "variant_parameters": {
                        "lattice_model": "bdt",
                        "model_parameter_set": "callable_fixed_5pct_proof:bdt",
                        "mean_reversion": 0.05,
                        "sigma": 0.2,
                        "tree_steps": 200,
                    },
                    **common_target,
                },
                "hull_white_tree": {
                    "method": "rate_tree",
                    "route_id": "exercise_lattice",
                    "route_family": "rate_lattice",
                    "backend_binding_id": "trellis.models.trees.algebra.price_on_lattice",
                    "variant_parameters": {
                        "lattice_model": "hull_white",
                        "model_parameter_set": "callable_fixed_5pct_proof:hull_white",
                        "mean_reversion": 0.1,
                        "sigma": 0.01,
                        "tree_steps": 200,
                    },
                    **common_target,
                },
            },
            "external": ["financepy", "quantlib"],
        }
    elif task_id == "T89":
        from trellis.agent.task_analytics import callable_duration_contract

        expected_description = (
            "Compare OASDuration with no market-price anchor and Duration on the named "
            "USD fixed-coupon callable-bond proof fixture using the same Hull-White "
            "tree. Hold OAS at zero and use symmetric 25 bp parallel discount-zero-rate "
            "shifts, with current callable holder PV as denominator. Require effective "
            "duration in years under the authored relative-duration tolerance; this is "
            "a same-payoff same-model identity, not an independent oracle."
        )
        expected_construct = "lattice"
        duration_target = {
            "method": "rate_tree",
            "route_id": "exercise_lattice",
            "route_family": "rate_lattice",
            "backend_binding_id": "trellis.models.trees.algebra.price_on_lattice",
            "variant_parameters": {
                "lattice_model": "hull_white",
                "model_parameter_set": "callable_fixed_5pct_proof:hull_white",
                "mean_reversion": 0.1,
                "sigma": 0.01,
                "tree_steps": 200,
            },
            **common_target,
            "equivalence_group": "t89_same_callable_hull_white_payoff",
        }
        expected_cross_validate = {
            "internal": ["oas_bump_duration", "same_payoff_parallel_duration"],
            "reference_target": "same_payoff_parallel_duration",
            "relations": {"oas_bump_duration": "within_tolerance"},
            "tolerance_pct": 0.000001,
            "tolerance_unit": "percent_of_reference_price",
            "output_unit": "currency_amount",
            "output_currency": "USD",
            "output_tolerances_pct": {"effective_duration": 0.000001},
            "analytics_contract": callable_duration_contract(),
            "target_contracts": {
                target_id: dict(duration_target)
                for target_id in ("oas_bump_duration", "same_payoff_parallel_duration")
            },
        }
    else:
        expected_description = (
            "Price the named USD fixed-coupon callable-bond proof fixture with "
            "the event-aware Hull-White theta PDE and the Hull-White short-rate "
            "tree. Report holder present value in USD for 100 face and compare "
            "the PDE with the tree reference under the authored quarter-percent "
            "relative-price tolerance."
        )
        expected_construct = ["pde", "lattice"]
        expected_cross_validate = {
            "internal": ["hw_pde_theta", "hw_rate_tree"],
            "reference_target": "hw_rate_tree",
            "relations": {"hw_pde_theta": "within_tolerance"},
            "tolerance_pct": 0.25,
            "tolerance_unit": "percent_of_reference_price",
            "output_unit": "currency_amount",
            "output_currency": "USD",
            "target_contracts": {
                "hw_pde_theta": {
                    "method": "pde_solver",
                    "route_id": "pde_theta_1d",
                    "route_family": "pde_solver",
                    "backend_binding_id": "trellis.models.callable_bond_pde.price_callable_bond_pde",
                    "variant_parameters": {
                        "pricing_method": "pde_solver",
                        "theta": 0.5,
                        "model_parameter_set": "callable_fixed_5pct_proof:hull_white",
                        "mean_reversion": 0.1,
                        "sigma": 0.01,
                        "n_r": 201,
                        "n_t": 500,
                        "r_min": -0.1,
                        "r_max": 0.2,
                    },
                    "validation_bundle_id": "pde_solver:callable_bond",
                    "payoff_family": "callable_fixed_income",
                    "exercise_style": "issuer_call",
                    "model_family": "interest_rate",
                    "observation_style": "exercise_schedule",
                },
                "hw_rate_tree": {
                    "method": "rate_tree",
                    "route_id": "exercise_lattice",
                    "route_family": "rate_lattice",
                    "backend_binding_id": "trellis.models.trees.algebra.price_on_lattice",
                    "variant_parameters": {
                        "pricing_method": "rate_tree",
                        "lattice_model": "hull_white",
                        "model_parameter_set": "callable_fixed_5pct_proof:hull_white",
                        "mean_reversion": 0.1,
                        "sigma": 0.01,
                        "tree_steps": 200,
                    },
                    **common_target,
                },
            },
            "external": ["quantlib"],
        }

    scenario_valid = False
    canonical_market_matches = task.get("market") is None
    try:
        from trellis.agent.market_scenarios import load_market_scenario_contracts

        scenarios = load_market_scenario_contracts(root=repository_root)
        scenario = scenarios.get("usd_callable_fixed_5pct_proof")
        scenario_valid = bool(
            scenario is not None
            and scenario.source == "mock"
            and scenario.as_of.isoformat() == "2025-01-15"
            and scenario.valuation_date is not None
            and scenario.valuation_date.isoformat() == "2025-01-15"
            and scenario.constructor_kind == "flat_rates"
            and scenario.domestic_rate == 0.05
            and scenario.black_vol == 0.2
            and dict(scenario.selected_components)
            == {
                "discount_curve": "usd_callable_flat_5pct",
                "vol_surface": "callable_short_rate_vol_proof",
            }
            and _manifest_value_matches(
                scenario.model_parameter_sets,
                {
                    "callable_fixed_5pct_proof:bdt": {
                        "parameter_set_name": "callable_fixed_5pct_proof:bdt",
                        "model_family": "bdt",
                        "mean_reversion": 0.05,
                        "sigma": 0.2,
                        "sigma_unit": "relative_rate",
                        "source_kind": "explicit_proof_fixture",
                    },
                    "callable_fixed_5pct_proof:hull_white": {
                        "parameter_set_name": "callable_fixed_5pct_proof:hull_white",
                        "model_family": "hull_white",
                        "mean_reversion": 0.1,
                        "sigma": 0.01,
                        "sigma_unit": "absolute_decimal_rate",
                        "source_kind": "explicit_proof_fixture",
                    },
                },
            )
        )
        market = task.get("market")
        if scenario is not None and isinstance(market, Mapping):
            expected_market = {
                "source": scenario.source,
                "as_of": scenario.as_of.isoformat(),
                **dict(scenario.selected_components),
                "scenario_contract": scenario.to_payload(),
                "scenario_digest": scenario.scenario_digest,
                "scenario_schema_version": scenario.schema_version,
                "scenario_constructor_kind": scenario.constructor_kind,
            }
            benchmark_inputs = scenario.financepy_inputs()
            if benchmark_inputs:
                expected_market["benchmark_inputs"] = benchmark_inputs
            canonical_market_matches = _manifest_value_matches(
                dict(market),
                expected_market,
            )
    except (OSError, ValueError, yaml.YAMLError):
        scenario_valid = False
        canonical_market_matches = False

    valid = all(
        (
            task_id != "T89" or _text(task.get("task_kind")) in {"", "pricing"},
            _text(task.get("task_disposition")) == "named_proof_fixture",
            _text(task.get("proof_fixture_id"))
            == "usd_fixed_coupon_callable_bond_5pct_2025_2035_v1",
            fixture_metadata_valid,
            _text(task.get("description")) == expected_description,
            _text(task.get("instrument_type")) == "callable_bond",
            _text(task.get("market_scenario_id"))
            == "usd_callable_fixed_5pct_proof",
            _text(task.get("validation_policy")) == "invariants_and_cross_method",
            "comparison_regime" not in task,
            not any(
                field in task
                for field in (
                    "expected_outcome",
                    "expected_blocker_ids",
                    "honest_block_contract",
                )
            ),
            scenario_valid,
            canonical_market_matches,
            task.get("construct") == expected_construct,
            set(contract) == set(expected_contract),
            _manifest_value_matches(contract, expected_contract),
            set(cross_validate) == set(expected_cross_validate),
            set(targets) == set(expected_cross_validate["target_contracts"]),
            _manifest_value_matches(cross_validate, expected_cross_validate),
        )
    )
    if valid:
        return []
    return [
        _issue(
            manifest_name,
            "legacy.callable_bond_invalid_contract",
            "T02/T17/T89 require the exact named fixed-coupon callable-bond proof contract",
            task_id=task_id,
            path=path,
        )
    ]


def _validate_legacy_lookback_comparison_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    """Keep the two executable legacy lookback proofs on one bounded contract."""
    contract = task.get("benchmark_contract")
    cross_validate = task.get("cross_validate")
    contract = contract if isinstance(contract, Mapping) else {}
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}
    market = task.get("market")
    canonical_market_matches = market is None
    if isinstance(market, Mapping):
        from trellis.agent.market_scenarios import load_market_scenario_contracts

        scenario_contracts = (
            load_market_scenario_contracts()
            if root is None
            else load_market_scenario_contracts(root=root)
        )
        canonical = scenario_contracts.get("equity_barrier_smile")
        if canonical is not None:
            expected_market = {
                "source": canonical.source,
                "as_of": canonical.as_of.isoformat(),
                **dict(canonical.selected_components),
                "scenario_contract": canonical.to_payload(),
                "scenario_digest": canonical.scenario_digest,
                "scenario_schema_version": canonical.schema_version,
                "scenario_constructor_kind": canonical.constructor_kind,
            }
            benchmark_inputs = canonical.financepy_inputs()
            if benchmark_inputs:
                expected_market["benchmark_inputs"] = benchmark_inputs
            canonical_market_matches = dict(market) == expected_market

    expected_contract = {
        "product": "lookback_option",
        "notional": 1.0,
        "spot": 100.0,
        "strike": 100.0,
        "option_type": "call",
        "lookback_type": "fixed_strike",
        "monitoring_style": "continuous",
        "exercise_style": "european",
        "day_count": "act/365",
        "running_extreme": 100.0,
        "expiry_years": 1.0,
        "n_paths": 80_000,
        "n_steps": 96,
        "seed": 42,
    }
    expected_targets = {
        "mc_lookback": {
            "method": "monte_carlo",
            "route_id": "monte_carlo_paths",
            "route_family": "monte_carlo",
            "validation_bundle_id": "monte_carlo:lookback_option",
            "payoff_family": "lookback_option",
            "exercise_style": "european",
            "model_family": "equity_diffusion",
            "underlying_asset_class": "equity",
            "observation_style": "path_dependent",
        },
        "conze_viswanathan_analytical": {
            "method": "analytical",
            "route_id": "analytical_black76",
            "route_family": "analytical",
            "validation_bundle_id": "analytical:lookback_option",
            "payoff_family": "lookback_option",
            "exercise_style": "european",
            "model_family": "equity_diffusion",
            "underlying_asset_class": "equity",
            "observation_style": "path_dependent",
        },
    }

    construct = task.get("construct")
    construct_methods = (
        tuple(str(item).strip() for item in construct)
        if _nonempty_string_sequence(construct)
        else ()
    )
    internal_targets = cross_validate.get("internal")
    valid = all(
        (
            _text(task.get("task_disposition")) == "executable_pricing",
            _text(task.get("instrument_type")) == "lookback_option",
            _text(task.get("market_scenario_id")) == "equity_barrier_smile",
            canonical_market_matches,
            "comparison_regime" not in task,
            not any(
                field in task
                for field in (
                    "expected_outcome",
                    "expected_blocker_ids",
                    "honest_block_contract",
                )
            ),
            _text(task.get("validation_policy")) == "invariants_and_cross_method",
            construct_methods == ("monte_carlo", "analytical"),
            set(contract) == set(expected_contract),
            all(contract.get(key) == value for key, value in expected_contract.items()),
            set(cross_validate)
            == {
                "internal",
                "reference_target",
                "relations",
                "tolerance_pct",
                "target_contracts",
                "external",
            },
            tuple(internal_targets or ())
            == ("mc_lookback", "conze_viswanathan_analytical"),
            _text(cross_validate.get("reference_target"))
            == "conze_viswanathan_analytical",
            cross_validate.get("relations") == {"mc_lookback": "within_tolerance"},
            cross_validate.get("tolerance_pct") == 1.25,
            set(targets) == set(expected_targets),
            all(
                isinstance(targets.get(target_id), Mapping)
                and set(targets[target_id])
                == {*expected, "variant_parameters"}
                and all(
                    targets[target_id].get(key) == value
                    for key, value in expected.items()
                )
                for target_id, expected in expected_targets.items()
            ),
            isinstance(targets.get("mc_lookback"), Mapping)
            and targets["mc_lookback"].get("variant_parameters")
            == {
                "process": "exact_gbm",
                "extremum_sampling": "conditional_log_bridge",
            },
            isinstance(targets.get("conze_viswanathan_analytical"), Mapping)
            and targets["conze_viswanathan_analytical"].get("variant_parameters")
            == {"formula": "fixed_strike_continuous_lookback"},
        )
    )
    if valid:
        return []
    return [
        _issue(
            manifest_name,
            "legacy.lookback_invalid_contract",
            "T30/T96 require the bounded fixed-strike continuous lookback comparison contract",
            task_id=_text(task.get("id")),
            path=path,
        )
    ]


def _validate_legacy_terminal_basket_comparison_contract(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    *,
    root: Path | None = None,
) -> list[TaskManifestIssue]:
    """Keep T102 on one exact, bounded two-asset terminal proof contract."""
    contract = task.get("benchmark_contract")
    cross_validate = task.get("cross_validate")
    contract = contract if isinstance(contract, Mapping) else {}
    cross_validate = cross_validate if isinstance(cross_validate, Mapping) else {}
    targets = cross_validate.get("target_contracts")
    targets = targets if isinstance(targets, Mapping) else {}

    market = task.get("market")
    canonical_market_matches = market is None
    if isinstance(market, Mapping):
        from trellis.agent.market_scenarios import load_market_scenario_contracts

        scenario_contracts = (
            load_market_scenario_contracts()
            if root is None
            else load_market_scenario_contracts(root=root)
        )
        canonical = scenario_contracts.get("equity_rainbow_spx_ndx_proof")
        if canonical is not None:
            expected_market = {
                "source": canonical.source,
                "as_of": canonical.as_of.isoformat(),
                **dict(canonical.selected_components),
                "scenario_contract": canonical.to_payload(),
                "scenario_digest": canonical.scenario_digest,
                "scenario_schema_version": canonical.schema_version,
                "scenario_constructor_kind": canonical.constructor_kind,
            }
            benchmark_inputs = canonical.financepy_inputs()
            if benchmark_inputs:
                expected_market["benchmark_inputs"] = benchmark_inputs
            canonical_market_matches = _manifest_value_matches(
                dict(market),
                expected_market,
            )

    expected_contract = {
        "product": "rainbow_option",
        "style": "european",
        "payoff": "best_of_call",
        "currency": "USD",
        "notional": 10.0,
        "underliers": ["SPX", "NDX"],
        "spots": [100.0, 95.0],
        "volatilities": [0.2, 0.2],
        "dividend_rates": [0.0, 0.0],
        "strike": 100.0,
        "expiry_years": 1.0,
        "exercise_style": "european",
        "observation_style": "terminal",
        "day_count": "ACT/365",
        "correlation": [[1.0, 0.35], [0.35, 1.0]],
        "domestic_rate": 0.05,
        "num_assets": 2,
        "n_paths": 40_000,
        "n_steps": 1,
        "seed": 42,
        "mc_method": "exact",
    }
    expected_targets = {
        "stulz_rainbow": {
            "method": "analytical",
            "route_id": "analytical_black76",
            "route_family": "analytical",
            "backend_binding_id": (
                "trellis.models.analytical.terminal_basket."
                "two_asset_extremum_option_stulz"
            ),
            "variant_parameters": {
                "formula": "stulz_extremum",
                "dimensions": 2,
                "basket_style": "best_of",
            },
            "validation_bundle_id": "analytical:basket_option",
            "payoff_family": "basket_option",
            "exercise_style": "european",
            "model_family": "multi_asset_diffusion",
            "underlying_asset_class": "equity",
            "observation_style": "terminal",
        },
        "mc_rainbow": {
            "method": "monte_carlo",
            "route_id": "monte_carlo_paths",
            "route_family": "monte_carlo",
            "backend_binding_id": "trellis.models.payoffs.terminal_basket_option_payoff",
            "variant_parameters": {
                "process": "exact_correlated_gbm",
                "dimensions": 2,
                "sampling": "pseudo_random",
            },
            "spec_overrides": {
                "n_paths": 40_000,
                "n_steps": 1,
                "seed": 42,
                "mc_method": "exact",
            },
            "validation_bundle_id": "monte_carlo:basket_option",
            "payoff_family": "basket_option",
            "exercise_style": "european",
            "model_family": "multi_asset_diffusion",
            "underlying_asset_class": "equity",
            "observation_style": "terminal",
        },
    }
    construct = task.get("construct")
    construct_methods = (
        tuple(str(item).strip() for item in construct)
        if _nonempty_string_sequence(construct)
        else ()
    )
    internal_targets = cross_validate.get("internal")
    description = (
        "Price a USD European terminal best-of call on SPX and NDX under the "
        "named proof scenario. Compare the two-asset Stulz closed form with "
        "seeded one-step exact correlated-GBM Monte Carlo."
    )
    valid = all(
        (
            _text(task.get("task_disposition")) == "executable_pricing",
            _text(task.get("description")) == description,
            _text(task.get("instrument_type")) == "basket_option",
            _text(task.get("market_scenario_id"))
            == "equity_rainbow_spx_ndx_proof",
            _text(task.get("financepy_binding_id"))
            == "financepy.equity.rainbow.stulz",
            canonical_market_matches,
            "comparison_regime" not in task,
            not any(
                field in task
                for field in (
                    "expected_outcome",
                    "expected_blocker_ids",
                    "honest_block_contract",
                )
            ),
            _text(task.get("validation_policy")) == "invariants_and_cross_method",
            construct_methods == ("analytical", "monte_carlo"),
            set(contract) == set(expected_contract),
            _manifest_value_matches(contract, expected_contract),
            set(cross_validate)
            == {
                "internal",
                "reference_target",
                "relations",
                "tolerance_pct",
                "target_contracts",
                "external",
            },
            tuple(internal_targets or ()) == ("stulz_rainbow", "mc_rainbow"),
            _text(cross_validate.get("reference_target")) == "stulz_rainbow",
            _manifest_value_matches(
                cross_validate.get("relations"),
                {"mc_rainbow": "within_tolerance"},
            ),
            _manifest_value_matches(cross_validate.get("tolerance_pct"), 2.0),
            set(targets) == set(expected_targets),
            _manifest_value_matches(targets, expected_targets),
            tuple(cross_validate.get("external") or ()) == ("financepy",),
        )
    )
    if valid:
        return []
    return [
        _issue(
            manifest_name,
            "legacy.terminal_basket_invalid_contract",
            "T102 requires the bounded two-asset European terminal best-of comparison contract",
            task_id=_text(task.get("id")),
            path=path,
        )
    ]


def _validate_legacy_expected_honest_block(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
) -> list[TaskManifestIssue]:
    """Validate one legacy row that is executable only as an honest block."""
    issues: list[TaskManifestIssue] = []
    task_id = _text(task.get("id"))
    contract = task.get("honest_block_contract")
    required_contract_fields = (
        "reason",
        "summary",
        "packet_type",
        "missing_capabilities",
        "suggested_action",
    )
    valid_contract = isinstance(contract, Mapping) and all(
        (
            _nonempty_string_sequence(contract.get(field))
            if field == "missing_capabilities"
            else bool(_text(contract.get(field)))
        )
        for field in required_contract_fields
    )
    if (
        not _text(task.get("disposition_reason"))
        or _text(task.get("expected_outcome")) != "honest_block"
        or not _nonempty_string_sequence(task.get("expected_blocker_ids"))
        or not valid_contract
    ):
        issues.append(
            _issue(
                manifest_name,
                "legacy.invalid_honest_block",
                "expected_honest_block requires an authored reason, blockers, and complete repair contract",
                task_id=task_id,
                path=path,
            )
        )

    if task_id == "T09":
        blocker_ids = set(
            str(item).strip()
            for item in (task.get("expected_blocker_ids") or ())
            if isinstance(item, str) and item.strip()
        )
        capabilities = set(
            str(item).strip()
            for item in (
                contract.get("missing_capabilities", ())
                if isinstance(contract, Mapping)
                else ()
            )
            if isinstance(item, str) and item.strip()
        )
        if (
            "semantic_product_contract_gap:variable_coupon_schedule" not in blocker_ids
            or "variable_coupon_schedule" not in capabilities
            or not isinstance(contract, Mapping)
            or _text(contract.get("reason"))
            != "callable_bond_variable_coupon_schedule_missing"
            or _text(contract.get("packet_type")) != "semantic_product_contract_gap"
            or _text(contract.get("follow_on_issue")) != "QUA-1251"
        ):
            issues.append(
                _issue(
                    manifest_name,
                    "legacy.t09_invalid_honest_block",
                    "T09 must name the variable-coupon schedule gap and QUA-1251 follow-on",
                    task_id=task_id,
                    path=path,
                )
            )
    return issues


def _validate_legacy_baseline(
    path: Path,
    legacy_issues: Sequence[TaskManifestIssue],
    *,
    task_fingerprint: str,
    baseline_name: str,
) -> list[TaskManifestIssue]:
    if not path.exists():
        return [
            _issue(
                baseline_name,
                "legacy.baseline_missing",
                f"checked legacy-debt baseline does not exist: {path}",
            )
        ]
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        return [
            _issue(
                baseline_name,
                "legacy.baseline_invalid",
                f"cannot parse legacy baseline: {exc}",
            )
        ]
    if not isinstance(raw, Mapping):
        return [
            _issue(
                baseline_name,
                "legacy.baseline_invalid",
                "legacy baseline must be a mapping",
            )
        ]
    if (
        raw.get("version") != 1
        or _text(raw.get("manifest")) != LEGACY_TASKS_MANIFEST
        or _text(raw.get("policy")) != "exact_issue_identity_and_task_content"
    ):
        return [
            _issue(
                baseline_name,
                "legacy.baseline_invalid",
                "legacy baseline must declare version 1, TASKS_PROOF_LEGACY.yaml, "
                "and exact_issue_identity_and_task_content policy",
            )
        ]
    expected_count = raw.get("issue_count")
    expected_digest = _text(raw.get("issue_digest"))
    expected_fingerprint = _text(raw.get("task_fingerprint"))
    actual_digest = legacy_issue_digest(legacy_issues)
    if (
        expected_count != len(legacy_issues)
        or expected_digest != actual_digest
        or expected_fingerprint != task_fingerprint
    ):
        return [
            _issue(
                baseline_name,
                "legacy.baseline_mismatch",
                "legacy contract debt changed; repair or worsenings require an intentional baseline update "
                f"(expected count={expected_count!r}, digest={expected_digest!r}; "
                f"actual count={len(legacy_issues)}, digest={actual_digest!r}; "
                f"expected task_fingerprint={expected_fingerprint!r}, "
                f"actual task_fingerprint={task_fingerprint!r})",
            )
        ]
    return []


def _load_registry_ids(path: Path, key: str) -> frozenset[str]:
    if not path.exists():
        return frozenset()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return frozenset()
    if not isinstance(raw, Mapping) or not isinstance(raw.get(key), Mapping):
        return frozenset()
    return frozenset(_text(item) for item in raw[key] if _text(item))


def _require_text_fields(
    manifest_name: str,
    task: Mapping[str, Any],
    path: str,
    fields: Sequence[str],
    *,
    code: str,
) -> list[TaskManifestIssue]:
    task_id = _text(task.get("id"))
    return [
        _issue(
            manifest_name,
            code,
            f"required field {field!r} is missing",
            task_id=task_id,
            path=f"{path}.{field}",
        )
        for field in fields
        if not _text(task.get(field))
    ]


def _has_percentage_tolerance(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    tolerance = value.get("tolerance_pct")
    return _finite_non_negative_number(tolerance)


def _has_target_percentage_tolerances(task: Mapping[str, Any]) -> bool:
    value = task.get("cross_validate")
    if not isinstance(value, Mapping):
        return False
    tolerances = value.get("target_tolerances_pct")
    if not isinstance(tolerances, Mapping) or not all(
        _text(target_id) and _finite_non_negative_number(tolerance)
        for target_id, tolerance in tolerances.items()
    ):
        return False
    if "tolerance_pct" in value and not _has_percentage_tolerance(value):
        return False
    construct = task.get("construct")
    if construct is not None and not (
        isinstance(construct, str)
        or (
            isinstance(construct, Sequence)
            and not isinstance(construct, bytes)
            and all(isinstance(method, str) for method in construct)
        )
    ):
        return False
    # Reuse execution's deterministic target/reference resolution, including
    # analytical references and construct-only comparisons. A policy label
    # cannot waive an explicitly malformed or incomplete tolerance map.
    from trellis.agent.assembly_tools import build_comparison_harness_plan

    try:
        plan = build_comparison_harness_plan(task)
    except (TypeError, ValueError):
        return False
    return bool(plan.targets)


def _has_absolute_relative_tolerance(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    return all(
        _finite_non_negative_number(value.get(field))
        for field in ("absolute", "relative")
    )


def _has_acceptance_contract(task: Mapping[str, Any]) -> bool:
    cross_validate = task.get("cross_validate")
    has_target_tolerances = (
        isinstance(cross_validate, Mapping)
        and "target_tolerances_pct" in cross_validate
    )
    if has_target_tolerances and not _has_target_percentage_tolerances(task):
        return False
    if _text(task.get("validation_policy")):
        return True
    if _has_percentage_tolerance(cross_validate) or (
        has_target_tolerances and bool(cross_validate["target_tolerances_pct"])
    ):
        return True
    if isinstance(cross_validate, Mapping):
        tolerance = cross_validate.get("tolerance")
        if _has_absolute_relative_tolerance(tolerance):
            return True
    return False


def _nonempty_mapping(value: Any) -> bool:
    return isinstance(value, Mapping) and bool(value)


def _authored_economic_contract(value: Any) -> bool:
    return _authored_contract(value, discriminator="product")


def _authored_contract(value: Any, *, discriminator: str) -> bool:
    if not isinstance(value, Mapping) or not _text(value.get(discriminator)):
        return False
    if _contains_non_finite_number(value):
        return False
    return any(
        key != discriminator and _meaningful_value(item)
        for key, item in value.items()
    )


def _contains_non_finite_number(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_contains_non_finite_number(item) for item in value.values())
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return any(_contains_non_finite_number(item) for item in value)
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and not math.isfinite(float(value))
    )


def _meaningful_value(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return any(_meaningful_value(item) for item in value.values())
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return any(_meaningful_value(item) for item in value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.isfinite(float(value))
    return value is not None


def _manifest_value_matches(actual: Any, expected: Any) -> bool:
    """Compare authored exact values without treating booleans as numbers."""
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return (
            isinstance(actual, (int, float))
            and not isinstance(actual, bool)
            and math.isfinite(float(actual))
            and actual == expected
        )
    if isinstance(expected, Mapping):
        return (
            isinstance(actual, Mapping)
            and set(actual) == set(expected)
            and all(
                _manifest_value_matches(actual[key], value)
                for key, value in expected.items()
            )
        )
    if isinstance(expected, Sequence) and not isinstance(expected, (str, bytes)):
        return (
            isinstance(actual, Sequence)
            and not isinstance(actual, (str, bytes))
            and len(actual) == len(expected)
            and all(
                _manifest_value_matches(actual_item, expected_item)
                for actual_item, expected_item in zip(actual, expected, strict=True)
            )
        )
    return actual == expected


def _iso_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _iso_date_sequence(value: Any) -> tuple[date, ...] | None:
    if not _nonempty_sequence(value):
        return None
    parsed = tuple(_iso_date(item) for item in value)
    if any(item is None for item in parsed):
        return None
    return tuple(item for item in parsed if item is not None)


def _nonempty_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes)) and bool(value)


def _nonempty_string_sequence(value: Any) -> bool:
    return _nonempty_sequence(value) and all(_text(item) for item in value)


def _valid_construct(value: Any, *, allow_multiple: bool) -> bool:
    if isinstance(value, str):
        methods = (value.strip(),)
    elif allow_multiple and _nonempty_string_sequence(value):
        methods = tuple(item.strip() for item in value)
    else:
        return False
    return bool(methods) and all(is_known_method(method) for method in methods)


def _finite_non_negative_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and value >= 0
    )


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _issue(
    manifest: str,
    code: str,
    message: str,
    *,
    task_id: str = "",
    path: str = "",
) -> TaskManifestIssue:
    return TaskManifestIssue(
        manifest=manifest,
        code=code,
        message=message,
        task_id=task_id,
        path=path,
    )
