"""
Production Department Agent
────────────────────────────
Handles the "Production" stage in the order pipeline.

Algorithm:
  1. Receive order from Production Planning
  2. Track production completion percentage
  3. Compare actual progress with expected progress threshold
  4. If below expected threshold → flag production delay
"""

import time
from services.firebase_service import (
    get_orders, get_order, update_stage, update_order, save_report,
)
from services.workflow_engine import (
    update_department_progress, detect_delay, calculate_progress_threshold,
)

STAGE = "Production"


def run(order_id: str | None = None):
    """Analyze all/one Production stage orders for progress & delays."""
    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        product  = order.get("product", "Unknown")
        quantity = int(order.get("quantity", 1))

        # Retrieve prediction data saved by Production Planning
        delivery_ts = order.get("delivery_timestamp", 0)
        total_days  = order.get("predicted_total_days", 7)
        dept_estimates = order.get("department_estimates", {})
        production_days = dept_estimates.get("Production", 1)

        # Current completion from department submission
        submitted_data = order.get("progress", {}).get(STAGE, {}).get("data", {})
        completion = submitted_data.get("completion_pct", 0)

        # Get delay reason if submitted
        delay_reason = order.get("delay_reason", "")

        # ── Run progress update + delay detection ──
        progress_result = update_department_progress(
            order_id=oid,
            department=STAGE,
            completion_pct=completion,
            delivery_timestamp=delivery_ts,
            total_days=total_days,
            delay_reason=delay_reason,
        )

        delay_info = progress_result["delay_info"]
        delay = delay_info["is_delayed"]

        # ── Build context ──
        context = (
            f"Product={product}, Qty={quantity}, "
            f"ProductionDays={production_days}, "
            f"Completion={completion}%, "
            f"RemainingDays={delay_info['remaining_days']}, "
            f"ExpectedProgress={delay_info['expected_progress']}%, "
            f"Status={progress_result['status']}"
        )

        if delay:
            ai_insight = (
                f"AUTOMATION ALERT: Production delay detected ({context}). "
                f"{delay_info['alert_message']} "
                f"Reason and image proof required from department."
            )
        else:
            ai_insight = (
                f"AUTOMATION: Production on schedule ({context}). "
                f"No delays detected."
            )

        # ── Save report ──
        report = {
            "order_id": oid,
            "stage": STAGE,
            "delay": delay,
            "completion_pct": completion,
            "remaining_days": delay_info["remaining_days"],
            "expected_progress": delay_info["expected_progress"],
            "actual_progress": completion,
            "progress_gap": delay_info["gap"],
            "status": progress_result["status"],
            "should_advance": progress_result["should_advance"],
            "ai_insight": ai_insight,
            "ts": time.time(),
        }
        save_report("production_agent", report)

        # Update stage
        stage_update = {
            "ai_insight": ai_insight,
            "predicted_delay": delay,
            "remaining_days": delay_info["remaining_days"],
            "expected_progress": delay_info["expected_progress"],
        }
        update_stage(oid, STAGE, stage_update)

        if not delay:
            update_order(oid, {"ai_reports": {STAGE: report}})

        results.append(report)

    return results
