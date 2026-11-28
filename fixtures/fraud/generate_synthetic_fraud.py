import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

def generate_carrier_data(tenant_id: str, count: int, seed: int, base_prevalence: float, output_path: str):
    random.seed(seed)
    start_date = datetime(2022, 1, 1, tzinfo=timezone.utc)
    records = []

    # Create 350 distinct entities to demonstrate entity grouping
    entity_ids = [f"ent_{tenant_id}_{i:04d}" for i in range(1, 351)]

    dwelling_limit = 350000.0 if tenant_id == "carrier_a" else 500000.0

    for i in range(count):
        entity_id = random.choice(entity_ids)
        # Random date over 4-year span (2022 to 2026)
        days_offset = random.randint(0, 1460)
        claim_date = start_date + timedelta(days=days_offset)

        days_inception = random.randint(10, 2000)
        prior_claims = random.choices([0, 1, 2, 3], weights=[0.75, 0.18, 0.05, 0.02])[0]
        reporting_delay = random.choices([1, 2, 5, 14, 35], weights=[0.4, 0.3, 0.18, 0.08, 0.04])[0]
        evidence_count = random.randint(1, 6)
        is_emergency = 1 if random.random() < 0.15 else 0
        peril_code = random.randint(0, 4)

        # Baseline amount
        amount_ratio = random.betavariate(1.5, 15) # Skewed towards 0.01 - 0.20
        claimed_amount = round(dwelling_limit * amount_ratio, 2)

        # Determine fraud probability based on risk factors
        risk_score = 0.0
        if days_inception < 45:
            risk_score += 0.25
        if reporting_delay > 25:
            risk_score += 0.20
        if prior_claims >= 2:
            risk_score += 0.30
        if amount_ratio > 0.4:
            risk_score += 0.25
        if evidence_count == 1:
            risk_score += 0.10

        prob = min(0.95, base_prevalence * 0.4 + risk_score * 0.6)
        is_fraud = 1 if random.random() < prob else 0

        record = {
            "claim_id": f"clm_synth_{tenant_id}_{i:05d}",
            "tenant_id": tenant_id,
            "entity_id": entity_id,
            "claim_date": claim_date.isoformat(),
            "days_since_policy_inception": days_inception,
            "claimed_amount": claimed_amount,
            "policy_dwelling_limit": dwelling_limit,
            "claimed_amount_to_dwelling_ratio": round(claimed_amount / dwelling_limit, 4),
            "prior_claim_count_as_of_loss": prior_claims,
            "reporting_delay_days": reporting_delay,
            "evidence_count": evidence_count,
            "is_emergency": is_emergency,
            "peril_code": peril_code,
            "siu_flag_label": is_fraud,
        }
        records.append(record)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(f"Generated {len(records)} records for {tenant_id} -> {output_path}")

if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    generate_carrier_data("carrier_a", 1200, seed=42, base_prevalence=0.08, output_path=str(base / "carrier_a_claims.jsonl"))
    generate_carrier_data("carrier_b", 1000, seed=43, base_prevalence=0.06, output_path=str(base / "carrier_b_claims.jsonl"))
