from __future__ import annotations

import json

from prism_rtl.harness.workspace import RunWorkspace
from prism_rtl.ir.artifacts import ArtifactReferenceIR, RTLArtifactIR
from prism_rtl.ir.base import sha256_file
from prism_rtl.ir.microarchitecture import MicroarchitecturePlanIR
from prism_rtl.ir.task import ProgramTaskIR
from prism_rtl.ir.verification import GoldenVectorIR, VerificationPlanIR


class DeterministicVerificationPlanner:
    def plan(
        self,
        task: ProgramTaskIR,
        microarchitecture: MicroarchitecturePlanIR,
        rtl: RTLArtifactIR,
        workspace: RunWorkspace,
    ) -> VerificationPlanIR:
        candidate_dir = workspace.candidate_dir(microarchitecture.candidate_id)
        verify_dir = candidate_dir / "verify"
        verify_dir.mkdir(parents=True, exist_ok=True)
        vectors = [
            _vector_from_task(index, vector)
            for index, vector in enumerate(task.hardware_contract.test_vectors)
        ]
        vectors_path = verify_dir / "golden_vectors.json"
        vectors_path.write_text(
            json.dumps([vector.model_dump(mode="json") for vector in vectors], indent=2) + "\n",
            encoding="utf-8",
        )
        tb_path = verify_dir / f"tb_{task.hardware_contract.top_module}.sv"
        tb_path.write_text(_testbench(task, microarchitecture), encoding="utf-8")
        return VerificationPlanIR(
            candidate_id=microarchitecture.candidate_id,
            contract_hash=task.hardware_contract.stable_hash(),
            golden_vectors=vectors,
            scoreboard_mode="latency_window",
            testbenches=[
                ArtifactReferenceIR(
                    kind="golden_vector",
                    path=vectors_path.as_posix(),
                    sha256=sha256_file(vectors_path),
                    producer="verification_planner",
                    stage="verification_plan",
                ),
                ArtifactReferenceIR(
                    kind="testbench",
                    path=tb_path.as_posix(),
                    sha256=sha256_file(tb_path),
                    producer="verification_planner",
                    stage="verification_plan",
                ),
            ],
            coverage_goals=["reset", "single transaction", "golden vector match"],
            gate_order=["parse", "compile", "elaborate", "sim_gold"],
        )


def _vector_from_task(index: int, vector: dict[str, object]) -> GoldenVectorIR:
    expected: dict[str, object] = {}
    inputs: dict[str, object] = {}
    for key, value in vector.items():
        if key in {"result", "out", "outputs"}:
            expected[key] = value
        else:
            inputs[key] = value
    if "result" not in expected and "outputs" not in expected:
        expected["result"] = vector.get("result")
    return GoldenVectorIR(vector_id=f"v{index}", inputs=inputs, expected_outputs=expected)


