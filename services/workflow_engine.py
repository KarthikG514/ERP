"""
Workflow Engine – Core algorithm functions for the ERP Order Automation System.

Provides:
  • predict_delivery_date()      – Calculates per-dept days & total delivery date
  • calculate_progress_threshold() – Returns min required progress based on remaining days
  • detect_delay()                – Compares actual vs expected progress, returns delay info
  • update_department_progress()  – Updates progress, triggers delay detection
"""

import math
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

# ──────────────────────────────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────────────────────────────
PIPELINE_STAGES = [
    "Production Planning",
    "Production",
    "Packing",
    "Dispatch",
]

DELAY_REASONS = [
    "Material shortage",
    "Machine breakdown",
    "Worker shortage",
    "Logistics delay",
]

# Progress threshold rules keyed by (min_remaining_days, max_remaining_days)
# Each tuple: (lower_bound_inclusive, upper_bound_inclusive, min_progress_pct)
PROGRESS_RULES: List[Tuple[int, int, int]] = [
    (7, 10, 50),   # 7-10 days remaining  → at least 50%
    (4, 6,  65),   # 4-6 days remaining   → at least 65%
    (2, 3,  80),   # 2-3 days remaining   → at least 80%
    (0, 1,  90),   # 0-1 day remaining    → at least 90%
]


