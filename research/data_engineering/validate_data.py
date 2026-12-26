
import argparse
import csv
import json
from collections import Counter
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
    """Read CSV headers and records without modifying the source file."""
    with Path(path).open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        rows = list(reader)
    return headers, rows


def _text(value):
    """Convert a CSV value to a trimmed string."""
    return "" if value is None else str(value).strip()


def parse_optional_integer(value, field, errors, warnings=None):
    """Parse an optional non-negative integer.

    Blank optional values are unknown, not zero and not errors.
    Unknown values are recorded as warnings.
    """
    raw_value = _text(value)

    if raw_value == "":
        if warnings is not None:
            warnings.append(f"{field} is unknown or unavailable.")
        return None

    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        errors.append(f"{field} must be an integer when present.")
        return None

    if parsed < 0:
        errors.append(f"{field} cannot be negative.")
        return None

    return parsed


def find_duplicate_request_ids(paths):
    """Find IDs that occur more than once across all supplied files."""
    counts = Counter()

    for path in paths:
        _headers, rows = read_rows(path)

        for row in rows:
            request_id = _text(row.get("request_id"))
            if request_id:
                counts[request_id] += 1

    return {
        request_id
        for request_id, count in counts.items()
        if count > 1
    }


def validate_row(row, row_number, duplicate_ids, warnings=None):
    """Return validation errors and collect non-fatal warnings."""
    if warnings is None:
        warnings = []

    errors = []
    request_id = _text(row.get("request_id"))

    required = [
        "request_id",
        "timestamp",
        "department_id",
        "provider_id",
        "model_name",
        "status_code",
        "success",
    ]

    for field in required:
        if not _text(row.get(field)):
            errors.append(f"Required field '{field}' is empty.")

    if request_id and request_id in duplicate_ids:
        errors.append(f"Duplicate request_id: {request_id}.")

    # Timestamp validation
    timestamp = _text(row.get("timestamp"))

    if timestamp:
        try:
            parsed_timestamp = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )

            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() is None
            ):
                errors.append(
                    "timestamp must include timezone information."
                )

        except ValueError:
            errors.append(
                "timestamp is not a valid ISO 8601 datetime."
            )

    # Provider and model validation
    provider = _text(row.get("provider_id"))
    model = _text(row.get("model_name"))

    if provider and provider not in PROVIDERS:
        errors.append(f"Unknown provider_id: {provider}.")

    elif provider and model and model not in PROVIDERS[provider]:
        errors.append(
            f"Model {model} is not registered for {provider}."
        )

    # Department validation
    department = _text(row.get("department_id"))

    if department and department not in DEPARTMENTS:
        errors.append(f"Unknown department_id: {department}.")

    # Fictional user-to-department mapping
    user = _text(row.get("user_name"))

    if user and user not in USERS:
        errors.append(f"Unknown synthetic user_name: {user}.")

    elif user and department and USERS[user] != department:
        errors.append(
            "department_id does not match the synthetic user mapping."
        )

    # Token validation
    input_tokens = parse_optional_integer(
        row.get("input_tokens"),
        "input_tokens",
        errors,
        warnings,
    )

    output_tokens = parse_optional_integer(
        row.get("output_tokens"),
        "output_tokens",
        errors,
        warnings,
    )

    total_tokens = parse_optional_integer(
        row.get("total_tokens"),
        "total_tokens",
        errors,
        warnings,
    )

    # A missing total is allowed because total_tokens is nullable.
    # Compare only when all three values are available.
    if input_tokens is not None and output_tokens is not None:
        if total_tokens is not None:
            if total_tokens != input_tokens + output_tokens:
                errors.append(
                    "total_tokens must equal input_tokens + output_tokens."
                )

    elif total_tokens is not None:
        warnings.append(
            "total_tokens cannot be checked because "
            "input_tokens or output_tokens is unknown."
        )

    # Cost validation
    cost_value = _text(row.get("cost_usd"))

    if cost_value == "":
        warnings.append("cost_usd is unknown or unavailable.")

    else:
        try:
            cost = Decimal(cost_value)

            if not cost.is_finite():
                errors.append(
                    "cost_usd must be a finite decimal number."
                )

            elif cost < 0:
                errors.append("cost_usd cannot be negative.")

        except (InvalidOperation, ValueError):
            errors.append(
                "cost_usd must be a valid decimal number."
            )

    # HTTP status validation
    status_value = _text(row.get("status_code"))
    status_code = None

    if status_value:
        try:
            status_code = int(status_value)

            if status_code not in ALLOWED_STATUS:
                errors.append(
                    f"Undocumented synthetic status_code: {status_code}."
                )

        except ValueError:
            errors.append("status_code must be an integer.")

    # Success flag validation
    success = _text(row.get("success"))

    if success not in {"0", "1"}:
        if success:
            errors.append("success must be 0 or 1.")

    elif status_code in ALLOWED_STATUS:
        expected_success = "1" if status_code == 200 else "0"

        if success != expected_success:
            errors.append(
                "success does not match the documented status_code mapping."
            )

    # Latency validation
    parse_optional_integer(
        row.get("latency_ms"),
        "latency_ms",
        errors,
        warnings,
    )

    return errors


def _classify(errors, warnings):
    """Classify a record as valid, warning, or invalid."""
    if errors:
        return "invalid"

    if warnings:
        return "warning"

    return "valid"


