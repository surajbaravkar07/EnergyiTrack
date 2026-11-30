from datetime import datetime, timedelta
import io
import os
import pandas as pd
from flask import Flask, Response, jsonify, render_template, request
from db import (
    CSV_COLUMNS,
    delete_record_in_store,
    get_storage_status,
    insert_record,
    load_records_df,
    reset_records_in_store,
    update_record_in_store,
)

app = Flask(__name__)

# Path to the CSV fallback file storing manufacturing and maintenance records
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_FILE = os.path.join(BASE_DIR, "manufacturing.csv")

ALLOWED_MACHINES = ["M1", "M2", "M3", "M4"]
ALLOWED_PRODUCTS = ["Product A", "Product B"]
ALLOWED_SHIFTS = ["Morning", "Evening"]
ALLOWED_MAINTENANCE = ["Normal", "Recently Serviced", "Maintenance Required"]

DATETIME_FORMAT = "%Y-%m-%d %H:%M"


def get_shift_bounds(date_str, shift):
    """Return expected (start_dt, end_dt) for Morning (08:00-16:00) or Evening (16:00-next day 00:00)."""
    base_date = datetime.strptime(date_str, "%Y-%m-%d")
    if shift == "Morning":
        start_dt = base_date.replace(hour=8, minute=0)
        end_dt = base_date.replace(hour=16, minute=0)
    elif shift == "Evening":
        start_dt = base_date.replace(hour=16, minute=0)
        # Evening shift ends at midnight (00:00 of the next calendar day)
        end_dt = (base_date + timedelta(days=1)).replace(hour=0, minute=0)
    else:
        return None, None
    return start_dt, end_dt


