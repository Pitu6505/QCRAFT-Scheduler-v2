"""Safe AST-based and sandboxed loaders for quantum circuit code in multiple languages."""

from __future__ import annotations

import ast
import math
import re
from typing import Any

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit.library import MCXGate, XGate, YGate, ZGate


_SAFE_MATH: dict[str, Any] = {
    "pi": math.pi,
    "tau": math.tau,
    "e": math.e,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "arcsin": math.asin,
    "arccos": math.acos,
    "arctan": math.atan,
    "exp": math.exp,
    "log": math.log,
    "abs": abs,
    "int": int,
    "float": float,
}


def detect_format(source: str) -> str:
    """Heuristically detect the quantum language/format of a source string."""
    raw = source.strip()
    lower = raw.lower()

    if "algassert.com/quirk" in lower or (raw.startswith("circuit=") or (raw.startswith("{") and '"cols"' in raw)):
        return "quirk"
    if "OPENQASM 3" in raw or re.search(r"^\s*OPENQASM\s+3", raw, re.MULTILINE):
        return "openqasm3"
    if "OPENQASM 2" in raw or re.search(r"^\s*OPENQASM\s+2", raw, re.MULTILINE):
        return "openqasm2"
    if "@__quantum__qis__" in raw or "target datalayout" in raw or "define void @" in raw:
        return "qir"
    if "pennylane" in lower or "@qml." in raw or "qml." in raw:
        return "pennylane"
    if "import cirq" in lower or "cirq.circuit" in lower or "cirq.linequbit" in lower:
        return "cirq"
    if "braket.circuits" in lower or "from braket" in lower:
        return "braket"
    if "qiskit" in lower or "QuantumCircuit(" in raw:
        return "qiskit"
    if ("operation " in raw and ("Qubit[" in raw or "Qubit()" in raw)) or "Std.Intrinsic" in raw or "Microsoft.Quantum" in raw:
        return "qsharp"
    if re.search(r"^\s*qubit\s*\[\s*\d+\s*\]", raw, re.MULTILINE):
        return "openqasm3"
    if re.search(r"^\s*qreg\s+\w+\s*\[\s*\d+\s*\]", raw, re.MULTILINE):
        return "openqasm2"
    raise ValueError("Unable to detect circuit source format.")


