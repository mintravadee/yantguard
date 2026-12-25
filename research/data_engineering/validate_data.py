
import argparse
import csv
import json
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "datasets"
REPORT_DIR = BASE_DIR / "reports"
VALID_FILE = DATASET_DIR / "synthetic_requests.csv"
INVALID_FILE = DATASET_DIR / "invalid_requests.csv"
REPORT_FILE = REPORT_DIR / "quality_report.json"

FIELDS = [
    "request_id", "timestamp", "user_name", "department_id",
    "provider_id", "model_name", "input_tokens", "output_tokens",
    "total_tokens", "cost_usd", "status_code", "success",
    "latency_ms", "error",
]

USERS = {
    "synthetic_user_001": "dept_001",
    "synthetic_user_002": "dept_001",
    "synthetic_user_003": "dept_002",
    "synthetic_user_004": "dept_002",
    "synthetic_user_005": "dept_003",
    "synthetic_user_006": "dept_003",
}

PROVIDERS = {
    "provider_001": {"model-alpha", "model-beta"},
    "provider_002": {"model-alpha", "model-gamma"},
}

DEPARTMENTS = {"dept_001", "dept_002", "dept_003"}
ALLOWED_STATUS = {200, 500}


def read_rows(path):
    with path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        rows = list(reader)
    return headers, rows


def parse_optional_integer(value, field, errors):
    if value == "":
        return None

    try:
        parsed = int(value)
    except (TypeError, ValueError):
        errors.append(f"{field} must be an integer when present.")
        return None

    if parsed < 0:
        errors.append(f"{field} cannot be negative.")

    return parsed


def validate_row(row, row_number, duplicate_ids):
    errors = []
    request_id = row.get("request_id", "").strip()

    required = [
        "request_id", "timestamp", "department_id", "provider_id",
        "model_name", "status_code", "success",
    ]

    for field in required:
        if not row.get(field, "").strip():
            errors.append(f"Required field '{field}' is empty.")

    if request_id and request_id in duplicate_ids:
        errors.append(f"Duplicate request_id: {request_id}.")

    timestamp = row.get("timestamp", "")

    if timestamp:
        try:
            parsed_timestamp = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )
            if parsed_timestamp.tzinfo is None:
                errors.append("timestamp must include timezone information.")
        except ValueError:
            errors.append("timestamp is not a valid ISO 8601 datetime.")

    provider = row.get("provider_id", "")
    model = row.get("model_name", "")

    if provider and provider not in PROVIDERS:
        errors.append(f"Unknown provider_id: {provider}.")
    elif provider and model and model not in PROVIDERS[provider]:
        errors.append(f"Model {model} is not registered for {provider}.")

    department = row.get("department_id", "")

    if department and department not in DEPARTMENTS:
        errors.append(f"Unknown department_id: {department}.")

    user = row.get("user_name", "")

    if user and user not in USERS:
        errors.append(f"Unknown synthetic user_name: {user}.")
    elif user and department and USERS[user] != department:
        errors.append("department_id does not match the synthetic user mapping.")

    input_tokens = parse_optional_integer(
        row.get("input_tokens", ""), "input_tokens", errors
    )
    output_tokens = parse_optional_integer(
        row.get("output_tokens", ""), "output_tokens", errors
    )
    total_tokens = parse_optional_integer(
        row.get("total_tokens", ""), "total_tokens", errors
    )

    if input_tokens is not None and output_tokens is not None:
        if total_tokens is None:
            errors.append(
                "total_tokens is required when both token counts are known."
            )
        elif total_tokens != input_tokens + output_tokens:
            errors.append(
                "total_tokens must equal input_tokens + output_tokens."
            )
    elif total_tokens is not None:
        errors.append(
            "total_tokens must be empty when either component is unknown."
        )

    cost = row.get("cost_usd", "")

    if cost:
        try:
            if Decimal(cost) < 0:
                errors.append("cost_usd cannot be negative.")
        except InvalidOperation:
            errors.append("cost_usd must be a valid decimal number.")

    status_code = None

    try:
        status_code = int(row.get("status_code", ""))
        if status_code not in ALLOWED_STATUS:
            errors.append(
                f"Undocumented synthetic status_code: {status_code}."
            )
    except (TypeError, ValueError):
        if row.get("status_code", "").strip():
            errors.append("status_code must be an integer.")

    success = row.get("success", "")

    if success not in {"0", "1"}:
        errors.append("success must be 0 or 1.")
    elif status_code in ALLOWED_STATUS:
        expected_success = "1" if status_code == 200 else "0"
        if success != expected_success:
            errors.append(
                "success does not match the documented status_code mapping."
            )

    parse_optional_integer(
        row.get("latency_ms", ""), "latency_ms", errors
    )

    return errors