def parse_timestamp(value):
    """Parse a timestamp string in YYYY-MM-DD HH:MM or YYYY-MM-DDTHH:MM format."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_optional_number(value):
    """Return (status, parsed_float) where status is 'missing', 'invalid', or 'ok'."""
    if value is None or pd.isna(value):
        return "missing", None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return "missing", None
    try:
        num = float(text)
    except ValueError:
        return "invalid", None
    if num < 0:
        return "invalid", None
    return "ok", num


def clean_text(value):
    """Convert CSV or JSON values cleanly to string without 'nan'."""
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def format_number(value):
    """Format whole numbers without trailing .0, and decimals to 2 places."""
    if value is None:
        return None
    rounded = round(float(value), 2)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def build_synthetic_dataset():
    """Create 90 rich synthetic records across 15 days, 4 machines (M1-M4), 2 products, and 2 shifts."""
    raw_specs = [
        # Day 1: 2026-11-11
        ("2026-11-11", "M1", "Product A", "Morning", 96, 24, "Normal", "", "", None),
        ("2026-11-11", "M2", "Product B", "Morning", 162, 28, "Normal", "", "", None),
        ("2026-11-11", "M3", "Product A", "Morning", 118, 26, "Normal", "", "", None),
        ("2026-11-11", "M4", "Product B", "Morning", 158, 30, "Normal", "", "", None),
        ("2026-11-11", "M1", "Product B", "Evening", 210, 32, "Normal", "", "", None),
        ("2026-11-11", "M4", "Product A", "Evening", 122, 28, "Normal", "", "", None),
        # Day 2: 2026-11-12
        ("2026-11-12", "M1", "Product A", "Morning", 132, 32, "Normal", "", "", None),
        ("2026-11-12", "M2", "Product B", "Morning", 198, 34, "Normal", "", "", None),
        ("2026-11-12", "M3", "Product B", "Evening", 246, 34, "Maintenance Required", "2026-11-12", "Drive belt tensioning", None),
        ("2026-11-12", "M4", "Product A", "Morning", 130, 36, "Normal", "", "", None),
        ("2026-11-12", "M1", "Product B", "Evening", 190, 28, "Recently Serviced", "2026-11-12", "Bearing lubrication", None),
        ("2026-11-12", "M2", "Product A", "Evening", 152, 31, "Normal", "", "", None),
        # Day 3: 2026-11-13
        ("2026-11-13", "M1", "Product A", "Morning", 156, 40, "Recently Serviced", "2026-11-13", "Calibrated flow meter", None),
        ("2026-11-13", "M2", "Product B", "Morning", 134, 22, "Normal", "", "", None),
        ("2026-11-13", "M3", "Product A", "Evening", 172, 32, "Normal", "", "", None),
        ("2026-11-13", "M4", "Product B", "Evening", 214, 36, "Normal", "", "", None),
        ("2026-11-13", "M1", "Product B", "Evening", 248, 36, "Normal", "", "", None),
        ("2026-11-13", "M2", "Product A", "Evening", 178, 36, "Normal", "", "", None),
        # Day 4: 2026-11-14
        ("2026-11-14", "M1", "Product A", "Morning", 118, 28, "Normal", "", "", None),
        # Intentional Test Case: Missing energy reading
        ("2026-11-14", "M2", "Product A", "Morning", "", 28, "Normal", "", "", None),
        ("2026-11-14", "M3", "Product B", "Morning", 204, 32, "Normal", "", "", None),
        ("2026-11-14", "M4", "Product A", "Evening", 148, 34, "Recently Serviced", "2026-11-14", "Eco inverter tune", None),
        ("2026-11-14", "M1", "Product B", "Evening", 276, 40, "Normal", "", "", None),
        ("2026-11-14", "M2", "Product B", "Evening", 212, 32, "Normal", "", "", None),
        # Day 5: 2026-11-15
        ("2026-11-15", "M1", "Product A", "Morning", 184, 44, "Normal", "", "", None),
        ("2026-11-15", "M2", "Product B", "Morning", 188, 30, "Maintenance Required", "2026-11-15", "Heater coil check", None),
        ("2026-11-15", "M3", "Product A", "Morning", 142, 30, "Normal", "", "", None),
        ("2026-11-15", "M4", "Product B", "Morning", 218, 42, "Normal", "", "", None),
        ("2026-11-15", "M1", "Product B", "Evening", 166, 24, "Normal", "", "", None),
        ("2026-11-15", "M2", "Product A", "Evening", 206, 42, "Normal", "", "", None),
        # Day 6: 2026-11-16
        ("2026-11-16", "M1", "Product A", "Morning", 146, 36, "Normal", "", "", None),
        # Intentional Test Case: Mismatched time interval
        ("2026-11-16", "M2", "Product B", "Morning", 152, 26, "Normal", "", "", ("2026-11-16 08:00", "2026-11-16 15:00")),
        ("2026-11-16", "M3", "Product B", "Evening", 292, 40, "Normal", "", "", None),
        ("2026-11-16", "M4", "Product A", "Morning", 162, 44, "Normal", "", "", None),
        ("2026-11-16", "M1", "Product B", "Evening", 298, 44, "Recently Serviced", "2026-11-16", "Valve seal replacement", None),
        ("2026-11-16", "M2", "Product A", "Evening", 142, 30, "Normal", "", "", None),
        # Day 7: 2026-11-17
        ("2026-11-17", "M2", "Product A", "Morning", 198, 48, "Normal", "", "", None),
        ("2026-11-17", "M1", "Product B", "Morning", 214, 38, "Normal", "", "", None),
        ("2026-11-17", "M3", "Product A", "Evening", 192, 36, "Normal", "", "", None),
        ("2026-11-17", "M4", "Product B", "Evening", 268, 44, "Normal", "", "", None),
        ("2026-11-17", "M2", "Product B", "Evening", 315, 46, "Normal", "", "", None),
        # Intentional Test Case: Missing production count
        ("2026-11-17", "M1", "Product A", "Evening", 132, "", "Normal", "", "", None),
        # Day 8: 2026-11-18
        ("2026-11-18", "M1", "Product A", "Morning", 76, 18, "Normal", "", "", None),
        ("2026-11-18", "M2", "Product B", "Morning", 256, 45, "Normal", "", "", None),
        ("2026-11-18", "M3", "Product B", "Morning", 224, 35, "Normal", "", "", None),
        ("2026-11-18", "M4", "Product A", "Evening", 174, 40, "Normal", "", "", None),
        # Intentional Test Case: Unusually high energy intensity (304 / 32 = 9.5 kWh/unit)
        ("2026-11-18", "M2", "Product B", "Evening", 304, 32, "Maintenance Required", "2026-11-18", "Compressor overload", None),
        ("2026-11-18", "M1", "Product A", "Evening", 168, 34, "Normal", "", "", None),
        # Day 9: 2026-11-19
        ("2026-11-19", "M2", "Product A", "Morning", 140, 34, "Recently Serviced", "2026-11-19", "Compressor overhaul", None),
        ("2026-11-19", "M1", "Product B", "Morning", 174, 30, "Normal", "", "", None),
        ("2026-11-19", "M3", "Product A", "Morning", 158, 34, "Normal", "", "", None),
        ("2026-11-19", "M4", "Product B", "Morning", 196, 38, "Recently Serviced", "2026-11-19", "Thermal pad swap", None),
        ("2026-11-19", "M2", "Product B", "Evening", 264, 38, "Normal", "", "", None),
        # Intentional Test Case: Zero production
        ("2026-11-19", "M1", "Product A", "Evening", 42, 0, "Maintenance Required", "2026-11-19", "Feeder motor stall", None),
        # Day 10: 2026-11-20
        ("2026-11-20", "M1", "Product A", "Morning", 100, 25, "Normal", "", "", None),
        # Intentional Test Case: Unusually low energy intensity (84 / 35 = 2.4 kWh/unit)
        ("2026-11-20", "M2", "Product A", "Morning", 84, 35, "Recently Serviced", "2026-11-20", "Sensor recalibration", None),
        # Intentional Test Case: Mismatched time interval on M3
        ("2026-11-20", "M3", "Product B", "Morning", 180, 28, "Normal", "", "", ("2026-11-20 08:00", "2026-11-20 14:30")),
        ("2026-11-20", "M4", "Product B", "Evening", 232, 38, "Normal", "", "", None),
        ("2026-11-20", "M1", "Product B", "Evening", 162, 24, "Normal", "", "", None),
        ("2026-11-20", "M2", "Product A", "Evening", 114, 24, "Normal", "", "", None),
        # Day 11: 2026-11-21
        ("2026-11-21", "M1", "Product A", "Morning", 148, 38, "Recently Serviced", "2026-11-20", "Lubrication", None),
        ("2026-11-21", "M2", "Product B", "Morning", 142, 24, "Normal", "", "", None),
        # Intentional Test Case: Unusually high energy intensity on M3 (288 / 30 = 9.6 kWh/unit)
        ("2026-11-21", "M3", "Product B", "Evening", 288, 30, "Maintenance Required", "2026-11-21", "Cooling fan fault", None),
        ("2026-11-21", "M4", "Product A", "Morning", 146, 40, "Normal", "", "", None),
        ("2026-11-21", "M1", "Product B", "Evening", 232, 34, "Normal", "", "", None),
        ("2026-11-21", "M2", "Product A", "Evening", 164, 34, "Normal", "", "", None),
        # Day 12: 2026-11-22
        ("2026-11-22", "M1", "Product A", "Morning", 92, 22, "Normal", "", "", None),
        # Intentional Test Case: Mismatched time interval
        ("2026-11-22", "M2", "Product B", "Morning", 120, 20, "Normal", "", "", ("2026-11-22 08:00", "2026-11-22 15:00")),
        ("2026-11-22", "M3", "Product A", "Evening", 148, 28, "Recently Serviced", "2026-11-22", "Fan replacement", None),
        ("2026-11-22", "M4", "Product B", "Morning", 238, 46, "Normal", "", "", None),
        ("2026-11-22", "M1", "Product B", "Evening", 204, 30, "Recently Serviced", "2026-11-21", "Lubrication", None),
        ("2026-11-22", "M2", "Product A", "Evening", 184, 38, "Recently Serviced", "2026-11-22", "Belt alignment", None),
        # Day 13: 2026-11-23
        # Intentional Test Case: Missing energy reading
        ("2026-11-23", "M2", "Product A", "Morning", "", 25, "Normal", "", "", None),
        ("2026-11-23", "M1", "Product B", "Morning", 208, 36, "Normal", "", "", None),
        ("2026-11-23", "M3", "Product B", "Morning", 190, 30, "Normal", "", "", None),
        ("2026-11-23", "M4", "Product A", "Evening", 156, 36, "Normal", "", "", None),
        ("2026-11-23", "M2", "Product B", "Evening", 152, 22, "Normal", "", "", None),
        # Intentional Test Case: Missing production count
        ("2026-11-23", "M1", "Product A", "Evening", 120, "", "Normal", "", "", None),
        # Day 14: 2026-11-24
        # Intentional Test Case: Unusually high energy intensity (176 / 22 = 8.0 kWh/unit vs baseline ~4.1)
        ("2026-11-24", "M2", "Product A", "Morning", 176, 22, "Maintenance Required", "2026-11-24", "Motor inspection", None),
        # Intentional Test Case: Unusually low energy intensity (66 / 22 = 3.0 kWh/unit vs baseline ~5.8)
        ("2026-11-24", "M1", "Product B", "Morning", 66, 22, "Recently Serviced", "2026-11-23", "Filter replacement", None),
        ("2026-11-24", "M3", "Product A", "Morning", 136, 30, "Normal", "", "", None),
        ("2026-11-24", "M4", "Product B", "Evening", 254, 42, "Normal", "", "", None),
        ("2026-11-24", "M2", "Product B", "Evening", 198, 29, "Normal", "", "", None),
        # Intentional Test Case: Zero production
        ("2026-11-24", "M1", "Product A", "Evening", 40, 0, "Maintenance Required", "2026-11-24", "Conveyor jam check", None),
        # Day 15: 2026-11-25
        ("2026-11-25", "M2", "Product A", "Morning", 204, 52, "Normal", "", "", None),
        ("2026-11-25", "M1", "Product B", "Morning", 272, 48, "Normal", "", "", None),
        ("2026-11-25", "M3", "Product B", "Evening", 268, 37, "Normal", "", "", None),
        ("2026-11-25", "M4", "Product A", "Morning", 168, 46, "Recently Serviced", "2026-11-25", "Precision bearing tune", None),
        ("2026-11-25", "M2", "Product B", "Evening", 326, 50, "Normal", "", "", None),
        ("2026-11-25", "M1", "Product A", "Evening", 182, 40, "Normal", "", "", None),
    ]

    rows = []
    for idx, spec in enumerate(raw_specs, start=1):
        date_str, machine, product, shift, energy, units, m_status, m_date, m_desc, custom_prod = spec
        shift_start, shift_end = get_shift_bounds(date_str, shift)
        e_start = shift_start.strftime(DATETIME_FORMAT)
        e_end = shift_end.strftime(DATETIME_FORMAT)
        if custom_prod:
            p_start, p_end = custom_prod
        else:
            p_start, p_end = e_start, e_end

        rows.append(
            {
                "Record ID": f"R{idx:02d}",
                "Date": date_str,
                "Machine ID": machine,
                "Product": product,
                "Shift": shift,
                "Energy interval start": e_start,
                "Energy interval end": e_end,
                "Production interval start": p_start,
                "Production interval end": p_end,
                "Energy consumed (kWh)": energy,
                "Units produced": units,
                "Maintenance status": m_status,
                "Maintenance date": m_date,
                "Maintenance description": m_desc,
            }
        )
    return pd.DataFrame(rows, columns=CSV_COLUMNS)


def reset_csv_data():
    """Restore PostgreSQL (if configured) and manufacturing.csv to the 60 synthetic records."""
    return reset_records_in_store(CSV_FILE, build_synthetic_dataset)


def load_csv_data():
    """Load records from PostgreSQL (when configured) or local manufacturing.csv."""
    return load_records_df(CSV_FILE, build_synthetic_dataset)


def generate_next_record_id(df):
    """Return the next sequential Record ID (e.g. R61) not already present in df."""
    next_num = len(df) + 1
    existing_ids = set(df["Record ID"].astype(str).tolist())
    while f"R{next_num:02d}" in existing_ids:
        next_num += 1
    return f"R{next_num:02d}"


def evaluate_record(row):
    """Validate intervals, check data quality, and compute energy per unit for one record."""
    record_id = clean_text(row.get("Record ID"))
    date_str = clean_text(row.get("Date"))
    machine_id = clean_text(row.get("Machine ID"))
    product = clean_text(row.get("Product"))
    shift = clean_text(row.get("Shift"))

    e_start_raw = clean_text(row.get("Energy interval start"))
    e_end_raw = clean_text(row.get("Energy interval end"))
    p_start_raw = clean_text(row.get("Production interval start"))
    p_end_raw = clean_text(row.get("Production interval end"))

    m_status = clean_text(row.get("Maintenance status")) or "Normal"
    m_date = clean_text(row.get("Maintenance date"))
    m_desc = clean_text(row.get("Maintenance description"))

    statuses = []
    issues = []

    def add_issue(status_label, message):
        if status_label not in statuses:
            statuses.append(status_label)
        issues.append(message)

    # 1. Check energy and production interval alignment and shift validity
    e_start = parse_timestamp(e_start_raw)
    e_end = parse_timestamp(e_end_raw)
    p_start = parse_timestamp(p_start_raw)
    p_end = parse_timestamp(p_end_raw)

    intervals_valid = False
    try:
        shift_start, shift_end = get_shift_bounds(date_str, shift)
    except ValueError:
        shift_start, shift_end = None, None

    if not all([e_start, e_end, p_start, p_end]):
        add_issue("Invalid Data", "Invalid or missing energy/production interval timestamps.")
    elif e_end <= e_start or p_end <= p_start:
        add_issue("Invalid Data", "Interval end time must be after start time.")
    elif e_start != p_start or e_end != p_end:
        add_issue(
            "Interval Mismatch",
            f"Energy interval ({e_start_raw} to {e_end_raw}) does not match production interval ({p_start_raw} to {p_end_raw}).",
        )
    elif shift_start and shift_end and (e_start < shift_start or e_end > shift_end):
        add_issue(
            "Interval Mismatch",
            f"Interval ({e_start_raw} to {e_end_raw}) falls outside the {shift} shift window ({shift_start.strftime(DATETIME_FORMAT)} to {shift_end.strftime(DATETIME_FORMAT)}).",
        )
    else:
        intervals_valid = True

    # 2. Check energy and production values
    energy_state, energy_val = parse_optional_number(row.get("Energy consumed (kWh)"))
    units_state, units_val = parse_optional_number(row.get("Units produced"))

    if energy_state == "missing":
        add_issue("Missing Data", "Energy reading (kWh) is missing.")
    elif energy_state == "invalid":
        add_issue("Invalid Data", "Energy consumed must be a valid non-negative number.")

    if units_state == "missing":
        add_issue("Missing Data", "Production count (units) is missing.")
    elif units_state == "invalid":
        add_issue("Invalid Data", "Units produced must be a valid non-negative number.")
    elif units_val == 0:
        add_issue(
            "Zero Production",
            "Units produced is 0; energy per unit cannot be calculated (avoiding division by zero).",
        )

    # 3. Calculate energy per unit only when all checks pass
    is_valid_for_intensity = (
        intervals_valid and energy_state == "ok" and units_state == "ok" and units_val > 0
    )

    energy_per_unit = (energy_val / units_val) if is_valid_for_intensity else None

    return {
        "record_id": record_id,
        "date": date_str,
        "machine_id": machine_id,
        "product": product,
        "shift": shift,
        "energy_interval_start": e_start.strftime(DATETIME_FORMAT) if e_start else e_start_raw,
        "energy_interval_end": e_end.strftime(DATETIME_FORMAT) if e_end else e_end_raw,
        "production_interval_start": p_start.strftime(DATETIME_FORMAT) if p_start else p_start_raw,
        "production_interval_end": p_end.strftime(DATETIME_FORMAT) if p_end else p_end_raw,
        "energy_consumed": format_number(energy_val) if energy_state == "ok" else None,
        "units_produced": format_number(units_val) if units_state == "ok" else None,
        "energy_per_unit": round(energy_per_unit, 2) if energy_per_unit is not None else None,
        "is_valid_for_intensity": is_valid_for_intensity,
        "maintenance_status": m_status,
        "maintenance_date": m_date,
        "maintenance_description": m_desc,
        "statuses": statuses,
        "issues": issues,
        "status": statuses[0] if statuses else "Normal",
        "baseline": None,
        "upper_threshold": None,
        "lower_threshold": None,
        "is_flagged": len(statuses) > 0,
        "needs_alert": len(statuses) > 0,
    }


def classify_against_peers(rec, peer_values):
    """Apply median +/-30% threshold comparison for a single valid record against peer values."""
    if len(peer_values) < 3:
        rec["status"] = "Insufficient Comparison Data"
        rec["statuses"] = ["Insufficient Comparison Data"]
        rec["issues"].append(
            f"Only {len(peer_values)} other valid comparable record(s) found for {rec['product']} ({rec['shift']} shift); at least 3 required for baseline comparison."
        )
        rec["is_flagged"] = False
        rec["needs_alert"] = True
        return

    baseline = float(pd.Series(peer_values).median())
    if baseline <= 0:
        rec["status"] = "Insufficient Comparison Data"
        rec["statuses"] = ["Insufficient Comparison Data"]
        rec["issues"].append("Reference baseline is zero or not meaningful for threshold comparison.")
        rec["is_flagged"] = False
        rec["needs_alert"] = True
        return

    upper = round(baseline * 1.30, 2)
    lower = round(baseline * 0.70, 2)
    baseline_rounded = round(baseline, 2)

    rec["baseline"] = baseline_rounded
    rec["upper_threshold"] = upper
    rec["lower_threshold"] = lower

    actual = rec["energy_per_unit"]
    if actual > upper:
        rec["status"] = "High Energy Intensity"
        rec["statuses"] = ["High Energy Intensity"]
        rec["issues"].append(
            f"Energy intensity is {format_number(actual)} kWh/unit, exceeding the upper threshold of {format_number(upper)} kWh/unit (baseline {format_number(baseline_rounded)} kWh/unit). Review machine operation and maintenance information."
        )
        rec["is_flagged"] = True
        rec["needs_alert"] = True
    elif actual < lower:
        rec["status"] = "Low Energy Intensity"
        rec["statuses"] = ["Low Energy Intensity"]
        rec["issues"].append(
            f"Energy intensity is {format_number(actual)} kWh/unit, below the lower threshold of {format_number(lower)} kWh/unit (baseline {format_number(baseline_rounded)} kWh/unit). Review sensor reading, production count, and maintenance information."
        )
        rec["is_flagged"] = True
        rec["needs_alert"] = True
    else:
        rec["status"] = "Normal"
        rec["statuses"] = ["Normal"]
        rec["is_flagged"] = False
        rec["needs_alert"] = False


def apply_anomaly_detection(evaluated_records):
    """Compare each valid record against the median of at least 3 other valid records in the same Product + Shift group."""
    for idx, rec in enumerate(evaluated_records):
        if not rec["is_valid_for_intensity"]:
            continue

        peer_values = [
            other["energy_per_unit"]
            for other_idx, other in enumerate(evaluated_records)
            if other_idx != idx
            and other["is_valid_for_intensity"]
            and other["product"] == rec["product"]
            and other["shift"] == rec["shift"]
        ]
        classify_against_peers(rec, peer_values)


def compute_group_stats(records):
    """Return valid count, total energy, total units, and weighted energy intensity."""
    valid = [r for r in records if r["is_valid_for_intensity"]]
    total_energy = round(sum(r["energy_consumed"] for r in valid), 2)
    total_units = sum(r["units_produced"] for r in valid)
    intensity = round(total_energy / total_units, 2) if total_units > 0 else None
    return {
        "valid_count": len(valid),
        "total_energy": format_number(total_energy),
        "total_units": format_number(total_units),
        "intensity": format_number(intensity),
    }


def compute_group_intensity(records):
    """Calculate aggregate energy intensity = Sum(valid energy) / Sum(corresponding valid units)."""
    return compute_group_stats(records)["intensity"]


def validate_manual_payload(payload):
    """Validate manual input from Calculator or Edit modal and build a clean CSV row dict."""
    date_str = clean_text(payload.get("date"))
    machine_id = clean_text(payload.get("machine_id"))
    product = clean_text(payload.get("product"))
    shift = clean_text(payload.get("shift"))

    e_start_raw = clean_text(payload.get("energy_interval_start"))
    e_end_raw = clean_text(payload.get("energy_interval_end"))
    p_start_raw = clean_text(payload.get("production_interval_start"))
    p_end_raw = clean_text(payload.get("production_interval_end"))

    energy_raw = payload.get("energy_consumed", "")
    units_raw = payload.get("units_produced", "")

    m_status = clean_text(payload.get("maintenance_status")) or "Normal"
    m_date = clean_text(payload.get("maintenance_date"))
    m_desc = clean_text(payload.get("maintenance_description"))

    if not date_str:
        return None, "Date is required."
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return None, "Invalid date format. Please use YYYY-MM-DD."

    if machine_id not in ALLOWED_MACHINES:
        return None, "Please select a valid Machine ID (M1, M2, M3, or M4)."
    if product not in ALLOWED_PRODUCTS:
        return None, "Please select a valid Product (Product A or Product B)."
    if shift not in ALLOWED_SHIFTS:
        return None, "Please select a valid Shift (Morning or Evening)."
    if m_status not in ALLOWED_MAINTENANCE:
        return None, "Please select a valid Maintenance status."

    energy_text = "" if energy_raw is None else str(energy_raw).strip()
    if energy_text != "":
        try:
            energy_num = float(energy_text)
        except ValueError:
            return None, "Energy consumed must be a valid number or left blank."
        if energy_num < 0:
            return None, "Energy consumed cannot be negative."
        energy_to_save = format_number(energy_num)
    else:
        energy_to_save = ""

    units_text = "" if units_raw is None else str(units_raw).strip()
    if units_text != "":
        try:
            units_num = float(units_text)
        except ValueError:
            return None, "Units produced must be a valid number or left blank."
        if units_num < 0:
            return None, "Units produced cannot be negative."
        if not units_num.is_integer():
            return None, "Units produced must be a whole number (0 or greater)."
        units_to_save = int(units_num)
    else:
        units_to_save = ""

    e_start_dt = parse_timestamp(e_start_raw)
    e_end_dt = parse_timestamp(e_end_raw)
    p_start_dt = parse_timestamp(p_start_raw)
    p_end_dt = parse_timestamp(p_end_raw)

    row_dict = {
        "Date": date_str,
        "Machine ID": machine_id,
        "Product": product,
        "Shift": shift,
        "Energy interval start": e_start_dt.strftime(DATETIME_FORMAT) if e_start_dt else e_start_raw,
        "Energy interval end": e_end_dt.strftime(DATETIME_FORMAT) if e_end_dt else e_end_raw,
        "Production interval start": p_start_dt.strftime(DATETIME_FORMAT) if p_start_dt else p_start_raw,
        "Production interval end": p_end_dt.strftime(DATETIME_FORMAT) if p_end_dt else p_end_raw,
        "Energy consumed (kWh)": energy_to_save,
        "Units produced": units_to_save,
        "Maintenance status": m_status,
        "Maintenance date": m_date,
        "Maintenance description": m_desc,
    }
    return row_dict, None


def get_evaluated_dataset():
    """Load CSV and evaluate all records with full-dataset anomaly baselines."""
    df = load_csv_data()
    all_records = [evaluate_record(row) for _, row in df.iterrows()]
    apply_anomaly_detection(all_records)
    return df, all_records


def parse_filter_bound(value):
    """Parse a date or datetime filter string into (parsed_datetime, has_time)."""
    text = clean_text(value)
    if not text:
        return None, False
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt), True
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt), False
        except ValueError:
            continue
    return None, False


def _record_calendar_date(rec):
    """Extract the record's calendar date from Date or energy_interval_start."""
    rec_dt, _ = parse_filter_bound(rec.get("date"))
    if rec_dt:
        return rec_dt.date()
    start_dt = parse_timestamp(rec.get("energy_interval_start"))
    return start_dt.date() if start_dt else None


