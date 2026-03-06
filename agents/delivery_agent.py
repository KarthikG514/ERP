"""
Dispatch / Delivery Department Agent
──────────────────────────────────────
Handles the "Dispatch" stage in the order pipeline.

Algorithm:
  1. Receive order when packing completed
  2. Assign shipment
  3. Update dispatch status
  4. Compare actual progress with expected threshold
  5. If below threshold → flag dispatch delay
  6. Mark order as Delivered when 100%
"""

import time
from services.firebase_service import (
    get_orders, get_order, get_department_config,
    update_stage, update_order, save_report,
)
from services.workflow_engine import (
    update_department_progress, detect_delay, calculate_progress_threshold,
)

STAGE = "Dispatch"


def run(order_id: str | None = None):
    """Analyze all/one Dispatch stage orders for progress & delays."""
    orders = get_orders()
    results = []

    for oid, order in orders.items():
        if order_id and oid != order_id:
            continue
        if order.get("status") != STAGE:
            continue

        product  = order.get("product", "Unknown")
        quantity = int(order.get("quantity", 1))
        customer = order.get("customer", "Unknown")

        # Retrieve prediction data
        delivery_ts = order.get("delivery_timestamp", 0)
        total_days  = order.get("predicted_total_days", 7)
        dept_estimates = order.get("department_estimates", {})
        dispatch_days = dept_estimates.get("Dispatch", 1)

        # Dispatch department config
        dept_cfg   = get_department_config("dispatch") or get_department_config("delivery") or {}
        trucks     = int(dept_cfg.get("trucks_available", 5))
        no_truck   = trucks < 1

        # Current completion from department submission
        submitted_data = order.get("progress", {}).get(STAGE, {}).get("data", {})
        completion = submitted_data.get("completion_pct", 0)

        # Get delay reason if submitted
        delay_reason = order.get("delay_reason", "")
        if no_truck and not delay_reason:
            delay_reason = "Logistics delay"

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

        # Additional logistics checks
        if completion >= 100:
            delay = False
        else:
            delay = delay_info["is_delayed"] or no_truck

        # ── Build context ──
        context = (
            f"Product={product}, Qty={quantity}, "
            f"Customer={customer}, "
            f"DispatchDays={dispatch_days}, "
            f"TrucksAvailable={trucks}, "
            f"Completion={completion}%, "
            f"RemainingDays={delay_info['remaining_days']}, "
            f"ExpectedProgress={delay_info['expected_progress']}%, "
            f"Status={progress_result['status']}"
        )

        if delay:
            ai_insight = (
                f"AUTOMATION ALERT: Dispatch delay detected ({context}). "
                f"{delay_info.get('alert_message', '')} "
                f"{'No trucks available! ' if no_truck else ''}"
                f"Reason and image proof required from department."
            )
        else:
            ai_insight = (
                f"AUTOMATION: Dispatch on schedule ({context}). "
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
            "trucks_available": trucks,
            "no_truck": no_truck,
            "status": progress_result["status"],
            "should_advance": progress_result["should_advance"],
            "ai_insight": ai_insight,
            "ts": time.time(),
        }
        save_report("dispatch_agent", report)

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
