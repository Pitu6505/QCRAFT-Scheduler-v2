"""Backward-compatible re-export for result unscheduling helpers."""

from qcraft.core.unscheduler import (
    divideResults,
    divide_results,
    proportional_allocation,
    stratified_sampling,
)

proportionalAllocation = proportional_allocation
stratifiedSampling = stratified_sampling

__all__ = [
    "divideResults",
    "divide_results",
    "proportionalAllocation",
    "proportional_allocation",
    "stratifiedSampling",
    "stratified_sampling",
]