def filter_records(records, product="All", machine="All", shift="All", date_from="", date_to=""):
    """Apply Product, Machine, Shift, and Date/Interval Range filters without changing baselines."""
    from_dt, from_has_time = parse_filter_bound(date_from)
    to_dt, to_has_time = parse_filter_bound(date_to)

    result = []
    for r in records:
        if product != "All" and r["product"] != product:
            continue
        if machine != "All" and r["machine_id"] != machine:
            continue
        if shift != "All" and r["shift"] != shift:
            continue

        rec_date = _record_calendar_date(r)
        e_start_dt = parse_timestamp(r.get("energy_interval_start"))
        e_end_dt = parse_timestamp(r.get("energy_interval_end"))

        if from_dt:
            if from_has_time and e_start_dt and e_end_dt:
                if e_end_dt <= from_dt:
                    continue
            elif not rec_date or rec_date < from_dt.date():
                continue

        if to_dt:
            if to_has_time and e_start_dt:
                if e_start_dt > to_dt:
                    continue
            elif not rec_date or rec_date > to_dt.date():
                continue

        result.append(r)
    return result


def build_dashboard_payload(product="All", machine="All", shift="All", date_from="", date_to=""):
    """Build KPIs, charts, records, alerts, maintenance logs, and report summaries."""
    _, all_records = get_evaluated_dataset()
    filtered = filter_records(all_records, product, machine, shift, date_from, date_to)

    overall_stats = compute_group_stats(filtered)
    total_flagged = sum(1 for r in filtered if r["is_flagged"])

    # Chart 1: Daily energy intensity over time
    dates_sorted = sorted({r["date"] for r in filtered if r["date"]})
    daily_labels = dates_sorted
    daily_values = [
        compute_group_intensity([r for r in filtered if r["date"] == d]) for d in dates_sorted
    ]

    # Chart 2: Machine-wise energy intensity
    machine_labels = list(ALLOWED_MACHINES)
    machine_values = [
        compute_group_intensity([r for r in filtered if r["machine_id"] == m])
        for m in machine_labels
    ]

    # Chart 3: Product-wise energy intensity
    product_labels = list(ALLOWED_PRODUCTS)
    product_values = [
        compute_group_intensity([r for r in filtered if r["product"] == p])
        for p in product_labels
    ]

    # Chart 4: Shift-wise energy intensity grouped by product
    shift_morning_values = [
        compute_group_intensity(
            [r for r in filtered if r["product"] == p and r["shift"] == "Morning"]
        )
        for p in product_labels
    ]
    shift_evening_values = [
        compute_group_intensity(
            [r for r in filtered if r["product"] == p and r["shift"] == "Evening"]
        )
        for p in product_labels
    ]

    # Chart 5: Energy consumption vs production scatter points (valid records)
    scatter_product_a = []
    scatter_product_b = []
    for r in filtered:
        if r["is_valid_for_intensity"]:
            point = {
                "x": r["units_produced"],
                "y": r["energy_consumed"],
                "record_id": r["record_id"],
                "machine": r["machine_id"],
                "shift": r["shift"],
                "intensity": r["energy_per_unit"],
                "status": r["status"],
            }
            if r["product"] == "Product A":
                scatter_product_a.append(point)
            else:
                scatter_product_b.append(point)

    # Alerts & Anomalies (includes flagged issues plus Insufficient Comparison Data)
    alerts = []
    for r in filtered:
        if r["needs_alert"]:
            alerts.append(
                {
                    "record_id": r["record_id"],
                    "date": r["date"],
                    "energy_interval": f"{r['energy_interval_start']} to {r['energy_interval_end']}",
                    "production_interval": f"{r['production_interval_start']} to {r['production_interval_end']}",
                    "machine_id": r["machine_id"],
                    "product": r["product"],
                    "shift": r["shift"],
                    "status": r["status"],
                    "statuses": r["statuses"],
                    "reasons": r["issues"],
                    "actual_intensity": r["energy_per_unit"],
                    "baseline": r["baseline"],
                    "upper_threshold": r["upper_threshold"],
                    "lower_threshold": r["lower_threshold"],
                    "maintenance_status": r["maintenance_status"],
                    "maintenance_date": r["maintenance_date"],
                    "maintenance_description": r["maintenance_description"],
                }
            )

    # Product & Shift Summary Table for Reports
    summary_groups = []
    for prod in ALLOWED_PRODUCTS:
        for sh in ALLOWED_SHIFTS:
            group_recs = [r for r in filtered if r["product"] == prod and r["shift"] == sh]
            stats = compute_group_stats(group_recs)
            summary_groups.append(
                {
                    "product": prod,
                    "shift": sh,
                    "total_records": len(group_recs),
                    "valid_records": stats["valid_count"],
                    "total_energy": stats["total_energy"],
                    "total_units": stats["total_units"],
                    "energy_intensity": stats["intensity"],
                }
            )

    all_dates = sorted({r["date"] for r in all_records if r["date"]})

    return {
        "kpis": {
            "total_valid_energy": overall_stats["total_energy"],
            "total_valid_units": overall_stats["total_units"],
            "overall_intensity": overall_stats["intensity"],
            "total_flagged": total_flagged,
            "total_records": len(filtered),
            "valid_records_count": overall_stats["valid_count"],
        },
        "charts": {
            "over_time": {"labels": daily_labels, "values": daily_values},
            "machine_wise": {"labels": machine_labels, "values": machine_values},
            "product_wise": {"labels": product_labels, "values": product_values},
            "shift_wise": {
                "labels": product_labels,
                "morning": shift_morning_values,
                "evening": shift_evening_values,
            },
            "energy_vs_production": {
                "product_a": scatter_product_a,
                "product_b": scatter_product_b,
            },
        },
        "records": filtered,
        "alerts": alerts,
        "reports": {
            "summary_groups": summary_groups,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        },
        "filters": {
            "product": product,
            "machine": machine,
            "shift": shift,
            "date_from": date_from,
            "date_to": date_to,
            "min_date": all_dates[0] if all_dates else "",
            "max_date": all_dates[-1] if all_dates else "",
        },
    }


@app.route("/")
def index():
    """Serve the single-page industrial dashboard."""
    return render_template("index.html")


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    """Return calculated KPIs, charts, records, alerts, and report summaries."""
    product = clean_text(request.args.get("product")) or "All"
    machine = clean_text(request.args.get("machine")) or "All"
    shift = clean_text(request.args.get("shift")) or "All"
    date_from = clean_text(request.args.get("date_from"))
    date_to = clean_text(request.args.get("date_to"))
    return jsonify(build_dashboard_payload(product, machine, shift, date_from, date_to))


@app.route("/api/calculate", methods=["POST"])
def api_calculate_preview():
    """Preview energy per unit, interval alignment, and anomaly check WITHOUT saving to CSV."""
    payload = request.get_json(silent=True) or {}
    row_dict, error = validate_manual_payload(payload)
    if error:
        return jsonify({"error": error}), 400

    row_dict["Record ID"] = "PREVIEW"
    preview_rec = evaluate_record(row_dict)

    if preview_rec["is_valid_for_intensity"]:
        _, all_records = get_evaluated_dataset()
        peer_values = [
            r["energy_per_unit"]
            for r in all_records
            if r["is_valid_for_intensity"]
            and r["product"] == preview_rec["product"]
            and r["shift"] == preview_rec["shift"]
        ]
        classify_against_peers(preview_rec, peer_values)

    return jsonify({"preview": preview_rec})


@app.route("/api/records", methods=["POST"])
def api_add_record():
    """Validate and save a new manufacturing record to PostgreSQL or CSV."""
    payload = request.get_json(silent=True) or {}
    row_dict, error = validate_manual_payload(payload)
    if error:
        return jsonify({"error": error}), 400

    df = load_csv_data()
    new_id = generate_next_record_id(df)
    row_dict["Record ID"] = new_id

    insert_record(CSV_FILE, row_dict, build_synthetic_dataset)

    dashboard = build_dashboard_payload(
        clean_text(payload.get("filter_product")) or "All",
        clean_text(payload.get("filter_machine")) or "All",
        clean_text(payload.get("filter_shift")) or "All",
        clean_text(payload.get("filter_date_from")),
        clean_text(payload.get("filter_date_to")),
    )
    _, all_records = get_evaluated_dataset()
    created_record = next(r for r in all_records if r["record_id"] == new_id)

    return jsonify({"record": created_record, "dashboard": dashboard}), 201


