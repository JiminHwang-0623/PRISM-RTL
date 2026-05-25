from __future__ import annotations

import uuid

import pytest

from prism_rtl.config import RunConfig
from prism_rtl.harness.anchors import ir_anchor
from prism_rtl.harness.run_state import RunState
from prism_rtl.harness.task_loader import load_task
from prism_rtl.harness.transaction import TransactionManager, TransactionRejected
from prism_rtl.ir.program import ProgramAnalysisIR
from prism_rtl.ir.transaction import ProposalEnvelopeIR, ProposalIntentIR


def test_transaction_rejects_stale_base_hash() -> None:
    task = load_task("examples/gcd/task.yaml")
    run_state = RunState.start("run", task, RunConfig(dry_run=True))
    tx = TransactionManager(run_state)
    analysis = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={})
    anchor = ir_anchor("program_analysis", analysis, producer="test", stage="program_analysis")
    state_hash_before_rejection = run_state.state.state_hash

    proposal = ProposalEnvelopeIR(
        proposal_id=uuid.uuid4().hex,
        run_id="run",
        agent_role="program_analyzer",
        base_state_hash="stale",
        read_set=[],
        write_set=[anchor],
        intent=ProposalIntentIR(stage="program_analysis", summary="stale"),
        program_analysis=analysis,
    )

    with pytest.raises(TransactionRejected) as error:
        tx.commit(proposal)

    assert run_state.state.state_hash == state_hash_before_rejection
    assert len(run_state.state.conflicts) == 1
    assert run_state.state.conflicts[0].conflict_id == error.value.conflict.conflict_id
    assert run_state.state.conflicts[0].conflict_class == "stale_read"
    assert run_state.state.conflicts[0].proposal_id == proposal.proposal_id


def test_transaction_rejects_stale_read_anchor() -> None:
    task = load_task("examples/gcd/task.yaml")
    run_state = RunState.start("run", task, RunConfig(dry_run=True))
    tx = TransactionManager(run_state)
    first = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={"a": "1"})
    first_anchor = ir_anchor("program_analysis", first, producer="test", stage="program_analysis")
    tx.commit(
        ProposalEnvelopeIR(
            proposal_id=uuid.uuid4().hex,
            run_id="run",
            agent_role="program_analyzer",
            base_state_hash=run_state.state.state_hash,
            read_set=[],
            write_set=[first_anchor],
            intent=ProposalIntentIR(stage="program_analysis", summary="first"),
            program_analysis=first,
        )
    )

    stale = first_anchor.model_copy(update={"hash": "old"})
    second = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={"a": "2"})
    second_anchor = ir_anchor(
        "program_analysis_2", second, producer="test", stage="program_analysis"
    )
    state_hash_before_rejection = run_state.state.state_hash

    with pytest.raises(TransactionRejected) as error:
        tx.commit(
            ProposalEnvelopeIR(
                proposal_id=uuid.uuid4().hex,
                run_id="run",
                agent_role="reviewer",
                base_state_hash=run_state.state.state_hash,
                read_set=[stale],
                write_set=[second_anchor],
                intent=ProposalIntentIR(stage="ranking", summary="stale read"),
            )
        )

    assert run_state.state.state_hash == state_hash_before_rejection
    assert len(run_state.state.conflicts) == 1
    assert run_state.state.conflicts[0].conflict_id == error.value.conflict.conflict_id
    assert run_state.state.conflicts[0].conflict_class == "stale_read"
    assert run_state.state.conflicts[0].anchors == [first_anchor.anchor]


def test_transaction_records_incompatible_write_conflict() -> None:
    task = load_task("examples/gcd/task.yaml")
    run_state = RunState.start("run", task, RunConfig(dry_run=True))
    tx = TransactionManager(run_state)
    first = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={"a": "1"})
    first_anchor = ir_anchor("program_analysis", first, producer="test", stage="program_analysis")
    tx.commit(
        ProposalEnvelopeIR(
            proposal_id=uuid.uuid4().hex,
            run_id="run",
            agent_role="program_analyzer",
            base_state_hash=run_state.state.state_hash,
            read_set=[],
            write_set=[first_anchor],
            intent=ProposalIntentIR(stage="program_analysis", summary="first"),
            program_analysis=first,
        )
    )
    replacement = ProgramAnalysisIR(task_id="gcd", language="python", source_hashes={"a": "2"})
    replacement_anchor = ir_anchor(
        "program_analysis", replacement, producer="test", stage="program_analysis"
    )
    state_hash_before_rejection = run_state.state.state_hash

    with pytest.raises(TransactionRejected) as error:
        tx.commit(
            ProposalEnvelopeIR(
                proposal_id=uuid.uuid4().hex,
                run_id="run",
                agent_role="program_analyzer",
                base_state_hash=run_state.state.state_hash,
                read_set=[],
                write_set=[replacement_anchor],
                intent=ProposalIntentIR(
                    stage="program_analysis", summary="conflicting replacement"
                ),
                program_analysis=replacement,
            )
        )

    assert run_state.state.state_hash == state_hash_before_rejection
    assert len(run_state.state.conflicts) == 1
    assert run_state.state.conflicts[0].conflict_id == error.value.conflict.conflict_id
    assert run_state.state.conflicts[0].conflict_class == "incompatible_write"
    assert run_state.state.conflicts[0].anchors == [first_anchor.anchor]
