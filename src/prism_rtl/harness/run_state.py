from __future__ import annotations

from prism_rtl.config import RunConfig
from prism_rtl.ir.base import stable_json_hash, utc_now
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.transaction import HarnessStateIR


class RunState:
    def __init__(self, task: ProgramTaskIR, config: RunConfig, state: HarnessStateIR) -> None:
        self.task = task
        self.config = config
        self.state = state

    @classmethod
    def start(cls, run_id: str, task: ProgramTaskIR, config: RunConfig) -> RunState:
        state = HarnessStateIR(
            run_id=run_id,
            task_id=task.task_id,
            task_hash=stable_json_hash(task.model_dump(mode="json")),
            contract_hash=task.hardware_contract.stable_hash(),
        )
        return cls(task=task, config=config, state=state)

    def touch(self) -> None:
        self.state.updated_at = utc_now()