@app.route("/api/records/<record_id>", methods=["PUT"])
def api_update_record(record_id):
    """Update an existing manufacturing or maintenance record in PostgreSQL or CSV."""
    payload = request.get_json(silent=True) or {}
    df = load_csv_data()

    matches = df.index[df["Record ID"] == record_id].tolist()
    if not matches:
        return jsonify({"error": f"Record {record_id} not found."}), 404

    row_idx = matches[0]
    existing = df.loc[row_idx].to_dict()

    # Merge incoming fields with existing row so maintenance-only updates also work cleanly
    merged_payload = {
        "date": payload.get("date", existing["Date"]),
        "machine_id": payload.get("machine_id", existing["Machine ID"]),
        "product": payload.get("product", existing["Product"]),
        "shift": payload.get("shift", existing["Shift"]),
        "energy_interval_start": payload.get("energy_interval_start", existing["Energy interval start"]),
        "energy_interval_end": payload.get("energy_interval_end", existing["Energy interval end"]),
        "production_interval_start": payload.get("production_interval_start", existing["Production interval start"]),
        "production_interval_end": payload.get("production_interval_end", existing["Production interval end"]),
        "energy_consumed": payload.get("energy_consumed", existing["Energy consumed (kWh)"]),
        "units_produced": payload.get("units_produced", existing["Units produced"]),
        "maintenance_status": payload.get("maintenance_status", existing["Maintenance status"]),
        "maintenance_date": payload.get("maintenance_date", existing["Maintenance date"]),
        "maintenance_description": payload.get("maintenance_description", existing["Maintenance description"]),
    }

    row_dict, error = validate_manual_payload(merged_payload)
    if error:
        return jsonify({"error": error}), 400

    row_dict["Record ID"] = record_id
    update_record_in_store(CSV_FILE, record_id, row_dict, build_synthetic_dataset)

    dashboard = build_dashboard_payload(
        clean_text(payload.get("filter_product")) or "All",
        clean_text(payload.get("filter_machine")) or "All",
        clean_text(payload.get("filter_shift")) or "All",
        clean_text(payload.get("filter_date_from")),
        clean_text(payload.get("filter_date_to")),
    )
    _, all_records = get_evaluated_dataset()
    updated_record = next(r for r in all_records if r["record_id"] == record_id)

    return jsonify({"record": updated_record, "dashboard": dashboard})


@app.route("/api/records/<record_id>", methods=["DELETE"])
def api_delete_record(record_id):
    """Delete a record from PostgreSQL or CSV and return recalculated dashboard data."""
    df = load_csv_data()
    if record_id not in df["Record ID"].values:
        return jsonify({"error": f"Record {record_id} not found."}), 404

    delete_record_in_store(CSV_FILE, record_id, build_synthetic_dataset)

    dashboard = build_dashboard_payload(
        clean_text(request.args.get("product")) or "All",
        clean_text(request.args.get("machine")) or "All",
        clean_text(request.args.get("shift")) or "All",
        clean_text(request.args.get("date_from")),
        clean_text(request.args.get("date_to")),
    )
    return jsonify({"message": f"Record {record_id} deleted.", "dashboard": dashboard})


@app.route("/api/export/records", methods=["GET"])
def api_export_records():
    """Download manufacturing records CSV."""
    df = load_csv_data()
    csv_text = df.to_csv(index=False)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=manufacturing_records.csv"},
    )


@app.route("/api/export/analysis", methods=["GET"])
def api_export_analysis():
    """Download calculated energy intensity analysis and status summary as CSV."""
    product = clean_text(request.args.get("product")) or "All"
    machine = clean_text(request.args.get("machine")) or "All"
    shift = clean_text(request.args.get("shift")) or "All"
    date_from = clean_text(request.args.get("date_from"))
    date_to = clean_text(request.args.get("date_to"))

    payload = build_dashboard_payload(product, machine, shift, date_from, date_to)
    rows = []
    for r in payload["records"]:
        rows.append(
            {
                "Record ID": r["record_id"],
                "Date": r["date"],
                "Machine ID": r["machine_id"],
                "Product": r["product"],
                "Shift": r["shift"],
                "Energy Consumed (kWh)": r["energy_consumed"] if r["energy_consumed"] is not None else "",
                "Units Produced": r["units_produced"] if r["units_produced"] is not None else "",
                "Energy per Unit (kWh/unit)": r["energy_per_unit"] if r["energy_per_unit"] is not None else "N/A",
                "Record Status": "; ".join(r["statuses"]) if r["statuses"] else "Normal",
                "Baseline (kWh/unit)": r["baseline"] if r["baseline"] is not None else "N/A",
                "Lower Threshold (-30%)": r["lower_threshold"] if r["lower_threshold"] is not None else "N/A",
                "Upper Threshold (+30%)": r["upper_threshold"] if r["upper_threshold"] is not None else "N/A",
                "Maintenance Status": r["maintenance_status"],
                "Maintenance Date": r["maintenance_date"],
                "Maintenance Description": r["maintenance_description"],
                "Review Notes": " | ".join(r["issues"]),
            }
        )

    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, index=False)
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=energy_analysis_report.csv"},
    )


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """Restore the 90 synthetic records in PostgreSQL/CSV and return refreshed dashboard data."""
    payload = request.get_json(silent=True) or {}
    reset_csv_data()
    return jsonify(
        {
            "message": "Demo dataset restored to the 90 synthetic records.",
            "dashboard": build_dashboard_payload(
                clean_text(payload.get("product")) or "All",
                clean_text(payload.get("machine")) or "All",
                clean_text(payload.get("shift")) or "All",
                clean_text(payload.get("date_from")),
                clean_text(payload.get("date_to")),
            ),
        }
    )


def is_running_in_streamlit():
    """Return True when executed via `streamlit run app.py` (e.g. Streamlit Cloud)."""
    try:
        import streamlit.runtime
        return streamlit.runtime.exists()
    except Exception:
        return False


