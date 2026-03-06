"""
Packing Department Agent
─────────────────────────
Handles the "Packing" stage in the order pipeline.

Algorithm:
  1. Receive order when production reaches 100%
  2. Start packing process
  3. Update packing status: Pending → In Progress → Completed
  4. Compare actual progress with expected threshold
  5. If below threshold → flag packing delay
"""

import time
from services.firebase_service import (
    get_orders, get_order, update_stage, update_order, save_report,
)
from services.workflow_engine import (
    update_department_progress, detect_delay, calculate_progress_threshold,
)

STAGE = "Packing"


def run(order_id: str | None = None):
    """Analyze all/one Packing stage orders for progress & delays."""
    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        product  = order.get("product", "Unknown")
        quantity = int(order.get("quantity", 1))

        # Retrieve prediction data
        delivery_ts = order.get("delivery_timestamp", 0)
        total_days  = order.get("predicted_total_days", 7)
        dept_estimates = order.get("department_estimates", {})
        packing_days = dept_estimates.get("Packing", 1)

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
            f"PackingDays={packing_days}, "
            f"Completion={completion}%, "
            f"RemainingDays={delay_info['remaining_days']}, "
            f"ExpectedProgress={delay_info['expected_progress']}%, "
            f"Status={progress_result['status']}"
        )

        if delay:
            ai_insight = (
                f"AUTOMATION ALERT: Packing delay detected ({context}). "
                f"{delay_info['alert_message']} "
                f"Reason and image proof required from department."
            )
        else:
            ai_insight = (
                f"AUTOMATION: Packing on schedule ({context}). "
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
        save_report("packing_agent", report)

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
