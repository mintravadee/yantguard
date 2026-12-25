
import argparse
import csv
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "datasets"
VALID_FILE = DATASET_DIR / "synthetic_requests.csv"
INVALID_FILE = DATASET_DIR / "invalid_requests.csv"

DEFAULT_SIZE = 1000
DEFAULT_SEED = 42
REFERENCE_DATE = datetime(2026, 12, 24, 23, 59, 59, tzinfo=timezone.utc)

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
    "provider_001": {
        "model-alpha": (Decimal("2.00"), Decimal("8.00")),
        "model-beta": (Decimal("1.00"), Decimal("4.00")),
    },
    "provider_002": {
        "model-alpha": (Decimal("1.50"), Decimal("6.00")),
        "model-gamma": (Decimal("0.50"), Decimal("2.00")),
    },
}
INVALID_TYPES = [
    "missing_request_id", "duplicate_request_id", "negative_tokens",
    "incorrect_total_tokens", "negative_cost", "invalid_timestamp",
    "unknown_provider", "unknown_department", "missing_model_name",
    "invalid_status_code",
]


def timestamp_for(rng):
    moment = REFERENCE_DATE - timedelta(seconds=rng.randint(0, 30 * 86400))
    return moment.isoformat().replace("+00:00", "Z")


def cost_for(input_tokens, output_tokens, prices):
    in_price, out_price = prices
    value = (
        Decimal(input_tokens) * in_price
        + Decimal(output_tokens) * out_price
    ) / Decimal("1000000")
    return str(value.quantize(Decimal("0.00000001")))


def generate_valid_record(number, rng):
    provider_id = rng.choice(list(PROVIDERS))
    model_name = rng.choice(list(PROVIDERS[provider_id]))
    user_name = rng.choice(list(USERS))
    department_id = USERS[user_name]

    if rng.random() < 0.05:
        input_tokens = output_tokens = total_tokens = cost_usd = ""
    else:
        input_tokens = rng.randint(10, 5000)
        output_tokens = rng.randint(10, 3000)
        total_tokens = input_tokens + output_tokens
        cost_usd = cost_for(
            input_tokens, output_tokens,
            PROVIDERS[provider_id][model_name]
        )
        if rng.random() < 0.05:
            cost_usd = ""

    status_code = rng.choices([200, 500], weights=[80, 20], k=1)[0]
    return {
        "request_id": f"req_{number:06d}",
        "timestamp": timestamp_for(rng),
        "user_name": user_name,
        "department_id": department_id,
        "provider_id": provider_id,
        "model_name": model_name,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "cost_usd": cost_usd,
        "status_code": status_code,
        "success": 1 if status_code == 200 else 0,
        "latency_ms": rng.randint(20, 3000),
        "error": "" if status_code == 200 else "Synthetic provider error",
    }


def invalid_plan(invalid_count):
    if invalid_count >= 100:
        return [kind for kind in INVALID_TYPES for _ in range(10)]
    if invalid_count >= 10:
        return [
            "missing_request_id", "duplicate_request_id",
            "duplicate_request_id", "negative_tokens",
            "incorrect_total_tokens", "negative_cost",
            "invalid_timestamp", "unknown_provider",
            "unknown_department", "missing_model_name",
        ]
    return ["negative_tokens"]


def generate_invalid_record(number, kind, rng):
    row = generate_valid_record(100000 + number, rng)
    if kind == "missing_request_id":
        row["request_id"] = ""
    elif kind == "negative_tokens":
        row.update(input_tokens=-100, output_tokens=200, total_tokens=100)
    elif kind == "incorrect_total_tokens":
        row.update(input_tokens=150, output_tokens=250, total_tokens=350)
    elif kind == "negative_cost":
        row["cost_usd"] = "-1.00000000"
    elif kind == "invalid_timestamp":
        row["timestamp"] = "not-a-valid-timestamp"
    elif kind == "unknown_provider":
        row["provider_id"] = "provider_unknown"
    elif kind == "unknown_department":
        row["department_id"] = "dept_unknown"
    elif kind == "missing_model_name":
        row["model_name"] = ""
    elif kind == "invalid_status_code":
        row["status_code"] = 99999
    elif kind != "duplicate_request_id":
        raise ValueError(f"Unknown invalid-data category: {kind}")
    return row


def generate_dataset(total_size=DEFAULT_SIZE, seed=DEFAULT_SEED):
    if total_size not in (10, 100, 1000):
        raise ValueError("Size must be 10, 100, or 1000.")

    rng = random.Random(seed)
    invalid_count = total_size // 10
    valid_count = total_size - invalid_count

    valid_rows = [
        generate_valid_record(i, rng)
        for i in range(1, valid_count + 1)
    ]
    invalid_rows = []
    duplicate_index = 0

    for i, kind in enumerate(invalid_plan(invalid_count), start=1):
        row = generate_invalid_record(i, kind, rng)
        if kind == "duplicate_request_id":
            row["request_id"] = f"duplicate_{duplicate_index // 2 + 1:03d}"
            duplicate_index += 1
        invalid_rows.append(row)

    rng.shuffle(valid_rows)
    rng.shuffle(invalid_rows)
    return valid_rows, invalid_rows


def write_csv(rows, path):
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(
        description="Generate synthetic AI usage datasets."
    )
    parser.add_argument(
        "--size",
        type=int,
        choices=(10, 100, 1000),
        default=DEFAULT_SIZE,
        help="Total rows across both CSV files.",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    valid_rows, invalid_rows = generate_dataset(args.size, args.seed)

    if len(valid_rows) + len(invalid_rows) != args.size:
        raise RuntimeError("Generated row count does not match requested size.")

    write_csv(valid_rows, VALID_FILE)
    write_csv(invalid_rows, INVALID_FILE)

    print("Generation completed.")
    print(f"Valid rows: {len(valid_rows)} -> {VALID_FILE}")
    print(f"Invalid rows: {len(invalid_rows)} -> {INVALID_FILE}")
    print(f"Total rows: {args.size}; seed: {args.seed}")


if __name__ == "__main__":
    main()
