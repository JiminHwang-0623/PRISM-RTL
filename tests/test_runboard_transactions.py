from __future__ import annotations

import pytest

from prism_rtl.ir.runboard import RunBoardIR
from prism_rtl.runtime.runboard_transactions import (
    RunBoardTransactionManager,
    RunBoardTransactionRejected,
    RunBoardTransactionRolledBack,
)


def test_runboard_transaction_commits_mutation_and_records_event_ids() -> None:
    runboard = RunBoardIR(run_id="run-tx")
    base_hash = runboard.state_hash

    transaction = RunBoardTransactionManager(runboard).commit(
        transaction_id="tx-1",
        summary="register task input",
        expected_state_hash=base_hash,
        apply=lambda board: board.record_input_hash("input:task", "abc123"),
    )

    assert runboard.input_hashes == {"input:task": "abc123"}
    assert transaction.status == "committed"
    assert transaction.base_state_hash == base_hash
    assert transaction.resulting_state_hash == runboard.state_hash
    assert transaction.event_ids == ["event-0001"]
    assert [event.event_type for event in runboard.events] == [
        "input_registered",
        "transaction_committed",
    ]
    assert runboard.transactions == [transaction]


def test_runboard_transaction_rejects_stale_expected_hash_without_semantic_mutation() -> None:
    runboard = RunBoardIR(run_id="run-tx")
    base_hash = runboard.state_hash

    with pytest.raises(RunBoardTransactionRejected) as error:
        RunBoardTransactionManager(runboard).commit(
            transaction_id="tx-stale",
            summary="stale update",
            expected_state_hash="stale",
            apply=lambda board: board.record_input_hash("input:task", "abc123"),
        )

    assert runboard.state_hash == base_hash
    assert runboard.input_hashes == {}
    assert error.value.transaction.status == "rejected"
    assert runboard.transactions == [error.value.transaction]
    assert [event.event_type for event in runboard.events] == ["transaction_rejected"]


def test_runboard_transaction_rolls_back_partial_mutation_on_error() -> None:
    runboard = RunBoardIR(run_id="run-tx")
    base_hash = runboard.state_hash

    def mutate_then_fail(board: RunBoardIR) -> None:
        board.record_input_hash("input:task", "abc123")
        board.record_note("temporary note")
        raise RuntimeError("boom")

    with pytest.raises(RunBoardTransactionRolledBack) as error:
        RunBoardTransactionManager(runboard).commit(
            transaction_id="tx-boom",
            summary="bad update",
            expected_state_hash=base_hash,
            apply=mutate_then_fail,
        )

    assert isinstance(error.value.original, RuntimeError)
    assert runboard.state_hash == base_hash
    assert runboard.input_hashes == {}
    assert error.value.transaction.status == "rolled_back"
    assert runboard.transactions == [error.value.transaction]
    assert [event.event_type for event in runboard.events] == ["transaction_rolled_back"]