def validate_file(path, expected_valid):
    """Validate CSV structure and record contents."""

    headers, rows = read_rows(path)

    # Check required columns.
    missing_columns = [
        field for field in FIELDS
        if field not in headers
    ]

    request_id_counts = {}

    for row in rows:
        request_id = (row.get("request_id") or "").strip()

        if request_id:
            request_id_counts[request_id] = (
                request_id_counts.get(request_id, 0) + 1
            )

    duplicate_ids = {
        request_id
        for request_id, count in request_id_counts.items()
        if count > 1
    }

    record_errors = []
    record_errors = []

    if missing_columns:
        record_errors.append({
            "row_number": 1,
            "request_id": "",
            "errors": [
                f"Missing required column: {name}"
                for name in missing_columns
            ],
        })

    # An empty CSV is invalid, even when its headers are correct.
    if not rows:
        record_errors.append({
            "row_number": 0,
            "request_id": "",
            "errors": [
                "CSV dataset is empty. At least one data record is required."
            ],
        })

    for index, row in enumerate(rows, start=2):
        structural_errors = []

        # Detect extra values beyond the expected columns.
        if row.get(None) is not None:
            structural_errors.append(
                "CSV row contains extra values beyond the expected columns."
            )

        # Detect missing CSV cells.
        missing_values = [
            field for field in FIELDS
            if field in headers and row.get(field) is None
        ]

        if missing_values:
            structural_errors.append(
                "CSV row has fewer values than expected. "
                f"Missing values for: {', '.join(missing_values)}."
            )

        # Prepare the row for normal field validation.
        clean_row = {
            field: (
                row.get(field, "")
                if row.get(field) is not None
                else ""
            )
            for field in FIELDS
        }

        # Combine structure errors and field validation errors.
        errors = structural_errors + validate_row(
            clean_row,
            index,
            duplicate_ids,
        )

        if errors:
            record_errors.append({
                "row_number": index,
                "request_id": clean_row.get("request_id", ""),
                "errors": errors,
            })

    invalid_row_count = len(record_errors)

    # Empty datasets must always fail validation.
    if not rows:
        status = "failed"

    # Compare results with the expected dataset purpose.
    elif expected_valid and invalid_row_count == 0:
        status = "passed"

    elif not expected_valid and invalid_row_count > 0:
        status = "passed"

    else:
        status = "failed"

    if path.is_relative_to(BASE_DIR):
        display_path = str(path.relative_to(BASE_DIR))
    else:
        display_path = path.name

    return {
        "file": display_path,
        "expected_content": (
            "valid_only" if expected_valid else "deliberately_invalid"
        ),
        "total_records": len(rows),
        "rows_with_errors": invalid_row_count,
        "status": status,
        "missing_columns": missing_columns,
        "record_errors": record_errors,
    }


def build_report(valid_path=VALID_FILE, invalid_path=INVALID_FILE):
    valid_result = validate_file(
        valid_path,
        expected_valid=True,
    )

    invalid_result = validate_file(
        invalid_path,
        expected_valid=False,
    )

    total = (
        valid_result["total_records"]
        + invalid_result["total_records"]
    )

    valid_rows = (
        valid_result["total_records"]
        - valid_result["rows_with_errors"]
    )

    invalid_rows = total - valid_rows

    report = {
        "report_name": "AI Usage Data Quality Report",
        "summary": {
            "total_records_across_files": total,
            "valid_records": valid_rows,
            "invalid_records": invalid_rows,
            "valid_file_status": valid_result["status"],
            "invalid_file_status": invalid_result["status"],
        },
        "files": {
            "valid_dataset": valid_result,
            "invalid_test_dataset": invalid_result,
        },
    }

    return report


def main():
    parser = argparse.ArgumentParser(
        description="Validate both synthetic CSV datasets."
    )

    parser.add_argument(
        "--valid-file",
        type=Path,
        default=VALID_FILE,
    )

    parser.add_argument(
        "--invalid-file",
        type=Path,
        default=INVALID_FILE,
    )

    parser.add_argument(
        "--report",
        type=Path,
        default=REPORT_FILE,
    )

    args = parser.parse_args()

    report = build_report(
        args.valid_file,
        args.invalid_file,
    )

    args.report.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    args.report.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    print(
        "Valid dataset status: "
        f"{report['files']['valid_dataset']['status']}"
    )

    print(
        "Invalid test dataset status: "
        f"{report['files']['invalid_test_dataset']['status']}"
    )

    print(
        "Total records: "
        f"{report['summary']['total_records_across_files']}"
    )

    print(f"Report saved to: {args.report}")


if __name__ == "__main__":
    main()
