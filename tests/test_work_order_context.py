from __future__ import annotations

from prism_rtl.config import RunConfig
from prism_rtl.harness.run_state import RunState
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.work_order_context import build_work_order_agent_context
from prism_rtl.ir.transaction import WorkOrderIR
from prism_rtl.tools import build_default_registry


def test_work_order_context_filters_visible_tools_and_audits_openai_layout() -> None:
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(provider="openai", model="gpt-5.5", run_root="runs")
    run_state = RunState.start("run-context", task, config)
    work_order = WorkOrderIR(
        work_order_id="wo-eda",
        run_id="run-context",
        agent_role="eda_driver",
        inputs={"intent": "candidate-a:tool_flow:0"},
        expected_output_schema="ToolRunEvidenceIR[]",
        allowed_tools=["read_file", "run_shell", "task_output", "missing_tool"],
        expected_artifacts=["eda_trajectory", "normalized_evidence"],
    )
    run_state.state.work_orders.append(work_order)
    run_state.state.active_work_orders.append(work_order.work_order_id)

    call, manifest = build_work_order_agent_context(
        work_order=work_order,
        run_state=run_state,
        config=config,
        tool_specs=build_default_registry().specs(),
    )

    assert call.provider == "openai"
    assert call.prompt_cache_key is not None
    assert manifest.layout_audit.readiness == "ready"
    assert manifest.visible_tools == ["read_file", "run_shell", "task_output"]
    assert manifest.omitted_allowed_tools == ["missing_tool"]
    assert manifest.allowed_tools == work_order.allowed_tools
    assert "work-order:wo-eda" in [block.block_id for block in call.dynamic_suffix]
    assert manifest.provider_request_metadata["prompt_cache_key"] == call.prompt_cache_key


def test_work_order_context_uses_role_mode_for_repair() -> None:
    task = load_task("examples/gcd/task.yaml")
    config = RunConfig(provider="fake", model="deterministic", run_root="runs")
    run_state = RunState.start("run-repair-context", task, config)
    work_order = WorkOrderIR(
        work_order_id="wo-repair",
        run_id="run-repair-context",
        agent_role="repair_agent",
        inputs={"intent": "candidate-a:repair:f1"},
        expected_output_schema="RepairAttemptIR",
        allowed_tools=["read_file", "apply_patch"],
    )

    call, manifest = build_work_order_agent_context(
        work_order=work_order,
        run_state=run_state,
        config=config,
        tool_specs=build_default_registry().specs(),
    )

    assert call.mode == "repair"
    assert manifest.mode == "repair"
    assert manifest.visible_tools == ["apply_patch", "read_file"]
    assert manifest.layout_audit.cache_friendly is True
