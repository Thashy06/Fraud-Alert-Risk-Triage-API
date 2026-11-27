# Fraud Alert & Transaction Risk Triage API

Flask and SQLite service that scores incoming transaction events, creates alerts for REVIEW and BLOCK decisions, tracks analyst dispositions, and exposes triage metrics.

## Endpoints
- GET /health - Health check
- POST /customers - Create or update a customer risk profile
- POST /events/score - Score an event and create a fraud alert when needed
- GET /alerts - List alerts (?status=OPEN&severity=HIGH)
- PATCH /alerts/<alert_id>/triage - Update alert disposition (CONFIRMED_FRAUD, FALSE_POSITIVE, ESCALATED)
- GET /metrics/triage - Summary counts by decision, status, and disposition

## Run Tests
python3 -m pytest -v

## Run Server
python3 -m app.routes
