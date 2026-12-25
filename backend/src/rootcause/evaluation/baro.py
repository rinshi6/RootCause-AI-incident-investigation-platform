"""BARO's root cause ranking, as an outside baseline.

Reimplemented from RCAEval (`RCAEval/e2e/baro.py`, MIT License, Copyright (c) Luan Pham)
for Pham et al., "BARO: Robust Root Cause Analysis for Microservices via Multivariate
Bayesian Online Change Point Detection", FSE 2024. Only the ranking step is included.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

# As in scikit-learn's RobustScaler: smaller ranges are rounding noise.
_ZERO = 10 * float(np.finfo(np.float64).eps)


@dataclass(frozen=True)
class Baro:
    name: str = "baro"

    def score(self, before: pd.DataFrame, after: pd.DataFrame) -> pd.Series:
        """Largest increase over the earlier median, in interquartile ranges."""
        before, after = before.ffill().fillna(0.0), after.ffill().fillna(0.0)
        changing = (before.nunique() > 1) & (after.nunique() > 1)
        before, after = before.loc[:, changing], after.loc[:, changing]
        # The original converts memory to megabytes. That matters when the range is zero,
        # because the range is then replaced by 1, in whatever unit the metric has.
        units = pd.Series({c: 1e6 if c.endswith("_mem") else 1.0 for c in before.columns})
        before, after = before / units, after / units
        spread = before.quantile(0.75) - before.quantile(0.25)
        return ((after - before.median()) / spread.where(spread > _ZERO, 1.0)).max()
