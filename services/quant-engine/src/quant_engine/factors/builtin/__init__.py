"""The fifteen built-in factor definitions."""

from quant_engine.factors.base import BaseFactor
from quant_engine.factors.builtin import (
    fundamental,
    momentum,
    reversal,
    volatility,
    volume,
)


def builtins() -> tuple[BaseFactor, ...]:
    return (
        *momentum.factors(),
        *reversal.factors(),
        *volume.factors(),
        *volatility.factors(),
        *fundamental.factors(),
    )