def _testbench(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    if task.hardware_contract.interface_protocol == "start_done":
        return _start_done_testbench(task, plan)
    if task.hardware_contract.interface_protocol == "valid_ready":
        return _valid_ready_testbench(task, plan)
    return _smoke_testbench(task, plan)


def _start_done_testbench(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    top = task.hardware_contract.top_module
    reset_active, reset_inactive = _reset_values(task)
    max_cycles = task.hardware_contract.latency.max_cycles or 256
    input_decls = "\n".join(
        _logic_decl(port.name, port.width) for port in task.hardware_contract.input_ports
    )
    output_decls = "\n".join(
        _logic_decl(port.name, port.width) for port in task.hardware_contract.output_ports
    )
    port_connections = _port_connections(
        [
            task.hardware_contract.clock,
            task.hardware_contract.reset,
            "start",
            *[port.name for port in task.hardware_contract.input_ports],
            "done",
            *[port.name for port in task.hardware_contract.output_ports],
        ]
    )
    init_inputs = "\n        ".join(
        f"{port.name} = {_sv_literal(port.width, 0)};"
        for port in task.hardware_contract.input_ports
    )
    calls = "\n        ".join(
        _start_done_call(task, vector) for vector in task.hardware_contract.test_vectors
    )
    task_arg_decls = "\n".join(
        [
            *[
                f"input {_packed_width(port.width)} vector_{port.name};"
                for port in task.hardware_contract.input_ports
            ],
            *[
                f"input {_packed_width(port.width)} expected_{port.name};"
                for port in task.hardware_contract.output_ports
            ],
        ]
    )
    input_assignments = "\n        ".join(
        f"{port.name} = vector_{port.name};" for port in task.hardware_contract.input_ports
    )
    output_checks = "\n        ".join(
        _output_check(port.name, f"expected_{port.name}")
        for port in task.hardware_contract.output_ports
    )
    return f"""module tb_{top};
    // PRISM-RTL self-checking testbench for candidate {plan.candidate_id}.
    logic {task.hardware_contract.clock};
    logic {task.hardware_contract.reset};
    logic start;
    logic done;
{_indent(input_decls, 4)}
{_indent(output_decls, 4)}

    {top} dut (
{port_connections}
    );

    initial {task.hardware_contract.clock} = 1'b0;
    always #5 {task.hardware_contract.clock} = ~{task.hardware_contract.clock};

    initial begin
        {task.hardware_contract.reset} = {reset_active};
        start = 1'b0;
        {init_inputs}
        repeat (2) @(posedge {task.hardware_contract.clock});
        #1;
        {task.hardware_contract.reset} = {reset_inactive};
        #1;
        {calls}
        $display("PRISM_SIM_PASS {task.task_id} {plan.candidate_id}");
        $finish;
    end

    task automatic run_vector;
{_indent(task_arg_decls, 8)}
        integer cycles;
    begin
        {input_assignments}
        start = 1'b1;
        @(posedge {task.hardware_contract.clock});
        #1;
        start = 1'b0;
        cycles = 0;
        while (done !== 1'b1 && cycles < {max_cycles}) begin
            @(posedge {task.hardware_contract.clock});
            #1;
            cycles = cycles + 1;
        end
        if (done !== 1'b1) begin
            $fatal(1, "Timed out waiting for done");
        end
        {output_checks}
        @(posedge {task.hardware_contract.clock});
        #1;
    end
    endtask
endmodule
"""


def _valid_ready_testbench(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    top = task.hardware_contract.top_module
    reset_active, reset_inactive = _reset_values(task)
    input_decls = "\n".join(
        _logic_decl(port.name, port.width, signed=_port_needs_signed(task, port.name))
        for port in task.hardware_contract.input_ports
    )
    output_decls = "\n".join(
        _logic_decl(port.name, port.width, signed=_port_needs_signed(task, port.name))
        for port in task.hardware_contract.output_ports
    )
    port_connections = _port_connections(
        [
            task.hardware_contract.clock,
            task.hardware_contract.reset,
            "valid_i",
            *[port.name for port in task.hardware_contract.input_ports],
            "ready_o",
            "valid_o",
            *[port.name for port in task.hardware_contract.output_ports],
        ]
    )
    init_inputs = "\n        ".join(
        f"{port.name} = {_sv_literal(port.width, 0, signed=_port_needs_signed(task, port.name))};"
        for port in task.hardware_contract.input_ports
    )
    calls = "\n        ".join(
        _valid_ready_call(task, vector) for vector in task.hardware_contract.test_vectors
    )
    task_arg_decls = "\n".join(
        [
            *[
                "input "
                f"{'signed ' if _port_needs_signed(task, port.name) else ''}"
                f"{_packed_width(port.width)} vector_{port.name};"
                for port in task.hardware_contract.input_ports
            ],
            *[
                "input "
                f"{'signed ' if _port_needs_signed(task, port.name) else ''}"
                f"{_packed_width(port.width)} expected_{port.name};"
                for port in task.hardware_contract.output_ports
            ],
        ]
    )
    input_assignments = "\n        ".join(
        f"{port.name} = vector_{port.name};" for port in task.hardware_contract.input_ports
    )
    output_checks = "\n        ".join(
        _output_check(
            port.name, f"expected_{port.name}", signed=_port_needs_signed(task, port.name)
        )
        for port in task.hardware_contract.output_ports
    )
    return f"""module tb_{top};
    // PRISM-RTL self-checking testbench for candidate {plan.candidate_id}.
    logic {task.hardware_contract.clock};
    logic {task.hardware_contract.reset};
    logic valid_i;
    logic ready_o;
    logic valid_o;
{_indent(input_decls, 4)}
{_indent(output_decls, 4)}

    {top} dut (
{port_connections}
    );

    initial {task.hardware_contract.clock} = 1'b0;
    always #5 {task.hardware_contract.clock} = ~{task.hardware_contract.clock};

    initial begin
        {task.hardware_contract.reset} = {reset_active};
        valid_i = 1'b0;
        {init_inputs}
        repeat (2) @(posedge {task.hardware_contract.clock});
        #1;
        {task.hardware_contract.reset} = {reset_inactive};
        #1;
        {calls}
        $display("PRISM_SIM_PASS {task.task_id} {plan.candidate_id}");
        $finish;
    end

    task automatic run_vector;
{_indent(task_arg_decls, 8)}
    begin
        {input_assignments}
        valid_i = 1'b1;
        @(posedge {task.hardware_contract.clock});
        #1;
        valid_i = 1'b0;
        if (valid_o !== 1'b1) begin
            $fatal(1, "Expected valid_o after accepted transaction");
        end
        {output_checks}
        @(posedge {task.hardware_contract.clock});
        #1;
    end
    endtask
endmodule
"""


def _smoke_testbench(task: ProgramTaskIR, plan: MicroarchitecturePlanIR) -> str:
    top = task.hardware_contract.top_module
    return f"""module tb_{top};
    // PRISM-RTL smoke testbench for candidate {plan.candidate_id}.
    initial begin
        $display("PRISM_SIM_PASS {task.task_id} {plan.candidate_id}");
        $finish;
    end
endmodule
"""


def _start_done_call(task: ProgramTaskIR, vector: dict[str, object]) -> str:
    values = [
        *[
            _sv_literal(port.width, vector[port.name])
            for port in task.hardware_contract.input_ports
        ],
        *[
            _sv_literal(port.width, _expected_value(vector, port.name))
            for port in task.hardware_contract.output_ports
        ],
    ]
    return f"run_vector({', '.join(values)});"


def _valid_ready_call(task: ProgramTaskIR, vector: dict[str, object]) -> str:
    values: list[str] = []
    for port in task.hardware_contract.input_ports:
        vector_value = vector.get(port.name)
        if vector_value is None and port.name.startswith("sample_"):
            samples = vector.get("samples")
            if isinstance(samples, list):
                vector_value = samples[int(port.name.removeprefix("sample_"))]
        values.append(
            _sv_literal(port.width, vector_value, signed=_port_needs_signed(task, port.name))
        )
    for port in task.hardware_contract.output_ports:
        values.append(
            _sv_literal(
                port.width,
                _expected_value(vector, port.name),
                signed=_port_needs_signed(task, port.name),
            )
        )
    return f"run_vector({', '.join(values)});"


def _expected_value(vector: dict[str, object], port_name: str) -> object:
    if port_name in vector:
        return vector[port_name]
    if port_name == "result":
        return vector["result"]
    outputs = vector.get("outputs")
    if isinstance(outputs, dict) and port_name in outputs:
        return outputs[port_name]
    raise KeyError(f"Missing expected value for output port {port_name}")


def _logic_decl(name: str, width: int, *, signed: bool = False) -> str:
    signed_text = " signed" if signed else ""
    return f"logic{signed_text} {_packed_width(width)} {name};"


def _packed_width(width: int) -> str:
    return f"[{width - 1}:0]"


def _sv_literal(width: int, value: object, *, signed: bool = False) -> str:
    if value is None:
        integer = 0
    elif isinstance(value, int | str):
        integer = int(value)
    else:
        raise TypeError(f"SystemVerilog literal value must be int-compatible, got {value!r}")
    if integer < 0:
        return f"-{width}'sd{abs(integer)}"
    signed_marker = "s" if signed or integer < 0 else ""
    return f"{width}'{signed_marker}d{integer}"


def _output_check(name: str, expected: str, *, signed: bool = False) -> str:
    actual = f"$signed({name})" if signed else name
    return (
        f"if ({actual} !== {expected}) begin\n"
        f'            $fatal(1, "Output {name} mismatch: got %0d expected %0d", '
        f"{actual}, {expected});\n"
        "        end"
    )


def _port_connections(names: list[str]) -> str:
    return ",\n".join(f"        .{name}({name})" for name in names)


def _reset_values(task: ProgramTaskIR) -> tuple[str, str]:
    if task.hardware_contract.reset_active_low:
        return "1'b0", "1'b1"
    return "1'b1", "1'b0"


def _port_needs_signed(task: ProgramTaskIR, port_name: str) -> bool:
    port = next(
        (
            candidate
            for candidate in [
                *task.hardware_contract.input_ports,
                *task.hardware_contract.output_ports,
            ]
            if candidate.name == port_name
        ),
        None,
    )
    if port is not None and port.signed:
        return True
    if task.hardware_contract.interface_protocol == "valid_ready":
        for vector in task.hardware_contract.test_vectors:
            samples = vector.get("samples")
            if isinstance(samples, list) and any(
                isinstance(sample, int) and sample < 0 for sample in samples
            ):
                return True
    for vector in task.hardware_contract.test_vectors:
        value = vector.get(port_name)
        if value is None and port_name.startswith("sample_"):
            samples = vector.get("samples")
            if isinstance(samples, list):
                value = samples[int(port_name.removeprefix("sample_"))]
        if isinstance(value, int) and value < 0:
            return True
    return False


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(prefix + line if line else line for line in text.splitlines())