def run_streamlit_app():
    """Render the complete EnergyTrack industrial dashboard using Streamlit."""
    import altair as alt
    import streamlit as st

    st.set_page_config(
        page_title="EnergyTrack | Manufacturing Energy per Unit Analysis",
        page_icon="⚡",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    if not os.path.exists(CSV_FILE):
        reset_csv_data()

    # Industrial dark-navy gradient sidebar & elevated light dashboard cards (scoped to stMain vs stSidebar)
    st.markdown(
        """
        <style>
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"], [data-testid="stMain"] {
            background: linear-gradient(180deg, #e8f0fe 0%, #f3f6fb 45%, #f8fafc 100%) !important;
            color: #1e293b !important;
        }
        [data-testid="stMain"] h1,
        [data-testid="stMain"] h2,
        [data-testid="stMain"] h3 {
            color: #0f294a !important;
        }
        [data-testid="stMain"] p:not(button p):not([role="alert"] p):not(.et-hero p):not(.et-result-card p):not(.et-pill),
        [data-testid="stMain"] label,
        [data-testid="stMain"] [data-testid="stCaptionContainer"] {
            color: #1e293b !important;
        }
        [data-testid="stMain"] input,
        [data-testid="stMain"] select,
        [data-testid="stMain"] [data-baseweb="input"] > div,
        [data-testid="stMain"] [data-baseweb="select"] > div,
        [data-testid="stMain"] [data-baseweb="select"] > div > div {
            background-color: #ffffff !important;
            color: #0f172a !important;
        }
        [data-testid="stMain"] [data-baseweb="input"] > div,
        [data-testid="stMain"] [data-baseweb="select"] > div {
            border-color: #cbd5e1 !important;
            border-radius: 8px !important;
        }
        [data-testid="stMain"] input::placeholder {
            color: #64748b !important;
            opacity: 1 !important;
        }
        [data-testid="stMain"] [data-baseweb="select"] svg {
            fill: #475569 !important;
            color: #475569 !important;
        }
        [data-testid="stMain"] [data-testid="stButton"] button,
        [data-testid="stMain"] [data-testid="stDownloadButton"] button,
        [data-testid="stMain"] [data-testid="stFormSubmitButton"] button,
        [data-testid="stMain"] button[kind="secondary"],
        [data-testid="stMain"] button[kind="secondaryFormSubmit"] {
            background-color: #ffffff !important;
            color: #0f294a !important;
            border: 1px solid #cbd5e1 !important;
            border-radius: 9px !important;
            font-weight: 600 !important;
            box-shadow: 0 1px 3px rgba(15, 41, 74, 0.06) !important;
            transition: all 0.15s ease !important;
        }
        [data-testid="stMain"] [data-testid="stButton"] button *,
        [data-testid="stMain"] [data-testid="stDownloadButton"] button *,
        [data-testid="stMain"] [data-testid="stFormSubmitButton"] button *,
        [data-testid="stMain"] button[kind="secondary"] *,
        [data-testid="stMain"] button[kind="secondaryFormSubmit"] * {
            color: #0f294a !important;
        }
        [data-testid="stMain"] [data-testid="stButton"] button:hover,
        [data-testid="stMain"] [data-testid="stDownloadButton"] button:hover,
        [data-testid="stMain"] [data-testid="stFormSubmitButton"] button:hover,
        [data-testid="stMain"] button[kind="secondary"]:hover,
        [data-testid="stMain"] button[kind="secondaryFormSubmit"]:hover {
            background-color: #eff6ff !important;
            border-color: #2563eb !important;
            color: #1d4ed8 !important;
            transform: translateY(-1px) !important;
        }
        [data-testid="stMain"] [data-testid="stButton"] button:hover *,
        [data-testid="stMain"] [data-testid="stDownloadButton"] button:hover *,
        [data-testid="stMain"] [data-testid="stFormSubmitButton"] button:hover *,
        [data-testid="stMain"] button[kind="secondary"]:hover *,
        [data-testid="stMain"] button[kind="secondaryFormSubmit"]:hover * {
            color: #1d4ed8 !important;
        }
        [data-testid="stMain"] button[kind="primary"],
        [data-testid="stMain"] button[kind="primaryFormSubmit"],
        [data-testid="stMain"] button[data-testid*="primary"] {
            background: linear-gradient(135deg, #2563eb 0%, #0d9488 100%) !important;
            color: #ffffff !important;
            border: none !important;
            border-radius: 9px !important;
            font-weight: 600 !important;
            box-shadow: 0 4px 12px rgba(37, 99, 235, 0.25) !important;
        }
        [data-testid="stMain"] button[kind="primary"] *,
        [data-testid="stMain"] button[kind="primaryFormSubmit"] *,
        [data-testid="stMain"] button[data-testid*="primary"] * {
            color: #ffffff !important;
        }
        [data-testid="stMain"] button[kind="primary"]:hover,
        [data-testid="stMain"] button[kind="primaryFormSubmit"]:hover,
        [data-testid="stMain"] button[data-testid*="primary"]:hover {
            background: linear-gradient(135deg, #1d4ed8 0%, #0f766e 100%) !important;
            transform: translateY(-1px) !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Info"]) {
            background-color: #eff6ff !important;
            border: 1px solid #bfdbfe !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Info"]) * {
            color: #1e3a8a !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Success"]) {
            background-color: #f0fdf4 !important;
            border: 1px solid #bbf7d0 !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Success"]) * {
            color: #166534 !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Warning"]) {
            background-color: #fffbeb !important;
            border: 1px solid #fde68a !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Warning"]) * {
            color: #92400e !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Error"]) {
            background-color: #fef2f2 !important;
            border: 1px solid #fecaca !important;
        }
        [data-testid="stMain"] [data-testid="stAlert"] div[role="alert"]:has([data-testid*="Error"]) * {
            color: #991b1b !important;
        }
        [data-testid="stMain"] [data-testid="stForm"],
        [data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #ffffff !important;
            border: 1px solid #dbe6f3 !important;
            border-radius: 14px !important;
            box-shadow: 0 4px 16px rgba(15, 41, 74, 0.05) !important;
        }
        [data-testid="stMain"] [data-testid="stExpander"] {
            background-color: #ffffff !important;
            border: 1px solid #dbe6f3 !important;
            border-radius: 12px !important;
        }
        [data-testid="stMain"] [data-testid="stExpander"] summary,
        [data-testid="stMain"] [data-testid="stExpander"] summary * {
            color: #0f294a !important;
            font-weight: 600 !important;
        }
        [data-testid="stSidebar"],
        [data-testid="stSidebar"] > div {
            background: linear-gradient(180deg, #07172e 0%, #0d274d 65%, #0f3460 100%) !important;
            color: #f1f5f9 !important;
        }
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] div {
            color: #f1f5f9 !important;
        }
        [data-testid="stSidebar"] .stRadio label {
            padding: 8px 12px;
            border-radius: 8px;
            margin-bottom: 3px;
            transition: background 0.15s ease;
        }
        [data-testid="stSidebar"] .stRadio label:hover {
            background: rgba(255, 255, 255, 0.08) !important;
        }
        [data-testid="stSidebar"] .stRadio label:has(input:checked) {
            background: linear-gradient(90deg, #2563eb 0%, #0d9488 100%) !important;
            box-shadow: 0 2px 10px rgba(37, 99, 235, 0.35) !important;
            font-weight: 600 !important;
        }
        [data-testid="stSidebar"] button,
        [data-testid="stSidebar"] button p {
            background-color: #991b1b !important;
            color: #ffffff !important;
        }
        [data-testid="stSidebar"] button {
            border: 1px solid #f87171 !important;
            border-radius: 8px !important;
        }
        div[data-testid="stMetric"] {
            background: linear-gradient(180deg, #ffffff 0%, #f8fbff 100%) !important;
            border: 1px solid #dbe6f3 !important;
            border-left: 5px solid #2563eb !important;
            padding: 15px 18px !important;
            border-radius: 14px !important;
            box-shadow: 0 4px 16px rgba(15, 41, 74, 0.06) !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) div[data-testid="stMetric"] {
            border-left-color: #0d9488 !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(3) div[data-testid="stMetric"] {
            border-left-color: #6366f1 !important;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) div[data-testid="stMetric"] {
            border-left-color: #dc2626 !important;
        }
        div[data-testid="stMetric"] label,
        div[data-testid="stMetric"] label p {
            color: #475569 !important;
            font-weight: 600 !important;
            white-space: normal !important;
        }
        div[data-testid="stMetric"] [data-testid="stMetricValue"],
        div[data-testid="stMetric"] [data-testid="stMetricValue"] div {
            color: #0f294a !important;
            font-size: 1.5rem !important;
            font-weight: 700 !important;
            white-space: normal !important;
            overflow: visible !important;
        }
        .et-hero {
            background: linear-gradient(135deg, #0b1f3a 0%, #1d4ed8 58%, #0d9488 100%);
            border-radius: 16px;
            padding: 20px 24px;
            margin-bottom: 18px;
            box-shadow: 0 8px 24px rgba(11, 31, 58, 0.16);
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
        }
        .et-hero h1 {
            margin: 0 !important;
            padding: 0 !important;
            font-size: 1.75rem !important;
            font-weight: 700 !important;
            color: #ffffff !important;
            line-height: 1.2 !important;
        }
        .et-hero p {
            margin: 4px 0 0 0 !important;
            font-size: 0.92rem !important;
            color: #dbeafe !important;
        }
        .et-hero-badges {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }
        .et-hero-badge {
            background: rgba(255, 255, 255, 0.16);
            border: 1px solid rgba(255, 255, 255, 0.28);
            color: #ffffff !important;
            padding: 5px 12px;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            backdrop-filter: blur(4px);
        }
        .et-sec-badge {
            display: inline-block;
            background: #eff6ff;
            color: #1d4ed8;
            border: 1px solid #bfdbfe;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.02em;
            margin: 4px 0 10px 0;
        }
        .et-result-card {
            background: #ffffff;
            border: 1px solid #dbe6f3;
            border-radius: 14px;
            padding: 18px 20px;
            box-shadow: 0 4px 16px rgba(15, 41, 74, 0.06);
            margin-top: 8px;
            margin-bottom: 12px;
        }
        .et-result-head {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 10px;
            margin-bottom: 14px;
        }
        .et-result-title {
            font-size: 1.08rem;
            font-weight: 700;
            color: #0f294a;
        }
        .et-pill {
            display: inline-block;
            padding: 4px 12px;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 700;
        }
        .et-pill-normal { background: #dcfce7; color: #166534 !important; border: 1px solid #86efac; }
        .et-pill-high { background: #fee2e2; color: #991b1b !important; border: 1px solid #fca5a5; }
        .et-pill-low { background: #dbeafe; color: #1e40af !important; border: 1px solid #93c5fd; }
        .et-pill-warn { background: #fef3c7; color: #92400e !important; border: 1px solid #fcd34d; }
        .et-result-grid {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 12px;
            margin-bottom: 12px;
        }
        .et-result-stat {
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
            padding: 10px 14px;
        }
        .et-result-stat-label {
            font-size: 0.78rem;
            color: #64748b;
            font-weight: 600;
        }
        .et-result-stat-val {
            font-size: 1.25rem;
            color: #0f294a;
            font-weight: 700;
            margin-top: 2px;
        }
        .et-result-formula {
            background: #f1f5f9;
            border-left: 4px solid #2563eb;
            border-radius: 6px;
            padding: 8px 12px;
            font-family: monospace;
            font-size: 0.88rem;
            color: #0f294a;
        }
        .et-alert-anomaly {
            background: #fef2f2;
            color: #1e293b !important;
            border: 1px solid #fecaca;
            border-left: 5px solid #b91c1c;
            padding: 13px 16px;
            border-radius: 10px;
            margin-bottom: 10px;
            box-shadow: 0 2px 6px rgba(185, 28, 28, 0.05);
        }
        .et-alert-warn {
            background: #fffaf5;
            color: #1e293b !important;
            border: 1px solid #fed7aa;
            border-left: 5px solid #c2410c;
            padding: 13px 16px;
            border-radius: 10px;
            margin-bottom: 10px;
            box-shadow: 0 2px 6px rgba(194, 65, 12, 0.05);
        }
        .et-alert-info {
            background: #f8fafc;
            color: #1e293b !important;
            border: 1px solid #cbd5e1;
            border-left: 5px solid #2563eb;
            padding: 13px 16px;
            border-radius: 10px;
            margin-bottom: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    def _status_badge_md(statuses):
        return ", ".join(statuses) if statuses else "Normal"

    def _render_filter_bar(key_prefix, full_payload):
        min_parsed, _ = parse_filter_bound(full_payload["filters"]["min_date"])
        max_parsed, _ = parse_filter_bound(full_payload["filters"]["max_date"])
        min_dt = min_parsed.date() if min_parsed else datetime(2026, 11, 11).date()
        max_dt = max_parsed.date() if max_parsed else datetime(2026, 11, 25).date()
        if min_dt > max_dt:
            min_dt, max_dt = max_dt, min_dt

        c1, c2, c3, c4, c5 = st.columns(5)
        prod = c1.selectbox("Product", ["All"] + ALLOWED_PRODUCTS, key=f"{key_prefix}_prod")
        mach = c2.selectbox("Machine", ["All"] + ALLOWED_MACHINES, key=f"{key_prefix}_mach")
        shift = c3.selectbox("Shift", ["All"] + ALLOWED_SHIFTS, key=f"{key_prefix}_shift")
        d_from = c4.date_input(
            "Date From",
            value=None,
            min_value=min_dt,
            max_value=max_dt,
            format="YYYY-MM-DD",
            key=f"{key_prefix}_date_from",
        )
        d_to = c5.date_input(
            "Date To",
            value=None,
            min_value=min_dt,
            max_value=max_dt,
            format="YYYY-MM-DD",
            key=f"{key_prefix}_date_to",
        )
        if d_from and d_to and d_from > d_to:
            st.warning("'Date From' is after 'Date To'. Please select a valid date range.")
        return (
            prod,
            mach,
            shift,
            d_from.strftime("%Y-%m-%d") if d_from else "",
            d_to.strftime("%Y-%m-%d") if d_to else "",
        )

    def _style_chart(chart, height=280):
        return (
            chart.properties(height=height)
            .configure_view(strokeWidth=0)
            .configure_axis(
                gridColor="#e2e8f0",
                domainColor="#cbd5e1",
                tickColor="#cbd5e1",
                labelColor="#475569",
                titleColor="#0f294a",
            )
            .configure_legend(labelColor="#1e293b", titleColor="#0f294a", orient="bottom")
        )

    def _render_charts_block(payload, include_all_five=False):
        charts = payload["charts"]
        col_a, col_b = st.columns(2)

        with col_a:
            with st.container(border=True):
                st.subheader("Energy Intensity Trend (kWh/unit)")
                df_time = pd.DataFrame(
                    {"Date": charts["over_time"]["labels"], "Intensity": charts["over_time"]["values"]}
                ).dropna()
                if df_time.empty:
                    st.info("No valid time-series measurements for selected filters.")
                else:
                    avg_val = round(float(df_time["Intensity"].mean()), 2)
                    df_time["Average"] = avg_val
                    area = (
                        alt.Chart(df_time)
                        .mark_area(
                            interpolate="monotone",
                            line={"color": "#2563eb", "width": 3},
                            color=alt.Gradient(
                                gradient="linear",
                                stops=[
                                    alt.GradientStop(color="rgba(37, 99, 235, 0.04)", offset=0),
                                    alt.GradientStop(color="rgba(37, 99, 235, 0.34)", offset=1),
                                ],
                                x1=1,
                                x2=1,
                                y1=1,
                                y2=0,
                            ),
                        )
                        .encode(
                            x=alt.X("Date:N", title="Date", axis=alt.Axis(labelAngle=-30)),
                            y=alt.Y("Intensity:Q", title="kWh / Unit", scale=alt.Scale(zero=True, padding=10)),
                        )
                    )
                    points = (
                        alt.Chart(df_time)
                        .mark_circle(size=75, color="#1d4ed8", stroke="#ffffff", strokeWidth=1.5)
                        .encode(
                            x=alt.X("Date:N"),
                            y=alt.Y("Intensity:Q"),
                            tooltip=["Date", "Intensity", "Average"],
                        )
                    )
                    avg_rule = (
                        alt.Chart(pd.DataFrame({"Average": [avg_val]}))
                        .mark_rule(strokeDash=[6, 4], color="#dc2626", strokeWidth=2)
                        .encode(y="Average:Q", tooltip=[alt.Tooltip("Average:Q", title="Period Avg (kWh/u)")])
                    )
                    st.altair_chart(_style_chart(area + points + avg_rule, 280), use_container_width=True)

        with col_b:
            with st.container(border=True):
                st.subheader("Machine-wise Energy Intensity")
                df_mach = pd.DataFrame(
                    {"Machine": charts["machine_wise"]["labels"], "Intensity": charts["machine_wise"]["values"]}
                ).dropna()
                if df_mach.empty:
                    st.info("No valid machine measurements available.")
                else:
                    bars_m = (
                        alt.Chart(df_mach)
                        .mark_bar(cornerRadiusTopLeft=8, cornerRadiusTopRight=8, size=48)
                        .encode(
                            x=alt.X("Machine:N", axis=alt.Axis(labelAngle=0)),
                            y=alt.Y("Intensity:Q", title="kWh / Unit", scale=alt.Scale(padding=18)),
                            color=alt.Color(
                                "Machine:N",
                                scale=alt.Scale(
                                    domain=["M1", "M2", "M3", "M4"],
                                    range=["#2563eb", "#0d9488", "#f59e0b", "#6366f1"],
                                ),
                                legend=None,
                            ),
                            tooltip=["Machine", "Intensity"],
                        )
                    )
                    labels_m = (
                        alt.Chart(df_mach)
                        .mark_text(dy=-10, fontWeight="bold", color="#0f294a")
                        .encode(x="Machine:N", y="Intensity:Q", text=alt.Text("Intensity:Q", format=".2f"))
                    )
                    st.altair_chart(_style_chart(bars_m + labels_m, 280), use_container_width=True)

        if include_all_five:
            col_c, col_d = st.columns(2)
            shift_parent = col_c
        else:
            shift_parent = st.container()

        with shift_parent:
            with st.container(border=True):
                st.subheader("Product & Shift Comparison")
                rows_shift = []
                for idx, p_name in enumerate(charts["shift_wise"]["labels"]):
                    if charts["shift_wise"]["morning"][idx] is not None:
                        rows_shift.append({"Product": p_name, "Shift": "Morning", "Intensity": charts["shift_wise"]["morning"][idx]})
                    if charts["shift_wise"]["evening"][idx] is not None:
                        rows_shift.append({"Product": p_name, "Shift": "Evening", "Intensity": charts["shift_wise"]["evening"][idx]})
                df_shift = pd.DataFrame(rows_shift)
                if df_shift.empty:
                    st.info("No valid shift comparison data available.")
                else:
                    bars_s = (
                        alt.Chart(df_shift)
                        .mark_bar(cornerRadiusTopLeft=6, cornerRadiusTopRight=6)
                        .encode(
                            x=alt.X("Product:N", axis=alt.Axis(labelAngle=0)),
                            xOffset="Shift:N",
                            y=alt.Y("Intensity:Q", title="kWh / Unit", scale=alt.Scale(padding=18)),
                            color=alt.Color("Shift:N", scale=alt.Scale(domain=["Morning", "Evening"], range=["#2563eb", "#0d9488"])),
                            tooltip=["Product", "Shift", "Intensity"],
                        )
                    )
                    labels_s = (
                        alt.Chart(df_shift)
                        .mark_text(dy=-9, fontWeight="bold", fontSize=11, color="#0f294a")
                        .encode(x="Product:N", xOffset="Shift:N", y="Intensity:Q", text=alt.Text("Intensity:Q", format=".2f"))
                    )
                    st.altair_chart(_style_chart(bars_s + labels_s, 280), use_container_width=True)

        if include_all_five:
            with col_d:
                with st.container(border=True):
                    st.subheader("Product-wise Energy Intensity")
                    df_prod = pd.DataFrame(
                        {"Product": charts["product_wise"]["labels"], "Intensity": charts["product_wise"]["values"]}
                    ).dropna()
                    if df_prod.empty:
                        st.info("No valid product data available.")
                    else:
                        bars_p = (
                            alt.Chart(df_prod)
                            .mark_bar(cornerRadiusTopLeft=8, cornerRadiusTopRight=8, size=56)
                            .encode(
                                x=alt.X("Product:N", axis=alt.Axis(labelAngle=0)),
                                y=alt.Y("Intensity:Q", title="kWh / Unit", scale=alt.Scale(padding=18)),
                                color=alt.Color("Product:N", scale=alt.Scale(range=["#0d9488", "#2563eb"]), legend=None),
                                tooltip=["Product", "Intensity"],
                            )
                        )
                        labels_p = (
                            alt.Chart(df_prod)
                            .mark_text(dy=-10, fontWeight="bold", color="#0f294a")
                            .encode(x="Product:N", y="Intensity:Q", text=alt.Text("Intensity:Q", format=".2f"))
                        )
                        st.altair_chart(_style_chart(bars_p + labels_p, 280), use_container_width=True)

            with st.container(border=True):
                st.subheader("Energy Consumption vs Production Efficiency (Bubble View)")
                scatter_rows = []
                for p_name, pts in [("Product A", charts["energy_vs_production"]["product_a"]), ("Product B", charts["energy_vs_production"]["product_b"])]:
                    for pt in pts:
                        scatter_rows.append(
                            {
                                "Record ID": pt["record_id"],
                                "Product": p_name,
                                "Machine": pt["machine"],
                                "Shift": pt["shift"],
                                "Units": pt["x"],
                                "Energy (kWh)": pt["y"],
                                "Intensity (kWh/u)": pt["intensity"],
                                "Status": pt["status"],
                            }
                        )
                df_sc = pd.DataFrame(scatter_rows)
                if df_sc.empty:
                    st.info("No valid batch scatter points available.")
                else:
                    chart_sc = (
                        alt.Chart(df_sc)
                        .mark_point(filled=True, opacity=0.88)
                        .encode(
                            x=alt.X("Units:Q", title="Units Produced", scale=alt.Scale(zero=False, padding=15)),
                            y=alt.Y("Energy (kWh):Q", title="Energy Consumed (kWh)", scale=alt.Scale(zero=False, padding=15)),
                            size=alt.Size("Intensity (kWh/u):Q", title="Intensity (kWh/u)", scale=alt.Scale(range=[70, 420])),
                            color=alt.Color("Product:N", scale=alt.Scale(domain=["Product A", "Product B"], range=["#0d9488", "#2563eb"])),
                            shape=alt.Shape("Status:N", title="Batch Status"),
                            tooltip=["Record ID", "Product", "Machine", "Shift", "Units", "Energy (kWh)", "Intensity (kWh/u)", "Status"],
                        )
                    )
                    st.altair_chart(_style_chart(chart_sc, 320), use_container_width=True)

            with st.container(border=True):
                st.subheader("Daily Machine & Shift Intensity Heatmap (kWh/unit)")
                heat_groups = {}
                for r in payload["records"]:
                    if not r["is_valid_for_intensity"]:
                        continue
                    key = (r["date"], f"{r['machine_id']} · {r['shift']}")
                    bucket = heat_groups.setdefault(key, {"energy": 0.0, "units": 0})
                    bucket["energy"] += r["energy_consumed"]
                    bucket["units"] += r["units_produced"]
                heat_rows = [
                    {
                        "Date": dt,
                        "Lane": lane,
                        "Energy (kWh)": round(vals["energy"], 2),
                        "Units": vals["units"],
                        "Intensity": round(vals["energy"] / vals["units"], 2),
                    }
                    for (dt, lane), vals in sorted(heat_groups.items())
                    if vals["units"] > 0
                ]
                df_heat = pd.DataFrame(heat_rows)
                if df_heat.empty:
                    st.info("No valid records available for heatmap.")
                else:
                    heat_rect = (
                        alt.Chart(df_heat)
                        .mark_rect(cornerRadius=5, stroke="#ffffff", strokeWidth=2)
                        .encode(
                            x=alt.X("Date:N", title="Date", axis=alt.Axis(labelAngle=-30)),
                            y=alt.Y("Lane:N", title="Machine & Shift"),
                            color=alt.Color("Intensity:Q", title="kWh / Unit", scale=alt.Scale(scheme="tealblues")),
                            tooltip=["Date", "Lane", "Energy (kWh)", "Units", "Intensity"],
                        )
                    )
                    heat_text = (
                        alt.Chart(df_heat)
                        .mark_text(fontSize=10, fontWeight="bold")
                        .encode(
                            x="Date:N",
                            y="Lane:N",
                            text=alt.Text("Intensity:Q", format=".1f"),
                            color=alt.condition(
                                alt.datum.Intensity > 6.5,
                                alt.value("#ffffff"),
                                alt.value("#0f172a"),
                            ),
                        )
                    )
                    st.altair_chart(_style_chart(heat_rect + heat_text, 310), use_container_width=True)

            col_e1, col_e2 = st.columns(2)
            with col_e1:
                with st.container(border=True):
                    st.subheader("Valid Energy Share by Machine & Product")
                    mix_totals = {}
                    for r in payload["records"]:
                        if r["is_valid_for_intensity"]:
                            seg = f"{r['machine_id']} · {r['product']}"
                            mix_totals[seg] = mix_totals.get(seg, 0.0) + r["energy_consumed"]
                    grand_total = sum(mix_totals.values())
                    df_mix = pd.DataFrame(
                        [
                            {
                                "Segment": seg,
                                "Energy (kWh)": round(val, 2),
                                "Share (%)": round((val / grand_total) * 100, 1) if grand_total > 0 else 0.0,
                            }
                            for seg, val in sorted(mix_totals.items())
                        ]
                    )
                    if df_mix.empty:
                        st.info("No valid energy share data available.")
                    else:
                        donut = (
                            alt.Chart(df_mix)
                            .mark_arc(innerRadius=58, outerRadius=105, cornerRadius=6, padAngle=0.03)
                            .encode(
                                theta=alt.Theta("Energy (kWh):Q"),
                                color=alt.Color(
                                    "Segment:N",
                                    scale=alt.Scale(
                                        range=[
                                            "#2563eb",
                                            "#60a5fa",
                                            "#0d9488",
                                            "#2dd4bf",
                                            "#f59e0b",
                                            "#fbbf24",
                                            "#6366f1",
                                            "#a5b4fc",
                                        ]
                                    ),
                                ),
                                tooltip=["Segment", "Energy (kWh)", "Share (%)"],
                            )
                        )
                        st.altair_chart(_style_chart(donut, 270), use_container_width=True)

            with col_e2:
                with st.container(border=True):
                    st.subheader("Batch Quality & Anomaly Breakdown")
                    status_counts = {}
                    for r in payload["records"]:
                        label = r["status"] or "Normal"
                        status_counts[label] = status_counts.get(label, 0) + 1
                    df_st = pd.DataFrame(
                        [{"Status": st_name, "Count": cnt} for st_name, cnt in status_counts.items()]
                    )
                    if df_st.empty:
                        st.info("No batch status records available.")
                    else:
                        status_palette = {
                            "Normal": "#0d9488",
                            "High Energy Intensity": "#dc2626",
                            "Low Energy Intensity": "#2563eb",
                            "Missing Data": "#d97706",
                            "Zero Production": "#b91c1c",
                            "Interval Mismatch": "#ea580c",
                            "Invalid Data": "#7c3aed",
                            "Insufficient Comparison Data": "#64748b",
                        }
                        domain_st = list(df_st["Status"])
                        range_st = [status_palette.get(s, "#2563eb") for s in domain_st]
                        bars_st = (
                            alt.Chart(df_st)
                            .mark_bar(cornerRadiusTopRight=6, cornerRadiusBottomRight=6, size=24)
                            .encode(
                                y=alt.Y("Status:N", sort="-x", title=None),
                                x=alt.X("Count:Q", title="Batches", scale=alt.Scale(padding=15)),
                                color=alt.Color("Status:N", scale=alt.Scale(domain=domain_st, range=range_st), legend=None),
                                tooltip=["Status", "Count"],
                            )
                        )
                        labels_st = (
                            alt.Chart(df_st)
                            .mark_text(dx=10, fontWeight="bold", color="#0f294a")
                            .encode(y=alt.Y("Status:N", sort="-x"), x="Count:Q", text="Count:Q")
                        )
                        st.altair_chart(_style_chart(bars_st + labels_st, 270), use_container_width=True)

    full_payload = build_dashboard_payload()

    # Sidebar Navigation
    with st.sidebar:
        st.markdown("## ⚡ EnergyTrack")
        st.caption("Manufacturing Energy Analytics · Synthetic Demo Dataset")
        nav_choice = st.radio(
            "Navigation",
            [
                "Overview",
                "Energy Calculator",
                "Manufacturing Records",
                "Energy Analytics",
                "Maintenance Logs",
                "Alerts & Anomalies",
                "Reports",
            ],
            label_visibility="collapsed",
        )
        st.divider()
        storage_info = get_storage_status()
        db_icon = "🟢" if storage_info["connected"] else "🟡"
        st.caption(f"{db_icon} Storage: {storage_info['backend']}")
        st.caption(f"Records: {len(full_payload['records'])} | Flagged: {full_payload['kpis']['total_flagged']}")
        if st.button("Reset Demo Data", use_container_width=True):
            reset_csv_data()
            st.success("Restored 90 synthetic records.")
            st.rerun()

    page_subtitles = {
        "Overview": "Live KPIs, energy intensity trends, and recent operational alerts across M1–M4.",
        "Energy Calculator": "Validate interval alignment, preview kWh/unit intensity, and detect anomalies before saving.",
        "Manufacturing Records": "Search, inspect, edit, or delete production & meter batches in PostgreSQL.",
        "Energy Analytics": "Multi-dimensional breakdown across machines, shifts, products, and 15-day heatmaps.",
        "Maintenance Logs": "Track machine servicing history alongside energy intensity anomalies.",
        "Alerts & Anomalies": "Review flagged high/low energy spikes, missing data, zero production, and mismatches.",
        "Reports": "Weighted Product & Shift summary tables and one-click CSV report exports.",
    }
    storage_badge = "🟢 PostgreSQL Live" if storage_info["connected"] else "🟡 CSV Fallback"
    st.markdown(
        f"""
        <div class="et-hero">
            <div>
                <h1>⚡ {nav_choice}</h1>
                <p>{page_subtitles.get(nav_choice, "Manufacturing Energy per Unit Analysis")}</p>
            </div>
            <div class="et-hero-badges">
                <span class="et-hero-badge">4 Machines · M1–M4</span>
                <span class="et-hero-badge">{len(full_payload['records'])} Records</span>
                <span class="et-hero-badge">{storage_badge}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 1. OVERVIEW
    if nav_choice == "Overview":
        prod, mach, shift, d_from, d_to = _render_filter_bar("ov", full_payload)
        ov_data = build_dashboard_payload(prod, mach, shift, d_from, d_to)
        k = ov_data["kpis"]

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Valid Energy (kWh)", k["total_valid_energy"])
        m2.metric("Total Production (Units)", k["total_valid_units"])
        m3.metric("Overall Energy / Unit", f"{k['overall_intensity']} kWh/u" if k["overall_intensity"] is not None else "N/A")
        m4.metric("Records Requiring Review", k["total_flagged"])

        _render_charts_block(ov_data, include_all_five=False)

        col_l, col_r = st.columns(2)
        with col_l:
            st.subheader("Recent Alerts")
            if not ov_data["alerts"]:
                st.info("No alerts for the selected filters.")
            else:
                for a in ov_data["alerts"][-4:][::-1]:
                    cls = "et-alert-anomaly" if a["status"] in ("High Energy Intensity", "Low Energy Intensity") else "et-alert-warn"
                    st.markdown(
                        f"<div class='{cls}'><strong>{a['record_id']} · {a['machine_id']} · {a['product']} ({a['shift']})</strong><br/>"
                        f"<small>{_status_badge_md(a['statuses'])}</small><br/>{a['reasons'][0]}</div>",
                        unsafe_allow_html=True,
                    )
        with col_r:
            st.subheader("Recent Manufacturing Records")
            recent_df = pd.DataFrame(
                [
                    {
                        "ID": r["record_id"],
                        "Date": r["date"],
                        "Machine": r["machine_id"],
                        "Product": r["product"],
                        "Intensity": f"{r['energy_per_unit']} kWh/u" if r["energy_per_unit"] is not None else "N/A",
                        "Status": _status_badge_md(r["statuses"]),
                    }
                    for r in ov_data["records"][-6:][::-1]
                ]
            )
            st.dataframe(recent_df, use_container_width=True, hide_index=True)

    # 2. ENERGY CALCULATOR
    elif nav_choice == "Energy Calculator":
        st.info("Use **Calculate** to preview the formula and anomaly check without saving, or **Save Record** to persist to PostgreSQL (or CSV fallback).")

        presets = [
            ("Normal (100/25)", "normal"),
            ("Missing Energy", "missing"),
            ("Zero Prod", "zero"),
            ("Mismatch", "mismatch"),
            ("High (80/10)", "high"),
            ("Low (20/10)", "low"),
            ("Evening Midnight", "evening"),
        ]
        if "calc_defaults" not in st.session_state:
            st.session_state["calc_defaults"] = {
                "date": "2026-11-26", "machine": "M1", "product": "Product A", "shift": "Morning",
                "energy": "100", "units": "25", "m_status": "Normal", "m_date": "", "m_desc": "", "p_end_override": ""
            }

        with st.expander("⚡ Quick Demo / Viva Presets (Optional — Click to auto-fill sample inputs)", expanded=False):
            preset_cols = st.columns(7)
            for idx, (label, p_key) in enumerate(presets):
                if preset_cols[idx].button(label, key=f"preset_{p_key}", use_container_width=True):
                    base = {"date": "2026-11-26", "machine": "M1", "product": "Product A", "shift": "Morning", "energy": "", "units": "", "m_status": "Normal", "m_date": "", "m_desc": "", "p_end_override": ""}
                    if p_key == "normal":
                        base.update({"energy": "100", "units": "25"})
                    elif p_key == "missing":
                        base.update({"energy": "", "units": "25"})
                    elif p_key == "zero":
                        base.update({"energy": "100", "units": "0", "m_status": "Maintenance Required", "m_date": "2026-11-26", "m_desc": "Conveyor stop check"})
                    elif p_key == "mismatch":
                        base.update({"energy": "100", "units": "25", "p_end_override": "2026-11-26 15:00"})
                    elif p_key == "high":
                        base.update({"machine": "M2", "energy": "80", "units": "10", "m_status": "Maintenance Required", "m_date": "2026-11-26", "m_desc": "Motor inspection"})
                    elif p_key == "low":
                        base.update({"energy": "20", "units": "10", "m_status": "Recently Serviced", "m_date": "2026-11-26", "m_desc": "Filter replacement"})
                    elif p_key == "evening":
                        base.update({"shift": "Evening", "energy": "125", "units": "25"})
                    st.session_state["calc_defaults"] = base
                    st.rerun()

        d = st.session_state["calc_defaults"]
        with st.container(border=True):
            st.markdown("<span class='et-sec-badge'>1 · BATCH &amp; MACHINE</span>", unsafe_allow_html=True)
            r1c1, r1c2, r1c3, r1c4 = st.columns(4)
            c_date = r1c1.text_input("Date (YYYY-MM-DD)", value=d["date"])
            c_machine = r1c2.selectbox("Machine", ALLOWED_MACHINES, index=ALLOWED_MACHINES.index(d["machine"]))
            c_product = r1c3.selectbox("Product", ALLOWED_PRODUCTS, index=ALLOWED_PRODUCTS.index(d["product"]))
            c_shift = r1c4.selectbox("Shift", ALLOWED_SHIFTS, index=ALLOWED_SHIFTS.index(d["shift"]))

            try:
                s_dt, e_dt = get_shift_bounds(c_date, c_shift)
                auto_start = s_dt.strftime(DATETIME_FORMAT)
                auto_end = e_dt.strftime(DATETIME_FORMAT)
            except Exception:
                auto_start, auto_end = "", ""

            st.markdown("<span class='et-sec-badge'>2 · SHIFT TIME INTERVALS</span>", unsafe_allow_html=True)
            r2c1, r2c2, r2c3, r2c4 = st.columns(4)
            e_start = r2c1.text_input("Energy Interval Start", value=auto_start)
            e_end = r2c2.text_input("Energy Interval End", value=auto_end)
            p_start = r2c3.text_input("Production Interval Start", value=auto_start)
            p_end = r2c4.text_input("Production Interval End", value=d["p_end_override"] or auto_end)

            st.markdown("<span class='et-sec-badge'>3 · ENERGY, PRODUCTION &amp; MAINTENANCE</span>", unsafe_allow_html=True)
            r3c1, r3c2, r3c3, r3c4 = st.columns(4)
            c_energy = r3c1.text_input("Energy Consumed (kWh)", value=d["energy"], placeholder="Leave blank for missing")
            c_units = r3c2.text_input("Units Produced", value=d["units"], placeholder="Leave blank or 0")
            c_m_status = r3c3.selectbox("Maintenance Status", ALLOWED_MAINTENANCE, index=ALLOWED_MAINTENANCE.index(d["m_status"]))
            c_m_date = r3c4.text_input("Maintenance Date (Optional)", value=d["m_date"])
            c_m_desc = st.text_input("Maintenance Description (Optional)", value=d["m_desc"])

            b1, b2, b3 = st.columns([1, 1, 1])
            calc_clicked = b1.button("Calculate", type="secondary", use_container_width=True)
            save_clicked = b2.button("Save Record", type="primary", use_container_width=True)
            clear_clicked = b3.button("Clear", use_container_width=True)

        if clear_clicked:
            st.session_state["calc_defaults"] = {
                "date": "2026-11-26", "machine": "M1", "product": "Product A", "shift": "Morning",
                "energy": "", "units": "", "m_status": "Normal", "m_date": "", "m_desc": "", "p_end_override": ""
            }
            st.session_state.pop("calc_preview", None)
            st.rerun()

        calc_payload = {
            "date": c_date,
            "machine_id": c_machine,
            "product": c_product,
            "shift": c_shift,
            "energy_interval_start": e_start,
            "energy_interval_end": e_end,
            "production_interval_start": p_start,
            "production_interval_end": p_end,
            "energy_consumed": c_energy,
            "units_produced": c_units,
            "maintenance_status": c_m_status,
            "maintenance_date": c_m_date,
            "maintenance_description": c_m_desc,
        }

        if calc_clicked:
            row_dict, err = validate_manual_payload(calc_payload)
            if err:
                st.error(err)
            else:
                row_dict["Record ID"] = "PREVIEW"
                prev = evaluate_record(row_dict)
                if prev["is_valid_for_intensity"]:
                    _, all_recs = get_evaluated_dataset()
                    peers = [
                        r["energy_per_unit"]
                        for r in all_recs
                        if r["is_valid_for_intensity"] and r["product"] == prev["product"] and r["shift"] == prev["shift"]
                    ]
                    classify_against_peers(prev, peers)
                st.session_state["calc_preview"] = (prev, True)

        if save_clicked:
            row_dict, err = validate_manual_payload(calc_payload)
            if err:
                st.error(err)
            else:
                df = load_csv_data()
                new_id = generate_next_record_id(df)
                row_dict["Record ID"] = new_id
                insert_record(CSV_FILE, row_dict, build_synthetic_dataset)
                _, all_recs = get_evaluated_dataset()
                saved_rec = next(r for r in all_recs if r["record_id"] == new_id)
                st.session_state["calc_preview"] = (saved_rec, False)
                st.success(f"Record {new_id} saved.")

        if "calc_preview" in st.session_state:
            rec, is_prev = st.session_state["calc_preview"]
            title_txt = "Preview Result (Not Saved)" if is_prev else f"Saved Record ({rec['record_id']})"
            e_txt = f"{rec['energy_consumed']} kWh" if rec["energy_consumed"] is not None else "Missing"
            u_txt = f"{rec['units_produced']} units" if rec["units_produced"] is not None else "Missing"
            epu_txt = f"{rec['energy_per_unit']} kWh/u" if rec["energy_per_unit"] is not None else "N/A"
            status_txt = _status_badge_md(rec["statuses"])

            if rec["status"] == "Normal":
                pill_cls = "et-pill-normal"
            elif rec["status"] in ("High Energy Intensity", "Zero Production", "Invalid Data"):
                pill_cls = "et-pill-high"
            elif rec["status"] == "Low Energy Intensity":
                pill_cls = "et-pill-low"
            else:
                pill_cls = "et-pill-warn"

            if rec["energy_per_unit"] is not None:
                formula_html = (
                    f"Energy per unit = {rec['energy_consumed']} kWh ÷ {rec['units_produced']} units = "
                    f"<strong>{rec['energy_per_unit']} kWh/unit</strong>"
                )
            else:
                formula_html = "Formula skipped (N/A) due to data-quality or interval validation check."

            baseline_html = ""
            if rec["baseline"] is not None:
                baseline_html = (
                    f"<div style='margin-top:8px; font-size:0.86rem; color:#475569;'>"
                    f"<strong>Comparable Group Baseline ({rec['product']} · {rec['shift']}):</strong> "
                    f"{rec['baseline']} kWh/unit &nbsp;|&nbsp; "
                    f"Normal range (±30%): <strong>{rec['lower_threshold']} – {rec['upper_threshold']} kWh/unit</strong>"
                    f"</div>"
                )

            st.markdown(
                f"""
                <div class="et-result-card">
                    <div class="et-result-head">
                        <span class="et-result-title">{title_txt}</span>
                        <span class="et-pill {pill_cls}">{status_txt}</span>
                    </div>
                    <div class="et-result-grid">
                        <div class="et-result-stat">
                            <div class="et-result-stat-label">Energy Consumed</div>
                            <div class="et-result-stat-val">{e_txt}</div>
                        </div>
                        <div class="et-result-stat">
                            <div class="et-result-stat-label">Units Produced</div>
                            <div class="et-result-stat-val">{u_txt}</div>
                        </div>
                        <div class="et-result-stat">
                            <div class="et-result-stat-label">Energy Intensity</div>
                            <div class="et-result-stat-val">{epu_txt}</div>
                        </div>
                    </div>
                    <div class="et-result-formula">{formula_html}</div>
                    {baseline_html}
                </div>
                """,
                unsafe_allow_html=True,
            )
            for msg in rec["issues"]:
                st.warning(msg)

    # 3. MANUFACTURING RECORDS
    elif nav_choice == "Manufacturing Records":
        sc1, sc2, sc3, sc4 = st.columns(4)
        q = sc1.text_input("Search", placeholder="ID, machine, product, notes...").strip().lower()
        fp = sc2.selectbox("Filter Product", ["All"] + ALLOWED_PRODUCTS)
        fm = sc3.selectbox("Filter Machine", ["All"] + ALLOWED_MACHINES)
        fs = sc4.selectbox("Filter Shift", ["All"] + ALLOWED_SHIFTS)

        rows = [
            r for r in full_payload["records"]
            if (fp == "All" or r["product"] == fp)
            and (fm == "All" or r["machine_id"] == fm)
            and (fs == "All" or r["shift"] == fs)
            and (not q or q in f"{r['record_id']} {r['date']} {r['machine_id']} {r['product']} {r['shift']} {r['maintenance_description']} {_status_badge_md(r['statuses'])}".lower())
        ]

        rec_df = pd.DataFrame(
            [
                {
                    "Record ID": r["record_id"],
                    "Date": r["date"],
                    "Machine": r["machine_id"],
                    "Product": r["product"],
                    "Shift": r["shift"],
                    "Energy (kWh)": r["energy_consumed"] if r["energy_consumed"] is not None else "Missing",
                    "Units": r["units_produced"] if r["units_produced"] is not None else "Missing",
                    "Energy / Unit": f"{r['energy_per_unit']} kWh/u" if r["energy_per_unit"] is not None else "N/A",
                    "Energy Interval": f"{r['energy_interval_start']} → {r['energy_interval_end']}",
                    "Production Interval": f"{r['production_interval_start']} → {r['production_interval_end']}",
                    "Maintenance": r["maintenance_status"],
                    "Status": _status_badge_md(r["statuses"]),
                }
                for r in rows
            ]
        )
        st.dataframe(rec_df, use_container_width=True, hide_index=True)

        if rows:
            st.divider()
            st.subheader("Edit or Delete Record")
            rec_ids = [r["record_id"] for r in rows]
            sel_id = st.selectbox("Select Record ID", rec_ids)
            sel_rec = next(r for r in rows if r["record_id"] == sel_id)

            with st.form("st_edit_form"):
                ec1, ec2, ec3 = st.columns(3)
                e_en = ec1.text_input("Energy Consumed (kWh)", value="" if sel_rec["energy_consumed"] is None else str(sel_rec["energy_consumed"]))
                e_un = ec2.text_input("Units Produced", value="" if sel_rec["units_produced"] is None else str(sel_rec["units_produced"]))
                e_ms = ec3.selectbox("Maintenance Status", ALLOWED_MAINTENANCE, index=ALLOWED_MAINTENANCE.index(sel_rec["maintenance_status"]))
                ec4, ec5 = st.columns(2)
                e_p_end = ec4.text_input("Production Interval End", value=sel_rec["production_interval_end"])
                e_md = ec5.text_input("Maintenance Description", value=sel_rec["maintenance_description"])
                upd_btn = st.form_submit_button("Save Changes", type="primary")

                if upd_btn:
                    merged = {
                        "date": sel_rec["date"],
                        "machine_id": sel_rec["machine_id"],
                        "product": sel_rec["product"],
                        "shift": sel_rec["shift"],
                        "energy_interval_start": sel_rec["energy_interval_start"],
                        "energy_interval_end": sel_rec["energy_interval_end"],
                        "production_interval_start": sel_rec["production_interval_start"],
                        "production_interval_end": e_p_end,
                        "energy_consumed": e_en,
                        "units_produced": e_un,
                        "maintenance_status": e_ms,
                        "maintenance_date": sel_rec["maintenance_date"],
                        "maintenance_description": e_md,
                    }
                    row_dict, err = validate_manual_payload(merged)
                    if err:
                        st.error(err)
                    else:
                        row_dict["Record ID"] = sel_id
                        update_record_in_store(CSV_FILE, sel_id, row_dict, build_synthetic_dataset)
                        st.success(f"Record {sel_id} updated.")
                        st.rerun()

            if st.button(f"Delete Record {sel_id}", type="secondary"):
                delete_record_in_store(CSV_FILE, sel_id, build_synthetic_dataset)
                st.success(f"Record {sel_id} deleted.")
                st.rerun()

    # 4. ENERGY ANALYTICS
    elif nav_choice == "Energy Analytics":
        prod, mach, shift, d_from, d_to = _render_filter_bar("an", full_payload)
        an_data = build_dashboard_payload(prod, mach, shift, d_from, d_to)
        st.caption("Grouped energy intensity uses weighted Sum(Valid Energy) ÷ Sum(Corresponding Valid Units) and compares shifts within each product separately.")
        _render_charts_block(an_data, include_all_five=True)

    # 5. MAINTENANCE LOGS
    elif nav_choice == "Maintenance Logs":
        m_df = pd.DataFrame(
            [
                {
                    "Record ID": r["record_id"],
                    "Date": r["date"],
                    "Machine": r["machine_id"],
                    "Product / Shift": f"{r['product']} ({r['shift']})",
                    "Maintenance Status": r["maintenance_status"],
                    "Maintenance Date": r["maintenance_date"] or "—",
                    "Description": r["maintenance_description"] or "—",
                    "Record Status": _status_badge_md(r["statuses"]),
                }
                for r in full_payload["records"]
            ]
        )
        st.dataframe(m_df, use_container_width=True, hide_index=True)

        st.subheader("Update Maintenance Information")
        m_ids = [r["record_id"] for r in full_payload["records"]]
        m_sel = st.selectbox("Record ID to Update", m_ids)
        m_rec = next(r for r in full_payload["records"] if r["record_id"] == m_sel)
        with st.form("st_maint_form"):
            mc1, mc2, mc3 = st.columns(3)
            new_ms = mc1.selectbox("Status", ALLOWED_MAINTENANCE, index=ALLOWED_MAINTENANCE.index(m_rec["maintenance_status"]))
            new_md = mc2.text_input("Maintenance Date", value=m_rec["maintenance_date"])
            new_desc = mc3.text_input("Description", value=m_rec["maintenance_description"])
            if st.form_submit_button("Update Maintenance", type="primary"):
                df = load_csv_data()
                idx = df.index[df["Record ID"] == m_sel].tolist()[0]
                row_dict = df.loc[idx].to_dict()
                row_dict["Maintenance status"] = new_ms
                row_dict["Maintenance date"] = new_md.strip()
                row_dict["Maintenance description"] = new_desc.strip()
                update_record_in_store(CSV_FILE, m_sel, row_dict, build_synthetic_dataset)
                st.success(f"Maintenance log updated for {m_sel}.")
                st.rerun()

    # 6. ALERTS & ANOMALIES
    elif nav_choice == "Alerts & Anomalies":
        alert_types = [
            "All", "High Energy Intensity", "Low Energy Intensity", "Missing Data",
            "Zero Production", "Interval Mismatch", "Invalid Data", "Insufficient Comparison Data"
        ]
        sel_type = st.selectbox("Filter by Alert Type", alert_types)
        filtered_alerts = [
            a for a in full_payload["alerts"]
            if sel_type == "All" or sel_type in a["statuses"] or a["status"] == sel_type
        ]
        if not filtered_alerts:
            st.info("No alerts match the selected alert type.")
        else:
            for a in filtered_alerts:
                cls = "et-alert-anomaly" if a["status"] in ("High Energy Intensity", "Low Energy Intensity") else ("et-alert-info" if a["status"] == "Insufficient Comparison Data" else "et-alert-warn")
                actual_t = f"{a['actual_intensity']} kWh/unit" if a["actual_intensity"] is not None else "N/A"
                base_t = f"{a['baseline']} kWh/unit ({a['lower_threshold']}–{a['upper_threshold']})" if a["baseline"] is not None else "N/A"
                maint_t = f"{a['maintenance_status']} {('(' + a['maintenance_date'] + ') ') if a['maintenance_date'] else ''}{a['maintenance_description']}"
                reasons_html = "<br/>".join(f"• {msg}" for msg in a["reasons"])
                st.markdown(
                    f"<div class='{cls}'>"
                    f"<strong>{a['record_id']} · Machine {a['machine_id']} · {a['product']} ({a['shift']})</strong> "
                    f"[{_status_badge_md(a['statuses'])}]<br/>"
                    f"<small>Date: {a['date']} | Energy: {a['energy_interval']} | Production: {a['production_interval']}</small><br/>"
                    f"{reasons_html}<br/>"
                    f"<small><strong>Actual:</strong> {actual_t} | <strong>Baseline &amp; Thresholds:</strong> {base_t} | <strong>Maintenance:</strong> {maint_t}</small>"
                    f"</div>",
                    unsafe_allow_html=True,
                )

    # 7. REPORTS
    elif nav_choice == "Reports":
        k = full_payload["kpis"]
        r1, r2, r3, r4 = st.columns(4)
        r1.metric("Total Valid Energy", f"{k['total_valid_energy']} kWh")
        r2.metric("Total Production", f"{k['total_valid_units']} units")
        r3.metric("Overall Intensity", f"{k['overall_intensity']} kWh/u" if k["overall_intensity"] is not None else "N/A")
        r4.metric("Flagged Records", k["total_flagged"])

        st.subheader("Product and Shift Summary (Weighted Group Intensity)")
        rep_df = pd.DataFrame(
            [
                {
                    "Product": g["product"],
                    "Shift": g["shift"],
                    "Total Records": g["total_records"],
                    "Valid Records": g["valid_records"],
                    "Total Valid Energy (kWh)": g["total_energy"],
                    "Total Valid Units": g["total_units"],
                    "Group Energy Intensity (kWh/unit)": g["energy_intensity"] if g["energy_intensity"] is not None else "N/A",
                }
                for g in full_payload["reports"]["summary_groups"]
            ]
        )
        st.dataframe(rep_df, use_container_width=True, hide_index=True)

        records_csv = load_csv_data().to_csv(index=False)
        analysis_rows = [
            {
                "Record ID": r["record_id"],
                "Date": r["date"],
                "Machine ID": r["machine_id"],
                "Product": r["product"],
                "Shift": r["shift"],
                "Energy Consumed (kWh)": r["energy_consumed"] if r["energy_consumed"] is not None else "",
                "Units Produced": r["units_produced"] if r["units_produced"] is not None else "",
                "Energy per Unit (kWh/unit)": r["energy_per_unit"] if r["energy_per_unit"] is not None else "N/A",
                "Record Status": _status_badge_md(r["statuses"]),
                "Baseline (kWh/unit)": r["baseline"] if r["baseline"] is not None else "N/A",
                "Lower Threshold (-30%)": r["lower_threshold"] if r["lower_threshold"] is not None else "N/A",
                "Upper Threshold (+30%)": r["upper_threshold"] if r["upper_threshold"] is not None else "N/A",
                "Maintenance Status": r["maintenance_status"],
                "Maintenance Date": r["maintenance_date"],
                "Maintenance Description": r["maintenance_description"],
                "Review Notes": " | ".join(r["issues"]),
            }
            for r in full_payload["records"]
        ]
        analysis_csv = pd.DataFrame(analysis_rows).to_csv(index=False)

        dl1, dl2 = st.columns(2)
        dl1.download_button(
            "Download Manufacturing Records CSV",
            data=records_csv,
            file_name="manufacturing_records.csv",
            mime="text/csv",
            use_container_width=True,
        )
        dl2.download_button(
            "Download Energy Analysis CSV",
            data=analysis_csv,
            file_name="energy_analysis_report.csv",
            mime="text/csv",
            use_container_width=True,
        )


if is_running_in_streamlit():
    run_streamlit_app()
elif __name__ == "__main__":
    if not os.path.exists(CSV_FILE):
        reset_csv_data()
    app.run(debug=True, host="127.0.0.1", port=5000)
