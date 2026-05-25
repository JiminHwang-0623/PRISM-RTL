from __future__ import annotations

from prism_rtl.ir.transaction import WorkOrderIR


class ContextScheduler:
    def slice_for(self, work_order: WorkOrderIR) -> dict[str, object]:
        return {
            "work_order_id": work_order.work_order_id,
            "role": work_order.agent_role,
            "inputs": work_order.inputs,
            "read_set": [anchor.model_dump(mode="json") for anchor in work_order.read_set],
        }
