def score_event(payload, profile, recent_tx_count):
    score = 0
    reasons = []

    amount = float(payload["amount"])
    country = (payload.get("country") or "CA").upper()
    channel = (payload.get("channel") or "online").lower()

    if amount >= 10000:
        score += 40
        reasons.append("High transaction amount (>= 10000)")
    elif amount >= 5000:
        score += 25
        reasons.append("Elevated transaction amount (>= 5000)")

    if recent_tx_count >= 3:
        score += 25
        reasons.append("High transaction velocity in last 10 minutes")
    elif recent_tx_count == 2:
        score += 10
        reasons.append("Moderate transaction velocity in last 10 minutes")

    home_country = (profile["home_country"] if profile else "CA").upper()
    usual_channel = (profile["usual_channel"] if profile else "online").lower()
    account_age_days = int(profile["account_age_days"]) if profile else 365
    segment = (profile["segment"] if profile else "standard").lower()

    if country != home_country:
        score += 20
        reasons.append(f"Country mismatch ({country} vs home {home_country})")

    if channel != usual_channel:
        score += 15
        reasons.append(f"Channel mismatch ({channel} vs usual {usual_channel})")

    if account_age_days < 30:
        score += 15
        reasons.append("New account (< 30 days)")

    if segment == "high_risk":
        score += 15
        reasons.append("High-risk customer segment")

    if score >= 70:
        decision = "BLOCK"
        severity = "HIGH"
    elif score >= 40:
        decision = "REVIEW"
        severity = "MEDIUM"
    else:
        decision = "ALLOW"
        severity = None

    return {
        "risk_score": score,
        "decision": decision,
        "severity": severity,
        "reasons": reasons,
    }