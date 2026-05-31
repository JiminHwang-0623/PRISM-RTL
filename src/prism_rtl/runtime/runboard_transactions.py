from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from prism_rtl.ir.base import utc_now
from prism_rtl.ir.runboard import RunBoardEventIR, RunBoardIR, RunBoardTransactionIR

TransactionStatus = Literal["committed", "rejected", "rolled_back"]
TransactionEventType = Literal[
    "transaction_committed",
    "transaction_rejected",
    "transaction_rolled_back",
]


class RunBoardTransactionRejected(Exception):
    def __init__(self, transaction: RunBoardTransactionIR) -> None:
        super().__init__(transaction.error or transaction.summary)
        self.transaction = transaction


class RunBoardTransactionRolledBack(Exception):
    def __init__(self, transaction: RunBoardTransactionIR, original: BaseException) -> None:
        super().__init__(transaction.error or transaction.summary)
        self.transaction = transaction
        self.original = original


class RunBoardTransactionManager:
    def __init__(self, runboard: RunBoardIR) -> None:
        self.runboard = runboard

    def commit(
        self,
        *,
        transaction_id: str,
        summary: str,
        apply: Callable[[RunBoardIR], None],
        expected_state_hash: str | None = None,
    ) -> RunBoardTransactionIR:
        before = self.runboard.model_copy(deep=True)
        base_state_hash = before.state_hash
        if expected_state_hash is not None and expected_state_hash != base_state_hash:
            transaction = self._record_transaction(
                transaction_id=transaction_id,
                summary=summary,
                base_state_hash=base_state_hash,
                status="rejected",
                error="RunBoard base state hash did not match expected_state_hash.",
                event_ids=[],
                resulting_state_hash=base_state_hash,
                event_type="transaction_rejected",
            )
            raise RunBoardTransactionRejected(transaction)

        event_start = len(self.runboard.events)
        try:
            apply(self.runboard)
        except BaseException as exc:
            self._restore(before)
            transaction = self._record_transaction(
                transaction_id=transaction_id,
                summary=summary,
                base_state_hash=base_state_hash,
                status="rolled_back",
                error=f"{type(exc).__name__}: {exc}",
                event_ids=[],
                resulting_state_hash=base_state_hash,
                event_type="transaction_rolled_back",
            )
            raise RunBoardTransactionRolledBack(transaction, exc) from exc

        new_event_ids = [event.event_id for event in self.runboard.events[event_start:]]
        return self._record_transaction(
            transaction_id=transaction_id,
            summary=summary,
            base_state_hash=base_state_hash,
            status="committed",
            event_ids=new_event_ids,
            resulting_state_hash=self.runboard.state_hash,
            event_type="transaction_committed",
        )

    def _record_transaction(
        self,
        *,
        transaction_id: str,
        summary: str,
        base_state_hash: str,
        status: TransactionStatus,
        event_ids: list[str],
        resulting_state_hash: str,
        event_type: TransactionEventType,
        error: str | None = None,
    ) -> RunBoardTransactionIR:
        transaction = RunBoardTransactionIR(
            transaction_id=transaction_id,
            run_id=self.runboard.run_id,
            summary=summary,
            base_state_hash=base_state_hash,
            status=status,
            event_ids=event_ids,
            resulting_state_hash=resulting_state_hash,
            error=error,
        )
        self.runboard.transactions.append(transaction)
        self.runboard.events.append(
            RunBoardEventIR(
                event_id=f"event-{len(self.runboard.events) + 1:04d}",
                event_type=event_type,
                summary=summary,
                payload=transaction.model_dump(mode="json"),
            )
        )
        self.runboard.updated_at = utc_now()
        return transaction

    def _restore(self, snapshot: RunBoardIR) -> None:
        for field_name in RunBoardIR.model_fields:
            setattr(self.runboard, field_name, _copy_field(getattr(snapshot, field_name)))


def _copy_field(value: Any) -> Any:
    if hasattr(value, "model_copy"):
        return value.model_copy(deep=True)
    if isinstance(value, list):
        return [
            item.model_copy(deep=True) if hasattr(item, "model_copy") else item for item in value
        ]
    if isinstance(value, dict):
        return dict(value)
    return value
