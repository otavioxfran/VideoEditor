from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

class DatasetSplit(str, Enum):
    CALIBRATION = "CALIBRATION"  # Usado para calibrar prompts e thresholds
    VALIDATION = "VALIDATION"    # Usado para seleção de hiperparâmetros
    HOLDOUT = "HOLDOUT"          # Intocado, avaliação cega final

class HumanDecisionType(str, Enum):
    KEEP = "KEEP"
    CUT = "CUT"
    COMPRESS = "COMPRESS"
    CREATIVE_PAUSE = "CREATIVE_PAUSE"
    FLAG_DISMISSED = "FLAG_DISMISSED"
    FLAG_CONFIRMED = "FLAG_CONFIRMED"

class GoldItem(BaseModel):
    item_id: str
    video_id: str
    split: DatasetSplit
    start_time: float
    end_time: float
    duration: float
    transcript: str
    target_type: str  # "SEGMENT", "SILENCE", "RISK_FLAG", "RETAKE"
    suggested_action: str
    suggested_category: str
    human_action: HumanDecisionType
    editor_notes: Optional[str] = None
    created_at: str

class BenchmarkReport(BaseModel):
    total_items: int
    split: DatasetSplit
    auto_cut_precision: float
    auto_cut_recall: float
    creative_pause_false_cut_rate: float
    retake_precision: float
    retake_recall: float
    risk_false_positive_rate: float
    title_approval_rate: Optional[float] = None
    evaluation_timestamp: str

class LabelSource(str, Enum):
    HUMAN_REVIEW = "HUMAN_REVIEW"
    AGENT_CURATED = "AGENT_CURATED"
    SYSTEM_REVIEWED = "SYSTEM_REVIEWED"
    SYSTEM_HEURISTIC = "SYSTEM_HEURISTIC"
    SYNTHETIC_TEST = "SYNTHETIC_TEST"
    IMPORTED = "IMPORTED"

class RiskGoldItem(BaseModel):
    segment_id: int
    video_id: str
    transcript: str
    split: DatasetSplit = DatasetSplit.CALIBRATION
    label_source: LabelSource = LabelSource.SYSTEM_HEURISTIC
    expected_risk_categories: List[str] = Field(default_factory=list)  # e.g. ["LEGAL_REVIEW", "FACT_CHECK", "MONETIZATION_REVIEW"]
    expected_severity: Optional[str] = None  # LOW, MEDIUM, HIGH
    expected_discourse_type: Optional[str] = None
    expected_target: Optional[str] = None
    human_notes: str = ""

class RiskEvaluationReport(BaseModel):
    total_segments: int
    legal_precision: Optional[float] = None
    legal_recall: Optional[float] = None
    fact_check_precision: Optional[float] = None
    fact_check_recall: Optional[float] = None
    privacy_precision: Optional[float] = None
    privacy_recall: Optional[float] = None
    monetization_precision: Optional[float] = None
    monetization_recall: Optional[float] = None
    ambiguous_count: int = 0
    positive_ground_truth_count: Dict[str, int] = Field(default_factory=dict)
    positive_prediction_count: Dict[str, int] = Field(default_factory=dict)
    true_positives: Dict[str, int] = Field(default_factory=dict)
    false_positives: Dict[str, int] = Field(default_factory=dict)
    false_negatives: Dict[str, int] = Field(default_factory=dict)
    report_timestamp: str

    def format_metric(self, val: Optional[float], metric_type: str = "precision") -> str:
        if val is None:
            if metric_type == "precision":
                return "N/A (no positive predictions)"
            else:
                return "N/A (no positive ground-truth cases)"
        return f"{val * 100:.2f}%"