# ──────────────────────────────────────────────────────────────────────
# 1. Delivery Date Prediction
# ──────────────────────────────────────────────────────────────────────
def predict_delivery_date(
    order_id: str,
    product: str,
    quantity: int,
    company_data: Dict[str, Any],
    order_created_at: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Analyse company operational data and calculate delivery timeline.

    Parameters
    ----------
    order_id      : Unique order identifier
    product       : Product name / SKU
    quantity      : Order quantity (units)
    company_data  : Full company JSON data (dict)
    order_created_at : Unix timestamp when order was created (defaults to now)

    Returns
    -------
    dict with keys:
        production_days, packing_days, dispatch_days,
        total_days, delivery_date (ISO str), delivery_timestamp,
        department_estimates (per-dept breakdown)
    """
    prod_cfg = company_data.get("production", {})
    # Derive rates – fall back to sensible defaults
    production_rate = _resolve_production_rate(prod_cfg, quantity)
    packing_rate    = int(company_data.get("packing", {}).get("rate_per_day",
                         prod_cfg.get("packing_rate_per_day",
                         prod_cfg.get("capacity_per_day", 500))))
    dispatch_rate   = int(company_data.get("dispatch", {}).get("capacity_per_day",
                         company_data.get("delivery", {}).get("dispatch_capacity_per_day",
                         company_data.get("delivery", {}).get("trucks_available", 10) * 200)))

    # ── Step 2-4: Calculate days per department ──
    production_days = math.ceil(quantity / max(production_rate, 1))
    packing_days    = math.ceil(quantity / max(packing_rate, 1))
    dispatch_days   = math.ceil(quantity / max(dispatch_rate, 1))

    # ── Step 5: Total expected completion days ──
    total_days = production_days + packing_days + dispatch_days

    # ── Step 6: Predicted delivery date ──
    created = datetime.fromtimestamp(order_created_at or time.time())
    delivery_dt = created + timedelta(days=total_days)

    return {
        "order_id":        order_id,
        "product":         product,
        "quantity":        quantity,
        "production_days": production_days,
        "packing_days":    packing_days,
        "dispatch_days":   dispatch_days,
        "total_days":      total_days,
        "delivery_date":   delivery_dt.isoformat(),
        "delivery_timestamp": delivery_dt.timestamp(),
        "created_at":      created.isoformat(),
        "department_estimates": {
            "Production Planning": 0,   # planning is instantaneous
            "Production":          production_days,
            "Packing":             packing_days,
            "Dispatch":            dispatch_days,
        },
    }


def _resolve_production_rate(prod_cfg: dict, quantity: int) -> int:
    """Derive effective production rate from company data."""
    # Prefer explicit production_rate_per_day
    if "production_rate_per_day" in prod_cfg:
        return int(prod_cfg["production_rate_per_day"])
    # Fall back to capacity_per_day
    if "capacity_per_day" in prod_cfg:
        return int(prod_cfg["capacity_per_day"])
    # Fall back to summing production line output
    lines = prod_cfg.get("production_lines",
             prod_cfg.get("machines", []))
    if lines:
        total = sum(int(l.get("output_per_hour", l.get("efficiency", 50))) * 8
                    for l in lines if l.get("status", "").lower() in ("active", "running"))
        return max(total, 1)
    return 500  # safe default


# ──────────────────────────────────────────────────────────────────────
# 2. Progress Threshold Calculation
# ──────────────────────────────────────────────────────────────────────
def calculate_progress_threshold(remaining_days: int) -> int:
    """
    Return the minimum required progress percentage based on remaining days.

    Rules (from spec):
        7-10 days → 50%
        4-6  days → 65%
        2-3  days → 80%
        ≤ 1  day  → 90%
        > 10 days → 0% (no minimum yet)
    """
    for lower, upper, threshold in PROGRESS_RULES:
        if lower <= remaining_days <= upper:
            return threshold
    # If more than 10 days remain, no minimum threshold enforced
    if remaining_days > 10:
        return 0
    # Negative remaining days (overdue) → 100%
    return 100


# ──────────────────────────────────────────────────────────────────────
# 3. Delay Detection
# ──────────────────────────────────────────────────────────────────────
def detect_delay(
    order_id: str,
    department: str,
    actual_progress: int,
    delivery_timestamp: float,
    total_days: int,
    delay_reason: str = "",
) -> Dict[str, Any]:
    """
    Compare actual progress against the expected threshold.

    Returns
    -------
    dict with keys:
        is_delayed (bool), remaining_days, expected_progress,
        actual_progress, gap, delay_reason, alert_message
    """
    now = datetime.now()
    delivery_dt = datetime.fromtimestamp(delivery_timestamp)
    remaining_days = max((delivery_dt - now).days, 0)

    expected_progress = calculate_progress_threshold(remaining_days)
    is_delayed = actual_progress < expected_progress

    gap = expected_progress - actual_progress if is_delayed else 0

    alert_message = ""
    if is_delayed:
        alert_message = (
            f"DELAY ALERT: Order {order_id} in {department} — "
            f"Progress {actual_progress}% is below required {expected_progress}% "
            f"({remaining_days} days remaining). "
            f"Gap: {gap}pp."
        )
        if delay_reason:
            alert_message += f" Reason: {delay_reason}."

    return {
        "order_id":          order_id,
        "department":        department,
        "is_delayed":        is_delayed,
        "remaining_days":    remaining_days,
        "total_days":        total_days,
        "expected_progress": expected_progress,
        "actual_progress":   actual_progress,
        "gap":               gap,
        "delay_reason":      delay_reason or ("Below threshold" if is_delayed else ""),
        "alert_message":     alert_message,
        "checked_at":        now.isoformat(),
    }


# ──────────────────────────────────────────────────────────────────────
# 4. Department Progress Update
# ──────────────────────────────────────────────────────────────────────
def update_department_progress(
    order_id: str,
    department: str,
    completion_pct: int,
    delivery_timestamp: float,
    total_days: int,
    delay_reason: str = "",
) -> Dict[str, Any]:
    """
    Update a department's progress for an order and run delay detection.

    This is the main entry point called by each department agent.

    Returns
    -------
    dict with keys:
        order_id, department, completion_pct, status,
        delay_info (from detect_delay), should_advance (bool)
    """
    # Determine status
    if completion_pct >= 100:
        status = "Completed"
    elif completion_pct > 0:
        status = "In Progress"
    else:
        status = "Pending"

    # Run delay check
    delay_info = detect_delay(
        order_id=order_id,
        department=department,
        actual_progress=completion_pct,
        delivery_timestamp=delivery_timestamp,
        total_days=total_days,
        delay_reason=delay_reason,
    )

    # Should advance to next stage?
    should_advance = completion_pct >= 100 and not delay_info["is_delayed"]

    return {
        "order_id":       order_id,
        "department":     department,
        "completion_pct": completion_pct,
        "status":         status,
        "delay_info":     delay_info,
        "should_advance": should_advance,
    }


# ──────────────────────────────────────────────────────────────────────
# 5. Helpers
# ──────────────────────────────────────────────────────────────────────
def get_next_stage(current_stage: str) -> str:
    """Return the next stage in the pipeline, or 'Completed'."""
    try:
        idx = PIPELINE_STAGES.index(current_stage)
        if idx + 1 < len(PIPELINE_STAGES):
            return PIPELINE_STAGES[idx + 1]
    except ValueError:
        pass
    return "Completed"


def build_order_schedule(prediction: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Build a human-readable schedule from the prediction output.

    Returns a list of dicts: [{stage, start_date, end_date, days}, ...]
    """
    created = datetime.fromisoformat(prediction["created_at"])
    schedule = []
    cursor = created

    dept_est = prediction["department_estimates"]
    for stage in PIPELINE_STAGES:
        days = dept_est.get(stage, 0)
        start = cursor
        end = cursor + timedelta(days=days)
        schedule.append({
            "stage":      stage,
            "start_date": start.isoformat(),
            "end_date":   end.isoformat(),
            "days":       days,
        })
        cursor = end

    return schedule
