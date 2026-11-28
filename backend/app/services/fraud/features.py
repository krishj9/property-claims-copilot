import json
from datetime import datetime
from typing import Dict, Any, List, Tuple
import numpy as np

# Non-negotiable: Post-decision leakage fields and unverified exploratory metadata
FORBIDDEN_LEAKAGE_COLUMNS = {
    "payout_amount",
    "adjuster_outcome",
    "days_to_close",
    "siu_referral_date",
    "resolution_code",
    "has_exif",
    "gps_declined",
}

FEATURE_COLUMNS = [
    "days_since_policy_inception",
    "claimed_amount_to_dwelling_ratio",
    "prior_claim_count_as_of_loss",
    "reporting_delay_days",
    "evidence_count",
    "is_emergency",
    "peril_code",
]

class LeakageGuardError(ValueError):
    pass

class FraudFeatureExtractor:
    @staticmethod
    def extract_features(record: Dict[str, Any]) -> np.ndarray:
        """Extract pre-decision feature vector from claim record while enforcing leakage guard."""
        # 1. Leakage Guard Check
        leakage = FORBIDDEN_LEAKAGE_COLUMNS.intersection(record.keys())
        if leakage:
            raise LeakageGuardError(f"Post-decision leakage column(s) detected: {sorted(leakage)}")

        vec = []
        for col in FEATURE_COLUMNS:
            val = record.get(col, 0)
            if col == "claimed_amount_to_dwelling_ratio" and val == 0:
                amount = float(record.get("claimed_amount", 0.0))
                limit = float(record.get("policy_dwelling_limit", 350000.0))
                val = round(amount / limit, 4) if limit > 0 else 0.0
            vec.append(float(val))

        return np.array(vec, dtype=np.float32)

class DatasetSplitter:
    @staticmethod
    def split_temporal_entity_grouped(
        records: List[Dict[str, Any]],
        train_ratio: float = 0.55,
        cal_ratio: float = 0.15,
        val_ratio: float = 0.15,
        test_ratio: float = 0.15,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Split records preserving entity grouping (all claims for an entity stay in one split)
        and ordering entities by earliest claim timestamp."""
        # 1. Group records by entity_id
        entity_to_records: Dict[str, List[Dict[str, Any]]] = {}
        entity_earliest_date: Dict[str, datetime] = {}

        for r in records:
            eid = r["entity_id"]
            if eid not in entity_to_records:
                entity_to_records[eid] = []
            entity_to_records[eid].append(r)

            dt = datetime.fromisoformat(r["claim_date"].replace("Z", "+00:00"))
            if eid not in entity_earliest_date or dt < entity_earliest_date[eid]:
                entity_earliest_date[eid] = dt

        # 2. Sort entities chronologically by earliest claim date
        sorted_entities = sorted(entity_to_records.keys(), key=lambda e: entity_earliest_date[e])

        # 3. Partition entity list
        n = len(sorted_entities)
        idx_train = int(n * train_ratio)
        idx_cal = idx_train + int(n * cal_ratio)
        idx_val = idx_cal + int(n * val_ratio)

        train_entities = set(sorted_entities[:idx_train])
        cal_entities = set(sorted_entities[idx_train:idx_cal])
        val_entities = set(sorted_entities[idx_cal:idx_val])
        test_entities = set(sorted_entities[idx_val:])

        # 4. Map back to claim records
        train_set = [r for r in records if r["entity_id"] in train_entities]
        cal_set = [r for r in records if r["entity_id"] in cal_entities]
        val_set = [r for r in records if r["entity_id"] in val_entities]
        test_set = [r for r in records if r["entity_id"] in test_entities]

        return train_set, cal_set, val_set, test_set
