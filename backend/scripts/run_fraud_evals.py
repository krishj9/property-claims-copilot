import json
import sys
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.fraud.features import DatasetSplitter
from app.services.fraud.tabular_model import TabularFraudModel

def run_fraud_evals():
    print("=" * 70)
    print("CLAIMS COPILOT — GATE 2 FRAUD ML BASELINE EVALUATION")
    print("=" * 70)

    base = Path(__file__).resolve().parents[2] / "fixtures" / "fraud"

    for tenant_id in ["carrier_a", "carrier_b"]:
        data_file = base / f"{tenant_id}_claims.jsonl"
        if not data_file.exists():
            print(f"ERROR: {data_file} not found. Run fixtures/fraud/generate_synthetic_fraud.py first.")
            sys.exit(1)

        records = [json.loads(line) for line in data_file.read_text(encoding="utf-8").strip().splitlines() if line]
        train, cal, val, test = DatasetSplitter.split_temporal_entity_grouped(records)

        print(f"\n--- {tenant_id.upper()} EVALUATION ---")
        print(f"Splits: Train={len(train)}, Calibration={len(cal)}, Val={len(val)}, Untouched Test={len(test)}")

        # 1. Logistic Regression
        log_model = TabularFraudModel(tenant_id=tenant_id, model_type="logistic")
        log_model.train_and_calibrate(train, cal, val, review_capacity_fraction=0.10)
        metrics_log = log_model.evaluate(test)

        # 2. HistGradientBoostingClassifier (GBDT)
        gbdt_model = TabularFraudModel(tenant_id=tenant_id, model_type="gbdt")
        gbdt_model.train_and_calibrate(train, cal, val, review_capacity_fraction=0.10)
        metrics_gbdt = gbdt_model.evaluate(test)

        print(f"Prevalence (Random PR-AUC Baseline): {metrics_gbdt['prevalence']:.4f}")
        print(f"Logistic Regression PR-AUC:          {metrics_log['pr_auc']:.4f} (Brier: {metrics_log['brier_score']:.4f})")
        print(f"GBDT Boosted Trees PR-AUC:           {metrics_gbdt['pr_auc']:.4f} (95% CI: [{metrics_gbdt['pr_auc_95_ci'][0]}, {metrics_gbdt['pr_auc_95_ci'][1]}])")
        print(f"Precision @ 10% Review Capacity:     {metrics_gbdt['precision_at_capacity']:.4f}")
        print(f"Recall @ 10% Review Capacity:        {metrics_gbdt['recall_at_capacity']:.4f}")
        print(f"False Positive Rate @ Capacity:      {metrics_gbdt['false_positive_rate']:.4f}")
        print(f"Operating Threshold:                 {metrics_gbdt['operating_threshold']:.4f}")

    print("\nALL GATE 2 FRAUD BASELINE EVALUATIONS COMPLETED HONESTLY!")

if __name__ == "__main__":
    run_fraud_evals()
