"""
Root Agent – Monitors all orders and departments.

Responsibilities:
  • Aggregate department progress across all orders
  • Detect bottlenecks per stage
  • Display analytics data for dashboards
  • Show delay alerts with reason breakdowns
  • Generate executive summary via LLM
"""

import time
from services.firebase_service import get_orders, get_all_reports
from services.llm_service import root_agent_summary
from services.workflow_engine import (
    PIPELINE_STAGES, calculate_progress_threshold, DELAY_REASONS,
)
from datetime import datetime


def run():
    orders  = get_orders()
    reports = get_all_reports()

    total     = len(orders)
    completed = sum(1 for o in orders.values() if o.get("status") == "Completed")
    delayed   = sum(1 for o in orders.values() if o.get("predicted_delay"))

    # ── Per-stage delay counts ──
    stage_delays = {s: 0 for s in PIPELINE_STAGES}
    for o in orders.values():
        prog = o.get("progress", {})
        for stage in PIPELINE_STAGES:
            if prog.get(stage, {}).get("predicted_delay"):
                stage_delays[stage] += 1

    # ── Delay reasons frequency ──
    reasons = {}
    for o in orders.values():
        r = o.get("delay_reason", "")
        if r:
            reasons[r] = reasons.get(r, 0) + 1

    # ── Bottleneck detection ──
    bottlenecks = []
    for stage in PIPELINE_STAGES:
        count = stage_delays[stage]
        if count > 0:
            bottlenecks.append({
                "stage": stage,
                "delayed_orders": count,
                "severity": "critical" if count >= 3 else "warning" if count >= 1 else "ok",
            })

    # ── Progress threshold violations ──
    threshold_violations = []
    for oid, order in orders.items():
        delivery_ts = order.get("delivery_timestamp", 0)
        if not delivery_ts:
            continue
        now = datetime.now()
        delivery_dt = datetime.fromtimestamp(delivery_ts)
        remaining = max((delivery_dt - now).days, 0)
        threshold = calculate_progress_threshold(remaining)

        current_stage = order.get("status", "")
        if current_stage in PIPELINE_STAGES:
            prog = order.get("progress", {}).get(current_stage, {})
            completion = int(prog.get("completion", prog.get("completion_pct", 0)))
            if threshold > 0 and completion < threshold:
                threshold_violations.append({
                    "order_id": oid,
                    "stage": current_stage,
                    "completion": completion,
                    "required": threshold,
                    "remaining_days": remaining,
                    "gap": threshold - completion,
                })

    # ── Collect text snippets for LLM ──
    snippets = []
    for agent, reps in reports.items():
        if isinstance(reps, dict):
            for rid, rep in list(reps.items())[-3:]:
                snippets.append(
                    f"[{agent}] order={rep.get('order_id')} "
                    f"delay={rep.get('delay')} "
                    f"insight={rep.get('ai_insight', '')[:80]}"
                )

    exec_summary = root_agent_summary(snippets)

    # ── Per-order pipeline progress ──
    order_pipeline = []
    for oid, order in orders.items():
        prog = order.get("progress", {})
        stages_info = []
        for stage in PIPELINE_STAGES:
            s = prog.get(stage, {})
            stages_info.append({
                "stage": stage,
                "status": s.get("status", "pending"),
                "completion": int(s.get("completion", s.get("completion_pct", 0))),
                "predicted_delay": s.get("predicted_delay", False),
                "delay_reason": order.get("delay_reason", ""),
                "ai_insight": s.get("ai_insight", ""),
                "remaining_days": s.get("remaining_days", None),
                "expected_progress": s.get("expected_progress", None),
            })

        order_pipeline.append({
            "order_id": oid,
            "product": order.get("product"),
            "quantity": order.get("quantity"),
            "customer": order.get("customer"),
            "current_status": order.get("status"),
            "predicted_delay": order.get("predicted_delay", False),
            "delay_reason": order.get("delay_reason", ""),
            "delivery_date": order.get("delivery_date", ""),
            "predicted_total_days": order.get("predicted_total_days", 0),
            "stages": stages_info,
        })

    # ── Weekly order volume (simple bucketing) ──
    now_ts = time.time()
    week_buckets = {f"week_{i}": 0 for i in range(1, 5)}
    for o in orders.values():
        created = o.get("created_at", 0)
        age_days = (now_ts - created) / 86400
        if age_days <= 7:
            week_buckets["week_1"] += 1
        elif age_days <= 14:
            week_buckets["week_2"] += 1
        elif age_days <= 21:
            week_buckets["week_3"] += 1
        elif age_days <= 28:
            week_buckets["week_4"] += 1

    return {
        "total_orders":          total,
        "completed_orders":      completed,
        "delayed_orders":        delayed,
        "active_orders":         total - completed,
        "stage_delays":          stage_delays,
        "delay_reasons":         reasons,
        "bottlenecks":           bottlenecks,
        "threshold_violations":  threshold_violations,
        "weekly_volume":         week_buckets,
        "executive_summary":     exec_summary,
        "order_pipeline":        order_pipeline,
        "agent_reports":         reports,
        "generated_at":          time.time(),
    }
