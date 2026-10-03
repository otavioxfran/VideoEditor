"""
Deprecated / Alias module for regression testing.
Per editorial guidelines:
Only datasets with explicit human editor validation are considered HUMAN_GROUND_TRUTH.
The 22 calibration items from the Banco Master development phase are stored in
`video_editor.evaluation.risk_regression_dataset`.
"""
from typing import List
from video_editor.evaluation.schema import RiskGoldItem
from video_editor.evaluation.risk_regression_dataset import get_risk_regression_dataset

def get_risk_gold_dataset() -> List[RiskGoldItem]:
    """
    Returns the calibration regression dataset (Banco Master).
    Preserved for backwards compatibility with regression test runners.
    """
    return get_risk_regression_dataset()
