"""Result unscheduling (bitstring slicing and shot resampling) across providers."""

from __future__ import annotations

import numpy as np


def proportional_allocation(total_shots: int, new_counts: dict[str, int], user_shots: int) -> dict[str, int]:
    """Allocate counts proportionally to a target user shot budget."""
    if total_shots <= 0 or not new_counts or user_shots <= 0:
        return {}
    proportions = {key: value / total_shots for key, value in new_counts.items()}
    allocated = {key: round(proportions[key] * user_shots) for key in proportions}
    return {key: int(val) for key, val in allocated.items() if val > 0}


def stratified_sampling(total_shots: int, new_counts: dict[str, int], user_shots: int) -> dict[str, int]:
    """Resample counts to match a requested number of shots using empirical probabilities."""
    if total_shots <= 0 or not new_counts or user_shots <= 0:
        return {}
    keys = list(new_counts.keys())
    probabilities = [value / total_shots for value in new_counts.values()]
    sampled_keys = np.random.choice(keys, size=int(user_shots), replace=True, p=probabilities)
    selected_counts: dict[str, int] = {}
    for key in keys:
        count = int(np.count_nonzero(sampled_keys == key))
        if count > 0:
            selected_counts[key] = count
    return selected_counts


def divide_results(
    counts: dict[str, int],
    shots: list[int],
    bit_order: str,
    qb: list[int],
    users: list[str],
    circuit_names: list[str],
    sampling: str = "stratified",
) -> list[dict[tuple[str, str], dict[str, int]]]:
    """
    Divide combined execution bitstring counts into individual per-user counts.

    Args:
        counts: Raw bitstring counts from the quantum backend.
        shots: Requested shot counts for each circuit in the batch.
        bit_order: 'little' (Qiskit/IBM/Azure right-to-left) or 'big' (Braket/AWS left-to-right).
        qb: Qubit count per circuit in composition order.
        users: User/task ID per circuit.
        circuit_names: Circuit name/identifier per circuit.
        sampling: 'stratified' or 'proportional' when total_shots != requested shots.
    """
    result: list[dict[tuple[str, str], dict[str, int]]] = []
    normalized_counts = {str(k).replace(" ", ""): int(v) for k, v in counts.items()}

    for i, target_shots in enumerate(shots):
        new_counts: dict[str, int] = {}
        right_removed_qubits = sum(qb[0:i])
        left_removed_qubits = sum(qb[i + 1 : len(qb)])

        for key, value in normalized_counts.items():
            if bit_order == "big":
                data = key[right_removed_qubits : len(key) - left_removed_qubits]
                data = data[::-1]
            else:
                data = key[left_removed_qubits : len(key) - right_removed_qubits]

            new_counts[data] = new_counts.get(data, 0) + value

        total_shots = sum(new_counts.values())
        if total_shots == target_shots:
            selected_counts = {k: int(v) for k, v in new_counts.items()}
        elif sampling == "proportional":
            selected_counts = proportional_allocation(total_shots, new_counts, target_shots)
        else:
            selected_counts = stratified_sampling(total_shots, new_counts, target_shots)

        result.append({(users[i], circuit_names[i]): selected_counts})

    return result


def divideResults(
    counts: dict,
    shots: list,
    provider: str,
    qb: list,
    users: list,
    circuit_name: list,
) -> list:
    """Backward-compatible wrapper preserving the legacy divideResults signature."""
    bit_order = "big" if str(provider).lower() == "aws" else "little"
    return divide_results(counts, shots, bit_order, qb, users, circuit_name)
