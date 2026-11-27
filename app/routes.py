import json
import sqlite3
from flask import Flask, jsonify, request

from app.db import get_connection, init_db
from app.risk_engine import score_event

VALID_DISPOSITIONS = {"CONFIRMED_FRAUD", "FALSE_POSITIVE", "ESCALATED"}


def create_app(db_path=None):
    app = Flask(__name__)
    init_db(db_path)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.post("/customers")
    def upsert_customer():
        data = request.get_json(silent=True) or {}
        account_number = (data.get("account_number") or "").strip()
        if not account_number:
            return jsonify({"error": "account_number is required"}), 400

        home_country = (data.get("home_country") or "CA").strip().upper()
        usual_channel = (data.get("usual_channel") or "online").strip().lower()
        segment = (data.get("segment") or "standard").strip().lower()

        try:
            account_age_days = int(data.get("account_age_days", 365))
            if account_age_days < 0:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify({"error": "account_age_days must be a non-negative integer"}), 400

        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO customer_profiles (
                    account_number, home_country, usual_channel, account_age_days, segment
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(account_number) DO UPDATE SET
                    home_country = excluded.home_country,
                    usual_channel = excluded.usual_channel,
                    account_age_days = excluded.account_age_days,
                    segment = excluded.segment
                """,
                (account_number, home_country, usual_channel, account_age_days, segment),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM customer_profiles WHERE account_number = ?",
                (account_number,),
            ).fetchone()
            return jsonify(dict(row)), 201
        finally:
            conn.close()

    @app.post("/events/score")
    def handle_score_event():
        data = request.get_json(silent=True) or {}
        event_id = (data.get("event_id") or "").strip()
        account_number = (data.get("account_number") or "").strip()

        if not event_id or not account_number:
            return jsonify({"error": "event_id and account_number are required"}), 400

        try:
            amount = float(data.get("amount"))
            if amount <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify({"error": "amount must be a positive number"}), 400

        currency = (data.get("currency") or "CAD").strip().upper()
        country = (data.get("country") or "CA").strip().upper()
        channel = (data.get("channel") or "online").strip().lower()

        conn = get_connection(db_path)
        try:
            existing = conn.execute(
                "SELECT event_id, risk_score, decision, reasons FROM risk_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if existing:
                return jsonify(
                    {
                        "event_id": existing["event_id"],
                        "risk_score": existing["risk_score"],
                        "decision": existing["decision"],
                        "reasons": json.loads(existing["reasons"]),
                        "duplicate": True,
                    }
                ), 200

            profile = conn.execute(
                "SELECT * FROM customer_profiles WHERE account_number = ?",
                (account_number,),
            ).fetchone()

            if not profile:
                conn.execute(
                    "INSERT INTO customer_profiles (account_number) VALUES (?)",
                    (account_number,),
                )
                profile = conn.execute(
                    "SELECT * FROM customer_profiles WHERE account_number = ?",
                    (account_number,),
                ).fetchone()

            recent_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM risk_events
                WHERE account_number = ?
                  AND datetime(created_at) >= datetime('now', '-10 minutes')
                """,
                (account_number,),
            ).fetchone()
            recent_tx_count = recent_row["cnt"] if recent_row else 0

            result = score_event(
                {
                    "amount": amount,
                    "country": country,
                    "channel": channel,
                },
                profile,
                recent_tx_count,
            )

            reasons_json = json.dumps(result["reasons"])

            conn.execute(
                """
                INSERT INTO risk_events (
                    event_id, account_number, amount, currency, country, channel,
                    risk_score, decision, reasons
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    account_number,
                    amount,
                    currency,
                    country,
                    channel,
                    result["risk_score"],
                    result["decision"],
                    reasons_json,
                ),
            )

            alert_id = None
            if result["decision"] in {"REVIEW", "BLOCK"}:
                cur = conn.execute(
                    """
                    INSERT INTO fraud_alerts (
                        event_id, account_number, risk_score, severity, status, reasons
                    )
                    VALUES (?, ?, ?, ?, 'OPEN', ?)
                    """,
                    (
                        event_id,
                        account_number,
                        result["risk_score"],
                        result["severity"],
                        reasons_json,
                    ),
                )
                alert_id = cur.lastrowid

            conn.commit()
            return jsonify(
                {
                    "event_id": event_id,
                    "account_number": account_number,
                    "risk_score": result["risk_score"],
                    "decision": result["decision"],
                    "reasons": result["reasons"],
                    "alert_created": alert_id is not None,
                    "alert_id": alert_id,
                    "duplicate": False,
                }
            ), 201
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            return jsonify({"error": str(exc)}), 400
        finally:
            conn.close()

    @app.get("/alerts")
    def list_alerts():
        status = request.args.get("status")
        severity = request.args.get("severity")

        query = "SELECT * FROM fraud_alerts WHERE 1=1"
        params = []

        if status:
            query += " AND status = ?"
            params.append(status.upper())
        if severity:
            query += " AND severity = ?"
            params.append(severity.upper())

        query += " ORDER BY id DESC"

        conn = get_connection(db_path)
        try:
            rows = conn.execute(query, params).fetchall()
            alerts = []
            for r in rows:
                item = dict(r)
                item["reasons"] = json.loads(item["reasons"])
                alerts.append(item)
            return jsonify({"alerts": alerts, "count": len(alerts)}), 200
        finally:
            conn.close()

    @app.patch("/alerts/<int:alert_id>/triage")
    def triage_alert(alert_id):
        data = request.get_json(silent=True) or {}
        disposition = (data.get("disposition") or "").strip().upper()
        analyst_note = (data.get("analyst_note") or "").strip()

        if disposition not in VALID_DISPOSITIONS:
            return jsonify(
                {
                    "error": f"disposition must be one of {sorted(VALID_DISPOSITIONS)}"
                }
            ), 400

        conn = get_connection(db_path)
        try:
            alert = conn.execute(
                "SELECT * FROM fraud_alerts WHERE id = ?",
                (alert_id,),
            ).fetchone()
            if not alert:
                return jsonify({"error": "alert not found"}), 404

            next_status = "ESCALATED" if disposition == "ESCALATED" else "RESOLVED"
            conn.execute(
                """
                UPDATE fraud_alerts
                SET status = ?,
                    disposition = ?,
                    analyst_note = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (next_status, disposition, analyst_note or None, alert_id),
            )
            conn.commit()

            updated = conn.execute(
                "SELECT * FROM fraud_alerts WHERE id = ?",
                (alert_id,),
            ).fetchone()
            item = dict(updated)
            item["reasons"] = json.loads(item["reasons"])
            return jsonify(item), 200
        finally:
            conn.close()

    @app.get("/metrics/triage")
    def triage_metrics():
        conn = get_connection(db_path)
        try:
            by_decision = [
                dict(r)
                for r in conn.execute(
                    "SELECT decision, COUNT(*) AS count FROM risk_events GROUP BY decision"
                ).fetchall()
            ]
            by_status = [
                dict(r)
                for r in conn.execute(
                    "SELECT status, COUNT(*) AS count FROM fraud_alerts GROUP BY status"
                ).fetchall()
            ]
            by_disposition = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT disposition, COUNT(*) AS count
                    FROM fraud_alerts
                    WHERE disposition IS NOT NULL
                    GROUP BY disposition
                    """
                ).fetchall()
            ]
            return jsonify(
                {
                    "events_by_decision": by_decision,
                    "alerts_by_status": by_status,
                    "alerts_by_disposition": by_disposition,
                }
            ), 200
        finally:
            conn.close()

    return app


if __name__ == "__main__":
    flask_app = create_app()
    flask_app.run(host="127.0.0.1", port=5001, debug=True)