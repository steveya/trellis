"""Reserved T89 admission precedes contract derivation and dispatch."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from trellis.agent.task_manifests import load_task_manifest


@pytest.fixture(scope="module")
def authored_t89():
    return next(
        task
        for task in load_task_manifest("TASKS_PROOF_LEGACY.yaml")
        if task["id"] == "T89"
    )


@pytest.mark.parametrize("task_id", ["T89", " T89 "])
@pytest.mark.parametrize("provenance", ["authored", "removed", "spoofed"])
@pytest.mark.parametrize("task_kind", ["pricing", "fpml_conformance"])
@pytest.mark.parametrize(
    "mutation",
    [
        lambda task: task.pop("benchmark_contract"),
        lambda task: task.update(benchmark_contract=None),
        lambda task: task.update(benchmark_contract=[]),
        lambda task: task.update(benchmark_contract="not a contract"),
        lambda task: task["benchmark_contract"].pop("call_dates"),
        lambda task: task["benchmark_contract"].update(call_dates=None),
        lambda task: task["benchmark_contract"].update(call_dates=[]),
        lambda task: task["benchmark_contract"].update(call_dates="2028-01-15"),
        lambda task: task["benchmark_contract"].update(call_dates=7),
        lambda task: task["benchmark_contract"].update(call_dates=["not a date"]),
        lambda task: task.pop("title"),
        lambda task: task.update(construct=7),
        lambda task: task.update(construct=["lattice", 7]),
        lambda task: task.update(cross_validate=7),
        lambda task: task.update(cross_validate=None),
    ],
    ids=[
        "missing-contract", "null-contract", "list-contract", "string-contract",
        "missing-calls", "null-calls", "empty-calls", "string-calls",
        "numeric-calls", "invalid-call-date",
        "missing-title", "numeric-construct", "mixed-construct",
        "numeric-comparison", "null-comparison",
    ],
)
def test_t89_malformed_contract_records_failure_before_setup(
    authored_t89, task_id, provenance, task_kind, mutation, monkeypatch, tmp_path,
):
    import trellis.agent.task_runtime as runtime

    task = deepcopy(authored_t89)
    task.update(id=task_id, task_kind=task_kind)
    mutation(task)
    if provenance == "removed":
        task.pop("task_corpus", None)
        task.pop("task_definition_manifest", None)
    elif provenance == "spoofed":
        task.update(
            task_corpus="extension", task_definition_manifest="TASKS_EXTENSION.yaml",
        )
    calls = []
    semantic_contract = runtime.task_to_semantic_contract

    def observed_semantics(*args, **kwargs):
        calls.append("semantic")
        return semantic_contract(*args, **kwargs)

    def forbidden_market(*args, **kwargs):
        calls.append("market")
        raise AssertionError("Rejected T89 must not construct a market")

    def forbidden_build(*args, **kwargs):
        calls.append("build")
        raise AssertionError("Rejected T89 must not invoke a builder")

    monkeypatch.setattr(runtime, "task_to_semantic_contract", observed_semantics)
    monkeypatch.setattr(runtime, "build_market_state_for_task", forbidden_market)
    monkeypatch.setenv("TRELLIS_SKIP_TASK_DIAGNOSIS_PERSIST", "1")
    result = runtime.run_task(
        task, None, build_fn=forbidden_build, task_run_storage_root=tmp_path,
    )

    assert not calls
    assert result["success"] is False
    assert result["passed_expectation"] is False
    assert result["attempts"] == 0
    assert result["semantic_contract_id"] is None
    assert "task-manifest validation failed" in result["error"]
    assert result["run_completed_at"]
    persisted = json.loads(Path(result["task_run_latest_path"]).read_text())
    assert persisted["result"]["success"] is False
    assert persisted["result"]["attempts"] == 0


def test_non_reserved_fpml_task_keeps_ordinary_dispatch(monkeypatch):
    import trellis.agent.fpml_conformance as fpml
    import trellis.agent.task_runtime as runtime

    task = {"id": "FPML-UNCHANGED", "task_kind": "fpml_conformance"}
    market = object()
    expected_result = {"success": True, "marker": "ordinary_fpml_dispatch"}
    calls = []

    def build_market(actual_task, supplied_market):
        assert actual_task is task
        assert supplied_market is None
        calls.append("market")
        return market, {}

    def run_fpml(actual_task, actual_market, **kwargs):
        assert actual_task is task
        assert actual_market is market
        calls.append("fpml")
        return expected_result

    def forbidden_semantics(*args, **kwargs):
        raise AssertionError("Ordinary FpML must not enter pricing semantics")

    monkeypatch.setattr(runtime, "build_market_state_for_task", build_market)
    monkeypatch.setattr(runtime, "task_to_semantic_contract", forbidden_semantics)
    monkeypatch.setattr(fpml, "run_fpml_conformance_task", run_fpml)
    assert runtime.run_task(task, None) is expected_result
    assert calls == ["market", "fpml"]