def _safe_eval_expr(node: ast.AST, env: dict[str, Any]) -> Any:
    """Evaluate a restricted Python AST expression without dangerous builtins."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in _SAFE_MATH:
            return _SAFE_MATH[node.id]
        raise ValueError(f"Unsupported identifier in expression: {node.id}")
    if isinstance(node, ast.Attribute):
        base = _safe_eval_expr(node.value, env)
        if base is np and hasattr(np, node.attr):
            return getattr(np, node.attr)
        if base is math and hasattr(math, node.attr):
            return getattr(math, node.attr)
        if hasattr(base, node.attr) and not node.attr.startswith("_"):
            return getattr(base, node.attr)
        raise ValueError(f"Unsupported attribute access: {node.attr}")
    if isinstance(node, ast.UnaryOp):
        operand = _safe_eval_expr(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return +operand
    if isinstance(node, ast.BinOp):
        left = _safe_eval_expr(node.left, env)
        right = _safe_eval_expr(node.right, env)
        ops = {
            ast.Add: lambda a, b: a + b,
            ast.Sub: lambda a, b: a - b,
            ast.Mult: lambda a, b: a * b,
            ast.Div: lambda a, b: a / b,
            ast.FloorDiv: lambda a, b: a // b,
            ast.Pow: lambda a, b: a ** b,
            ast.Mod: lambda a, b: a % b,
        }
        op_fn = ops.get(type(node.op))
        if op_fn:
            return op_fn(left, right)
    if isinstance(node, ast.Call):
        func = _safe_eval_expr(node.func, env)
        args = [_safe_eval_expr(a, env) for a in node.args]
        kwargs = {kw.arg: _safe_eval_expr(kw.value, env) for kw in node.keywords if kw.arg}
        return func(*args, **kwargs)
    if isinstance(node, ast.Subscript):
        target = _safe_eval_expr(node.value, env)
        index = _safe_eval_expr(node.slice, env)
        return target[index]
    if isinstance(node, ast.List):
        return [_safe_eval_expr(e, env) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_safe_eval_expr(e, env) for e in node.elts)
    raise ValueError(f"Unsupported AST node: {type(node).__name__}")


def _parse_python_tolerant(code: str) -> ast.Module:
    """Parse Python code, ignoring top-level 'return ...' lines found in legacy scripts."""
    try:
        return ast.parse(code)
    except SyntaxError:
        cleaned_lines = [
            line for line in code.splitlines()
            if not re.match(r"^\s*return\b", line)
        ]
        return ast.parse("\n".join(cleaned_lines))


def load_qiskit_code(code: str) -> QuantumCircuit:
    """Safely parse Qiskit Python code into a QuantumCircuit without executing legacy runtime calls."""
    tree = _parse_python_tolerant(code)
    env: dict[str, Any] = {
        "np": np,
        "math": math,
        "QuantumRegister": QuantumRegister,
        "ClassicalRegister": ClassicalRegister,
        "QuantumCircuit": QuantumCircuit,
        "MCXGate": MCXGate,
        "XGate": XGate,
        "YGate": YGate,
        "ZGate": ZGate,
    }

    qregs: dict[str, QuantumRegister] = {}
    cregs: dict[str, ClassicalRegister] = {}
    circuits: dict[str, QuantumCircuit] = {}
    last_circuit: QuantumCircuit | None = None

    def _handle_circuit_call(call: ast.Call) -> None:
        nonlocal last_circuit
        # Handle chained .c_if(creg_or_bit, val)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "c_if":
            inner = call.func.value
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute):
                circ_obj = env.get(getattr(inner.func.value, "id", ""))
                if isinstance(circ_obj, QuantumCircuit):
                    c_target = _safe_eval_expr(call.args[0], env)
                    c_val = int(_safe_eval_expr(call.args[1], env))
                    gate_name = inner.func.attr
                    gate_args = [_safe_eval_expr(a, env) for a in inner.args]
                    gate_kwargs = {kw.arg: _safe_eval_expr(kw.value, env) for kw in inner.keywords if kw.arg}
                    with circ_obj.if_test((c_target, c_val)):
                        getattr(circ_obj, gate_name)(*gate_args, **gate_kwargs)
                    return

        if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
            obj_name = call.func.value.id
            circ_obj = circuits.get(obj_name)
            if isinstance(circ_obj, QuantumCircuit):
                method_name = call.func.attr
                if method_name in {"draw", "qasm"}:
                    return
                args = [_safe_eval_expr(a, env) for a in call.args]
                kwargs = {kw.arg: _safe_eval_expr(kw.value, env) for kw in call.keywords if kw.arg}
                getattr(circ_obj, method_name)(*args, **kwargs)
                last_circuit = circ_obj

    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            var_name = stmt.targets[0].id
            val = stmt.value
            if isinstance(val, ast.Call) and isinstance(val.func, ast.Name):
                fn_name = val.func.id
                if fn_name == "QuantumRegister":
                    reg = _safe_eval_expr(val, env)
                    qregs[var_name] = reg
                    env[var_name] = reg
                    continue
                if fn_name == "ClassicalRegister":
                    reg = _safe_eval_expr(val, env)
                    cregs[var_name] = reg
                    env[var_name] = reg
                    continue
                if fn_name == "QuantumCircuit":
                    circ = _safe_eval_expr(val, env)
                    circuits[var_name] = circ
                    env[var_name] = circ
                    last_circuit = circ
                    continue
                if fn_name == "MCMT":
                    gate_arg = _safe_eval_expr(val.args[0], env)
                    num_ctrl = int(_safe_eval_expr(val.args[1], env))
                    env[var_name] = gate_arg.control(num_ctrl)
                    continue
            # Try evaluating simple variable/parameter assignments (e.g., theta = np.pi/2)
            try:
                evaluated = _safe_eval_expr(val, env)
                env[var_name] = evaluated
            except Exception:
                pass
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            try:
                _handle_circuit_call(stmt.value)
            except Exception:
                pass

    if last_circuit is None:
        raise ValueError("No Qiskit QuantumCircuit definition found in source.")
    return last_circuit


def load_braket_code(code: str) -> Any:
    """Safely parse Amazon Braket Python code into a braket.circuits.Circuit."""
    from braket.circuits import Circuit

    tree = _parse_python_tolerant(code)
    env: dict[str, Any] = {"np": np, "math": math, "Circuit": Circuit}
    circuits: dict[str, Circuit] = {}
    last_circuit: Circuit | None = None

    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            var_name = stmt.targets[0].id
            try:
                evaluated = _safe_eval_expr(stmt.value, env)
                env[var_name] = evaluated
                if isinstance(evaluated, Circuit):
                    circuits[var_name] = evaluated
                    last_circuit = evaluated
            except Exception:
                pass
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
                obj = circuits.get(call.func.value.id)
                if isinstance(obj, Circuit):
                    method_name = call.func.attr
                    if method_name == "measure":
                        continue
                    args = [_safe_eval_expr(a, env) for a in call.args]
                    kwargs = {kw.arg: _safe_eval_expr(kw.value, env) for kw in call.keywords if kw.arg}
                    getattr(obj, method_name)(*args, **kwargs)
                    last_circuit = obj

    if last_circuit is None:
        raise ValueError("No Amazon Braket Circuit definition found in source.")
    return last_circuit


def load_cirq_code(code: str) -> Any:
    """Safely execute restricted Cirq Python code to obtain a cirq.Circuit."""
    import cirq

    tree = _parse_python_tolerant(code)
    # Strip imports and run in restricted globals
    filtered_body = [
        node for node in tree.body
        if not isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    mod = ast.Module(body=filtered_body, type_ignores=[])
    ast.fix_missing_locations(mod)

    safe_globals: dict[str, Any] = {
        "__builtins__": {
            "range": range,
            "len": len,
            "int": int,
            "float": float,
            "list": list,
            "tuple": tuple,
            "dict": dict,
            "enumerate": enumerate,
            "zip": zip,
            "min": min,
            "max": max,
            "sum": sum,
            "abs": abs,
            "round": round,
            "print": lambda *a, **kw: None,
        },
        "cirq": cirq,
        "np": np,
        "numpy": np,
        "math": math,
        "pi": math.pi,
    }
    local_ns: dict[str, Any] = {}
    exec(compile(mod, "<cirq_circuit>", "exec"), safe_globals, local_ns)

    for candidate in reversed(list(local_ns.values())):
        if isinstance(candidate, cirq.Circuit):
            return candidate
    raise ValueError("No Cirq Circuit object found in source.")


def load_pennylane_code(code: str) -> Any:
    """Safely load PennyLane Python code into a QuantumScript / QuantumTape."""
    import pennylane as qml

    tree = _parse_python_tolerant(code)
    filtered_body = [
        node for node in tree.body
        if not isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    mod = ast.Module(body=filtered_body, type_ignores=[])
    ast.fix_missing_locations(mod)

    safe_globals: dict[str, Any] = {
        "__builtins__": {
            "range": range,
            "len": len,
            "int": int,
            "float": float,
            "list": list,
            "tuple": tuple,
            "dict": dict,
            "enumerate": enumerate,
            "zip": zip,
            "min": min,
            "max": max,
            "sum": sum,
            "abs": abs,
            "round": round,
            "print": lambda *a, **kw: None,
        },
        "qml": qml,
        "pennylane": qml,
        "np": np,
        "numpy": np,
        "math": math,
        "pi": math.pi,
    }
    local_ns: dict[str, Any] = {}
    exec(compile(mod, "<pennylane_circuit>", "exec"), safe_globals, local_ns)

    for candidate in reversed(list(local_ns.values())):
        if isinstance(candidate, qml.tape.QuantumTape):
            return candidate
    for candidate in reversed(list(local_ns.values())):
        if isinstance(candidate, qml.tape.QuantumScript):
            return qml.tape.QuantumTape(candidate.operations, candidate.measurements)
    for candidate in reversed(list(local_ns.values())):
        if hasattr(candidate, "func") and isinstance(candidate, qml.QNode):
            with qml.queuing.AnnotatedQueue() as q:
                candidate.func()
            return qml.tape.QuantumTape.from_queue(q)
    for candidate in reversed(list(local_ns.values())):
        if callable(candidate):
            try:
                with qml.queuing.AnnotatedQueue() as q:
                    candidate()
                tape = qml.tape.QuantumTape.from_queue(q)
                if len(tape.operations) > 0:
                    return tape
            except Exception:
                continue
    raise ValueError("No PennyLane QNode, QuantumScript, or circuit function found in source.")


def load_qsharp_code(code: str) -> QuantumCircuit:
    """Parse a Q# operation into a Qiskit QuantumCircuit."""
    qubit_count = 0
    reg_offsets: dict[str, int] = {}

    # Match `use q = Qubit[N];`
    for match in re.finditer(r"use\s+(\w+)\s*=\s*Qubit\[(\d+)\]\s*;", code):
        name, count = match.group(1), int(match.group(2))
        reg_offsets[name] = qubit_count
        qubit_count += count

    # Match `use q = Qubit();`
    for match in re.finditer(r"use\s+(\w+)\s*=\s*Qubit\(\s*\)\s*;", code):
        name = match.group(1)
        reg_offsets[name] = qubit_count
        qubit_count += 1

    # Match `use (a, b, ...) = (Qubit(), ...);`
    for match in re.finditer(r"use\s+\(([^)]+)\)\s*=\s*\(([^)]+)\)\s*;", code):
        names = [n.strip() for n in match.group(1).split(",")]
        for name in names:
            reg_offsets[name] = qubit_count
            qubit_count += 1

    if qubit_count == 0:
        raise ValueError("No Qubit allocations found in Q# source.")

    qreg = QuantumRegister(qubit_count, "q")
    creg = ClassicalRegister(qubit_count, "c")
    qc = QuantumCircuit(qreg, creg)

    def _resolve_qubit(expr: str) -> int:
        expr = expr.strip()
        arr = re.match(r"^(\w+)\[(\d+)\]$", expr)
        if arr:
            base, idx = arr.group(1), int(arr.group(2))
            if base in reg_offsets:
                return reg_offsets[base] + idx
        if expr in reg_offsets:
            return reg_offsets[expr]
        raise ValueError(f"Unknown Q# qubit reference: {expr}")

    def _eval_angle(expr: str) -> float:
        expr_clean = expr.strip().replace("PI()", "pi")
        return float(eval(expr_clean, {"__builtins__": None}, _SAFE_MATH))

    # Process line by line statements ending with ;
    c_idx = 0
    for raw_line in code.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line or line.startswith(("namespace", "open", "import", "operation", "use ", "return", "{", "}", "let ")):
            continue
        stmt = line.rstrip(";")

        # Adjoint S / T
        m_adj = re.match(r"^Adjoint\s+(S|T)\(([^)]+)\)$", stmt)
        if m_adj:
            gate, q_expr = m_adj.group(1), m_adj.group(2)
            q_idx = _resolve_qubit(q_expr)
            if gate == "S":
                qc.sdg(qreg[q_idx])
            else:
                qc.tdg(qreg[q_idx])
            continue

        # Controlled gate: Controlled X([q[0], q[1]], q[2])
        m_ctrl = re.match(r"^Controlled\s+(X|Y|Z|H)\(\[([^\]]+)\],\s*([^)]+)\)$", stmt)
        if m_ctrl:
            gate, ctrls_str, tgt_str = m_ctrl.group(1), m_ctrl.group(2), m_ctrl.group(3)
            ctrls = [_resolve_qubit(c) for c in ctrls_str.split(",")]
            tgt = _resolve_qubit(tgt_str)
            gate_map = {"X": XGate, "Y": YGate, "Z": ZGate}
            if len(ctrls) == 1 and gate == "X":
                qc.cx(qreg[ctrls[0]], qreg[tgt])
            elif len(ctrls) == 1 and gate == "Y":
                qc.cy(qreg[ctrls[0]], qreg[tgt])
            elif len(ctrls) == 1 and gate == "Z":
                qc.cz(qreg[ctrls[0]], qreg[tgt])
            elif gate in gate_map:
                qc.append(gate_map[gate]().control(len(ctrls)), [qreg[c] for c in ctrls] + [qreg[tgt]])
            continue

        m_call = re.match(r"^(\w+)\((.*)\)$", stmt)
        if not m_call:
            continue
        op, args_str = m_call.group(1), m_call.group(2)
        args = [a.strip() for a in args_str.split(",") if a.strip()]

        if op in {"H", "X", "Y", "Z", "S", "T"} and len(args) == 1:
            q_idx = _resolve_qubit(args[0])
            getattr(qc, op.lower())(qreg[q_idx])
        elif op in {"Rx", "Ry", "Rz"} and len(args) == 2:
            angle = _eval_angle(args[0])
            q_idx = _resolve_qubit(args[1])
            getattr(qc, op.lower())(angle, qreg[q_idx])
        elif op in {"CNOT", "CX"} and len(args) == 2:
            qc.cx(qreg[_resolve_qubit(args[0])], qreg[_resolve_qubit(args[1])])
        elif op == "CY" and len(args) == 2:
            qc.cy(qreg[_resolve_qubit(args[0])], qreg[_resolve_qubit(args[1])])
        elif op == "CZ" and len(args) == 2:
            qc.cz(qreg[_resolve_qubit(args[0])], qreg[_resolve_qubit(args[1])])
        elif op == "SWAP" and len(args) == 2:
            qc.swap(qreg[_resolve_qubit(args[0])], qreg[_resolve_qubit(args[1])])
        elif op == "CCNOT" and len(args) == 3:
            qc.ccx(
                qreg[_resolve_qubit(args[0])],
                qreg[_resolve_qubit(args[1])],
                qreg[_resolve_qubit(args[2])],
            )
        elif op in {"M", "MResetZ"} and len(args) == 1:
            q_idx = _resolve_qubit(args[0])
            qc.measure(qreg[q_idx], creg[q_idx])
            c_idx += 1

    return qc