def validate_file(path, expected_valid, duplicate_ids=None):
    """Validate a CSV file and classify every record.

    If duplicate_ids is provided, it is used to check duplicates across
    multiple files. Otherwise, duplicates are checked within this file.
    """
    path = Path(path)
    headers, rows = read_rows(path)

    missing_columns = [
        field for field in FIELDS
        if field not in headers
    ]

    file_errors = [
        f"Missing required column: {name}"
        for name in missing_columns
    ]

    if duplicate_ids is None:
        counts = Counter(
            _text(row.get("request_id"))
            for row in rows
            if _text(row.get("request_id"))
        )

        duplicate_ids = {
            request_id
            for request_id, count in counts.items()
            if count > 1
        }

    record_results = []
    record_errors = []
    record_warnings = []

    if not rows:
        file_errors.append(
            "CSV dataset is empty. At least one data record is required."
        )

    for index, row in enumerate(rows, start=2):
        errors = []
        warnings = []

        # Extra CSV values
        if row.get(None) is not None:
            errors.append(
                "CSV row contains extra values beyond the expected columns."
            )

        # Missing CSV cells
        missing_values = [
            field for field in FIELDS
            if field in headers and row.get(field) is None
        ]

        if missing_values:
            errors.append(
                "CSV row has fewer values than expected. "
                f"Missing values for: {', '.join(missing_values)}."
            )

        clean_row = {
            field: _text(row.get(field))
            for field in FIELDS
        }

        errors.extend(
            validate_row(
                clean_row,
                index,
                duplicate_ids,
                warnings,
            )
        )

        classification = _classify(errors, warnings)

        result = {
            "row_number": index,
            "request_id": clean_row.get("request_id", ""),
            "classification": classification,
            "errors": errors,
            "warnings": warnings,
        }

        record_results.append(result)

        if errors:
            record_errors.append({
                "row_number": index,
                "request_id": clean_row.get("request_id", ""),
                "errors": errors,
            })

        if warnings:
            record_warnings.append({
                "row_number": index,
                "request_id": clean_row.get("request_id", ""),
                "warnings": warnings,
            })

    valid_rows = sum(
        item["classification"] == "valid"
        for item in record_results
    )

    warning_rows = sum(
        item["classification"] == "warning"
        for item in record_results
    )

    invalid_rows = sum(
        item["classification"] == "invalid"
        for item in record_results
    )

    # Warnings are non-fatal.
    if file_errors:
        status = "failed"

    elif expected_valid:
        status = "passed" if invalid_rows == 0 else "failed"

    else:
        status = "passed" if invalid_rows > 0 else "failed"

    try:
        display_path = str(path.relative_to(BASE_DIR))
    except ValueError:
        display_path = path.name

    return {
        "file": display_path,
        "expected_content": (
            "valid_only" if expected_valid else "deliberately_invalid"
        ),
        "total_records": len(rows),
        "valid_records": valid_rows,
        "warning_records": warning_rows,
        "invalid_records": invalid_rows,
        "rows_with_errors": invalid_rows,
        "rows_with_warnings": warning_rows,
        "status": status,
        "missing_columns": missing_columns,
        "file_errors": file_errors,
        "record_results": record_results,
        "record_errors": record_errors,
        "record_warnings": record_warnings,
    }


def build_report(valid_path=VALID_FILE, invalid_path=INVALID_FILE):
    """Validate both files and enforce request ID uniqueness across them."""
    duplicate_ids = find_duplicate_request_ids([
        valid_path,
        invalid_path,
    ])

    valid_result = validate_file(
        valid_path,
        expected_valid=True,
        duplicate_ids=duplicate_ids,
    )

    invalid_result = validate_file(
        invalid_path,
        expected_valid=False,
        duplicate_ids=duplicate_ids,
    )

    file_results = (valid_result, invalid_result)

    total = sum(
        result["total_records"]
        for result in file_results
    )

    valid_count = sum(
        result["valid_records"]
        for result in file_results
    )

    warning_count = sum(
        result["warning_records"]
        for result in file_results
    )

    invalid_count = sum(
        result["invalid_records"]
        for result in file_results
    )

    return {
        "report_name": "AI Usage Data Quality Report",
        "classification_guide": {
            "valid": "No validation errors or warnings were found.",
            "warning": (
                "No validation errors were found, but optional "
                "information is unknown or cannot be checked."
            ),
            "invalid": "One or more validation errors were found.",
        },
        "summary": {
            "total_records_across_files": total,
            "valid_records": valid_count,
            "warning_records": warning_count,
            "invalid_records": invalid_count,
            "valid_file_status": valid_result["status"],
            "invalid_file_status": invalid_result["status"],
            "duplicate_request_ids_across_files": sorted(duplicate_ids),
        },
        "files": {
            "valid_dataset": valid_result,
            "invalid_test_dataset": invalid_result,
        },
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Validate both synthetic CSV datasets "
            "and write a JSON report."
        )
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

    summary = report["summary"]

    print(
        "Valid dataset status: "
        f"{report['files']['valid_dataset']['status']}"
    )

    print(
        "Invalid test dataset status: "
        f"{report['files']['invalid_test_dataset']['status']}"
    )

    print(
        f"Total records: {summary['total_records_across_files']}"
    )

    print(
        "Classifications: "
        f"{summary['valid_records']} valid, "
        f"{summary['warning_records']} warning, "
        f"{summary['invalid_records']} invalid"
    )

    print(f"Report saved to: {args.report}")


if __name__ == "__main__":
    main()
