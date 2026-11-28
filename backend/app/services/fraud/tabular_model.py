import json
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import precision_recall_curve, auc, brier_score_loss

from app.services.fraud.features import FraudFeatureExtractor, DatasetSplitter

class TabularFraudModel:
    def __init__(self, tenant_id: str, model_type: str = "gbdt"):
        self.tenant_id = tenant_id
        self.model_type = model_type
        self.base_estimator = None
        self.calibrator = None
        self.threshold = 0.5
        self.model_version = f"{tenant_id}-{model_type}-v1.0"
        self.feature_version = "v1.0-predecision-only"
        self.calibration_version = "platt-heldout-v1.0"

    def train_and_calibrate(
        self,
        train_records: List[Dict[str, Any]],
        cal_records: List[Dict[str, Any]],
        val_records: List[Dict[str, Any]],
        review_capacity_fraction: float = 0.10,
    ) -> Dict[str, Any]:
        """Train base model on train_records, calibrate on cal_records, and tune threshold on val_records."""
        X_train = np.array([FraudFeatureExtractor.extract_features(r) for r in train_records])
        y_train = np.array([r["siu_flag_label"] for r in train_records])

        X_cal = np.array([FraudFeatureExtractor.extract_features(r) for r in cal_records])
        y_cal = np.array([r["siu_flag_label"] for r in cal_records])

        X_val = np.array([FraudFeatureExtractor.extract_features(r) for r in val_records])
        y_val = np.array([r["siu_flag_label"] for r in val_records])

        # 1. Train base estimator
        if self.model_type == "logistic":
            base = LogisticRegression(class_weight="balanced", random_state=42, max_iter=500)
        else:
            base = HistGradientBoostingClassifier(random_state=42, max_iter=100)

        base.fit(X_train, y_train)
        self.base_estimator = base

        # 2. Platt scaling on held-out calibration set
        cal_raw = base.predict_proba(X_cal)[:, 1].reshape(-1, 1)
        calibrator = LogisticRegression(random_state=42)
        calibrator.fit(cal_raw, y_cal)
        self.calibrator = calibrator

        # 3. Select threshold on validation set based on declared review capacity budget
        val_raw = base.predict_proba(X_val)[:, 1].reshape(-1, 1)
        val_probs = calibrator.predict_proba(val_raw)[:, 1]
        sorted_probs = np.sort(val_probs)
        cutoff_idx = int((1.0 - review_capacity_fraction) * len(sorted_probs))
        self.threshold = float(sorted_probs[min(cutoff_idx, len(sorted_probs) - 1)])

        return {
            "tenant_id": self.tenant_id,
            "model_type": self.model_type,
            "train_samples": len(train_records),
            "cal_samples": len(cal_records),
            "val_samples": len(val_records),
            "operating_threshold": round(self.threshold, 4),
            "review_capacity_fraction": review_capacity_fraction,
        }

    def evaluate(self, test_records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Evaluate calibrated model on untouched test set with PR-AUC, Brier score, and bootstrap CI."""
        if not self.base_estimator or not self.calibrator:
            raise RuntimeError("Model must be trained before evaluation")

        X_test = np.array([FraudFeatureExtractor.extract_features(r) for r in test_records])
        y_test = np.array([r["siu_flag_label"] for r in test_records])

        raw_scores = self.base_estimator.predict_proba(X_test)[:, 1].reshape(-1, 1)
        probs = self.calibrator.predict_proba(raw_scores)[:, 1]
        prevalence = float(np.mean(y_test))

        precision, recall, _ = precision_recall_curve(y_test, probs)
        pr_auc = float(auc(recall, precision))
        brier = float(brier_score_loss(y_test, probs))

        preds = (probs >= self.threshold).astype(int)
        tp = int(np.sum((preds == 1) & (y_test == 1)))
        fp = int(np.sum((preds == 1) & (y_test == 0)))
        fn = int(np.sum((preds == 0) & (y_test == 1)))
        tn = int(np.sum((preds == 0) & (y_test == 0)))

        prec_at_cap = float(tp / (tp + fp)) if (tp + fp) > 0 else 0.0
        rec_at_cap = float(tp / (tp + fn)) if (tp + fn) > 0 else 0.0
        fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0

        # 100-sample bootstrap CI for PR-AUC
        rng = np.random.RandomState(42)
        boot_aucs = []
        for _ in range(100):
            boot_idx = rng.choice(len(y_test), size=len(y_test), replace=True)
            if len(np.unique(y_test[boot_idx])) > 1:
                bp, br, _ = precision_recall_curve(y_test[boot_idx], probs[boot_idx])
                boot_aucs.append(auc(br, bp))
        ci_lower = float(np.percentile(boot_aucs, 2.5)) if boot_aucs else pr_auc
        ci_upper = float(np.percentile(boot_aucs, 97.5)) if boot_aucs else pr_auc

        return {
            "tenant_id": self.tenant_id,
            "test_samples": len(test_records),
            "prevalence": round(prevalence, 4),
            "pr_auc": round(pr_auc, 4),
            "pr_auc_baseline": round(prevalence, 4),
            "brier_score": round(brier, 4),
            "precision_at_capacity": round(prec_at_cap, 4),
            "recall_at_capacity": round(rec_at_cap, 4),
            "false_positive_rate": round(fpr, 4),
            "pr_auc_95_ci": (round(ci_lower, 4), round(ci_upper, 4)),
            "operating_threshold": round(self.threshold, 4),
        }

    def predict(self, record: Dict[str, Any]) -> Tuple[float, float, str]:
        """Predict tabular fraud risk: returns (raw_score, calibrated_probability, risk_band)."""
        if not self.base_estimator or not self.calibrator:
            return 0.1, 0.05, "low"

        X = FraudFeatureExtractor.extract_features(record).reshape(1, -1)
        raw = float(self.base_estimator.predict_proba(X)[0, 1])
        prob = float(self.calibrator.predict_proba([[raw]])[0, 1])

        if prob >= self.threshold:
            band = "elevated"
        elif prob >= self.threshold * 0.6:
            band = "moderate"
        else:
            band = "low"

        return round(raw, 4), round(prob, 4), band

_carrier_models: Dict[str, TabularFraudModel] = {}

def get_fraud_model(tenant_id: str) -> TabularFraudModel:
    global _carrier_models
    if tenant_id not in _carrier_models:
        model = TabularFraudModel(tenant_id=tenant_id, model_type="gbdt")
        # Load carrier synthetic data if present
        base = Path(__file__).resolve().parents[4] / "fixtures" / "fraud"
        data_file = base / f"{tenant_id}_claims.jsonl"
        if data_file.exists():
            records = [json.loads(line) for line in data_file.read_text(encoding="utf-8").strip().splitlines() if line]
            train, cal, val, test = DatasetSplitter.split_temporal_entity_grouped(records)
            model.train_and_calibrate(train, cal, val)
        _carrier_models[tenant_id] = model
    return _carrier_models[tenant_id]
