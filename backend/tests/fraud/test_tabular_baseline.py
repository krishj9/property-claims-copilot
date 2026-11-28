import json
import pytest
from pathlib import Path

from app.services.fraud.features import (
    FraudFeatureExtractor,
    DatasetSplitter,
    LeakageGuardError,
    FORBIDDEN_LEAKAGE_COLUMNS,
)
from app.services.fraud.tabular_model import TabularFraudModel, get_fraud_model

@pytest.fixture(scope="session", autouse=True)
def ensure_fixtures():
    base = Path(__file__).resolve().parents[3] / "fixtures" / "fraud"
    file_a = base / "carrier_a_claims.jsonl"
    file_b = base / "carrier_b_claims.jsonl"
    if not file_a.exists() or not file_b.exists():
        import sys
        root_dir = str(Path(__file__).resolve().parents[3])
        if root_dir not in sys.path:
            sys.path.insert(0, root_dir)
        from fixtures.fraud.generate_synthetic_fraud import generate_carrier_data
        generate_carrier_data("carrier_a", 1200, seed=42, base_prevalence=0.08, output_path=str(file_a))
        generate_carrier_data("carrier_b", 1000, seed=43, base_prevalence=0.06, output_path=str(file_b))

def test_leakage_guard_rejects_post_decision_columns():
    """Any record containing post-decision or unverified metadata raises LeakageGuardError."""
    dirty_record = {
        "claimed_amount": 5000.0,
        "payout_amount": 4500.0,  # Post-decision leakage!
    }
    with pytest.raises(LeakageGuardError) as exc:
        FraudFeatureExtractor.extract_features(dirty_record)
    assert "payout_amount" in str(exc.value)

    dirty_record_2 = {
        "claimed_amount": 5000.0,
        "has_exif": True,  # Unverified exploratory metadata!
    }
    with pytest.raises(LeakageGuardError):
        FraudFeatureExtractor.extract_features(dirty_record_2)

def test_temporal_entity_grouped_splitting():
    """No entity appears in more than one split."""
    base = Path(__file__).resolve().parents[3] / "fixtures" / "fraud"
    lines = (base / "carrier_a_claims.jsonl").read_text().strip().splitlines()
    records = [json.loads(line) for line in lines]

    train, cal, val, test = DatasetSplitter.split_temporal_entity_grouped(records)

    train_entities = {r["entity_id"] for r in train}
    cal_entities = {r["entity_id"] for r in cal}
    val_entities = {r["entity_id"] for r in val}
    test_entities = {r["entity_id"] for r in test}

    assert len(train_entities.intersection(test_entities)) == 0
    assert len(train_entities.intersection(cal_entities)) == 0
    assert len(cal_entities.intersection(test_entities)) == 0
    assert len(val_entities.intersection(test_entities)) == 0
    assert len(train) + len(cal) + len(val) + len(test) == len(records)

def test_carrier_a_and_carrier_b_train_and_evaluate_independently():
    """Both Carrier A and Carrier B models train with zero cross-tenant data pooling."""
    base = Path(__file__).resolve().parents[3] / "fixtures" / "fraud"

    for tenant_id in ["carrier_a", "carrier_b"]:
        lines = (base / f"{tenant_id}_claims.jsonl").read_text().strip().splitlines()
        records = [json.loads(line) for line in lines]
        train, cal, val, test = DatasetSplitter.split_temporal_entity_grouped(records)

        # 1. Logistic Regression
        log_model = TabularFraudModel(tenant_id=tenant_id, model_type="logistic")
        log_model.train_and_calibrate(train, cal, val, review_capacity_fraction=0.10)
        metrics_log = log_model.evaluate(test)

        assert metrics_log["pr_auc"] > metrics_log["pr_auc_baseline"]
        assert 0.0 <= metrics_log["brier_score"] <= 1.0

        # 2. Boosted Trees (GBDT)
        gbdt_model = TabularFraudModel(tenant_id=tenant_id, model_type="gbdt")
        gbdt_model.train_and_calibrate(train, cal, val, review_capacity_fraction=0.10)
        metrics_gbdt = gbdt_model.evaluate(test)

        assert metrics_gbdt["pr_auc"] > metrics_gbdt["pr_auc_baseline"]
        assert metrics_gbdt["pr_auc_95_ci"][0] <= metrics_gbdt["pr_auc"] <= metrics_gbdt["pr_auc_95_ci"][1]

        # 3. Predict produces valid probabilities and risk bands
        raw, prob, band = gbdt_model.predict(test[0])
        assert 0.0 <= prob <= 1.0
        assert band in ["low", "moderate", "elevated"]
