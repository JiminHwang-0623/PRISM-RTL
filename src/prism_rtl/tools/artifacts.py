from __future__ import annotations

from typing import cast

from prism_rtl.harness.anchors import file_anchor
from prism_rtl.ir.artifacts import ArtifactKind, ArtifactReferenceIR
from prism_rtl.ir.tool import ToolCallIR, ToolConcurrency, ToolResultIR, ToolSideEffect, ToolSpecIR
from prism_rtl.tools.registry import ToolRuntimeContext


class ArtifactRegisterTool:
    spec = ToolSpecIR(
        name="artifact_register",
        description="Register an existing workspace file as a hashed PRISM artifact.",
        input_schema={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "kind": {"type": "string"},
                "producer": {"type": "string"},
                "stage": {"type": "string"},
                "semantic_anchor": {"type": "string"},
            },
            "required": ["path", "kind", "producer", "stage"],
            "additionalProperties": False,
        },
        side_effects=[ToolSideEffect.WRITE],
        concurrency=ToolConcurrency.SERIAL,
        requires_permission=False,
        artifact_policy="always_persist",
    )

    def run(self, call: ToolCallIR, context: ToolRuntimeContext) -> ToolResultIR:
        path = context.resolve_path(str(call.arguments["path"]))
        if not path.is_file():
            raise ValueError(f"artifact path is not a file: {call.arguments['path']}")
        producer = str(call.arguments["producer"])
        stage = str(call.arguments["stage"])
        semantic_anchor = (
            str(call.arguments["semantic_anchor"])
            if "semantic_anchor" in call.arguments
            else None
        )
        relative_path = path.relative_to(context.cwd.resolve()).as_posix()
        raw_anchor = file_anchor(
            path,
            producer=producer,
            stage=stage,
            semantic_anchor=semantic_anchor,
        )
        anchor = raw_anchor.model_copy(
            update={
                "anchor": f"{relative_path}@{raw_anchor.hash}",
                "path": relative_path,
            }
        )
        artifact = ArtifactReferenceIR(
            kind=cast(ArtifactKind, str(call.arguments["kind"])),
            path=relative_path,
            sha256=anchor.hash,
            producer=producer,
            stage=stage,
            anchor=anchor,
        )
        return ToolResultIR(
            tool_call_id=call.tool_call_id,
            tool_name=self.spec.name,
            ok=True,
            summary=f"Registered artifact {relative_path}",
            content=artifact.model_dump_json(indent=2),
            artifact_ids=[relative_path],
            metrics={"bytes": path.stat().st_size},
            metadata={
                "artifact": artifact.model_dump(mode="json"),
                "kind": artifact.kind,
                "sha256": artifact.sha256,
            },
        )
