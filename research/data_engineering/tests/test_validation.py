import csv
import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generate_data
import validate_data


class ValidationTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def valid_record(self, request_id="req_test_001"):
        return {
            "request_id": request_id,
            "timestamp": "2026-12-24T10:30:00Z",
            "user_name": "synthetic_user_001",
            "department_id": "dept_001",
            "provider_id": "provider_001",
            "model_name": "model-alpha",
            "input_tokens": "100",
            "output_tokens": "50",
            "total_tokens": "150",
            "cost_usd": "0.00060000",
            "status_code": "200",
            "success": "1",
            "latency_ms": "240",
            "error": "",
        }

    def write_csv(self, path, rows):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=validate_data.FIELDS,
            )
            writer.writeheader()
            writer.writerows(rows)

        return path

    def test_generated_valid_dataset_passes(self):
        valid_rows, _ = generate_data.generate_dataset(
            100,
            seed=42,
        )

        path = self.write_csv(
            self.folder / "valid.csv",
            valid_rows,
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["invalid_records"], 0)

    def test_invalid_dataset_is_detected(self):
        _, invalid_rows = generate_data.generate_dataset(
            100,
            seed=42,
        )

        path = self.write_csv(
            self.folder / "invalid.csv",
            invalid_rows,
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertEqual(result["status"], "passed")
        self.assertGreater(result["invalid_records"], 0)

    def test_duplicate_request_id_is_detected(self):
        rows = [
            self.valid_record("req_duplicate"),
            self.valid_record("req_duplicate"),
        ]

        path = self.write_csv(
            self.folder / "duplicates.csv",
            rows,
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertEqual(result["invalid_records"], 2)

        self.assertTrue(
            all(
                "Duplicate request_id: req_duplicate." in item["errors"]
                for item in result["record_errors"]
            )
        )

    def test_duplicate_request_id_across_both_files_is_detected(self):
        valid_path = self.write_csv(
            self.folder / "valid.csv",
            [self.valid_record("req_shared")],
        )

        invalid_row = self.valid_record("req_shared")
        invalid_row["input_tokens"] = "-1"

        invalid_path = self.write_csv(
            self.folder / "invalid.csv",
            [invalid_row],
        )

        report = validate_data.build_report(
            valid_path,
            invalid_path,
        )

        self.assertEqual(
            report["summary"]["duplicate_request_ids_across_files"],
            ["req_shared"],
        )

        valid_record = report["files"]["valid_dataset"]["record_results"][0]

        invalid_record = report["files"]["invalid_test_dataset"]["record_results"][0]

        self.assertIn(
            "Duplicate request_id: req_shared.",
            valid_record["errors"],
        )

        self.assertIn(
            "Duplicate request_id: req_shared.",
            invalid_record["errors"],
        )

    def test_negative_tokens_are_rejected(self):
        row = self.valid_record()
        row["input_tokens"] = "-10"
        row["total_tokens"] = "40"

        path = self.write_csv(
            self.folder / "negative.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertTrue(
            any(
                "input_tokens cannot be negative." in error
                for error in result["record_errors"][0]["errors"]
            )
        )

    def test_malformed_token_counts_are_rejected(self):
        rows = [
            self.valid_record("req_bad_text"),
            self.valid_record("req_bad_decimal"),
        ]

        rows[0]["input_tokens"] = "abc"
        rows[1]["output_tokens"] = "2.5"

        path = self.write_csv(
            self.folder / "malformed.csv",
            rows,
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertEqual(result["invalid_records"], 2)

        all_errors = [
            error
            for item in result["record_errors"]
            for error in item["errors"]
        ]

        self.assertEqual(
            sum(
                "must be an integer when present" in error
                for error in all_errors
            ),
            2,
        )

    def test_missing_token_usage_is_warning_not_invalid(self):
        row = self.valid_record()
        row["input_tokens"] = ""
        row["output_tokens"] = "50"
        row["total_tokens"] = ""

        path = self.write_csv(
            self.folder / "missing_tokens.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["invalid_records"], 0)
        self.assertEqual(result["warning_records"], 1)

        self.assertEqual(
            result["record_results"][0]["classification"],
            "warning",
        )

    def test_missing_total_tokens_is_warning_not_invalid(self):
        row = self.valid_record()
        row["total_tokens"] = ""

        path = self.write_csv(
            self.folder / "missing_total.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["invalid_records"], 0)
        self.assertEqual(result["warning_records"], 1)

        self.assertEqual(
            result["record_results"][0]["classification"],
            "warning",
        )

    def test_warning_valid_invalid_classification(self):
        valid = self.valid_record("req_class_valid")

        warning = self.valid_record("req_class_warning")
        warning["cost_usd"] = ""

        invalid = self.valid_record("req_class_invalid")
        invalid["input_tokens"] = "-5"

        path = self.write_csv(
            self.folder / "classification.csv",
            [valid, warning, invalid],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        classifications = [
            item["classification"]
            for item in result["record_results"]
        ]

        self.assertEqual(
            classifications,
            ["valid", "warning", "invalid"],
        )

    def test_incorrect_total_tokens_are_rejected(self):
        row = self.valid_record()
        row["total_tokens"] = "149"

        path = self.write_csv(
            self.folder / "wrong_total.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertTrue(
            any(
                "total_tokens must equal" in error
                for error in result["record_errors"][0]["errors"]
            )
        )

    def test_invalid_cost_is_rejected(self):
        rows = [
            self.valid_record("req_negative_cost"),
            self.valid_record("req_bad_cost"),
        ]

        rows[0]["cost_usd"] = "-0.01"
        rows[1]["cost_usd"] = "not-a-number"

        path = self.write_csv(
            self.folder / "bad_costs.csv",
            rows,
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertEqual(result["invalid_records"], 2)

    def test_unknown_cost_is_accepted(self):
        row = self.valid_record()
        row["cost_usd"] = ""

        path = self.write_csv(
            self.folder / "unknown_cost.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["invalid_records"], 0)
        self.assertEqual(result["warning_records"], 1)

    def test_zero_cost_is_accepted(self):
        row = self.valid_record()
        row["cost_usd"] = "0.00"

        path = self.write_csv(
            self.folder / "zero_cost.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["invalid_records"], 0)
        self.assertEqual(result["warning_records"], 0)

    def test_missing_csv_value_is_rejected(self):
        path = self.folder / "short_row.csv"

        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(validate_data.FIELDS)

            row = list(self.valid_record().values())
            writer.writerow(row[:-1])

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertEqual(result["invalid_records"], 1)

        self.assertTrue(
            any(
                "fewer values than expected" in error
                for error in result["record_errors"][0]["errors"]
            )
        )

    def test_extra_csv_value_is_rejected(self):
        path = self.folder / "extra_value.csv"

        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(validate_data.FIELDS)

            writer.writerow(
                list(self.valid_record().values()) + ["unexpected"]
            )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertTrue(
            any(
                "extra values" in error
                for error in result["record_errors"][0]["errors"]
            )
        )

    def test_empty_dataset_is_rejected(self):
        path = self.folder / "empty.csv"

        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(validate_data.FIELDS)

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["file_errors"])

    def test_multiple_errors_in_one_record(self):
        row = self.valid_record()

        row["request_id"] = ""
        row["timestamp"] = "bad timestamp"
        row["input_tokens"] = "-1"
        row["cost_usd"] = "-2"

        path = self.write_csv(
            self.folder / "multiple_errors.csv",
            [row],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=False,
        )

        self.assertGreaterEqual(
            len(result["record_errors"][0]["errors"]),
            4,
        )

    def test_valid_dataset_passes(self):
        path = self.write_csv(
            self.folder / "valid.csv",
            [self.valid_record()],
        )

        result = validate_data.validate_file(
            path,
            expected_valid=True,
        )

        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["valid_records"], 1)

    def test_report_contains_both_datasets(self):
        valid_path = self.write_csv(
            self.folder / "valid.csv",
            [self.valid_record("req_valid")],
        )

        invalid = self.valid_record("req_invalid")
        invalid["input_tokens"] = "-3"

        invalid_path = self.write_csv(
            self.folder / "invalid.csv",
            [invalid],
        )

        report = validate_data.build_report(
            valid_path,
            invalid_path,
        )

        self.assertIn("valid_dataset", report["files"])
        self.assertIn("invalid_test_dataset", report["files"])
        self.assertIn("warning_records", report["summary"])

        self.assertEqual(
            report["summary"]["total_records_across_files"],
            2,
        )

    def test_original_dataset_is_not_modified(self):
        path = self.write_csv(
            self.folder / "original.csv",
            [self.valid_record()],
        )

        before = path.read_bytes()

        validate_data.validate_file(
            path,
            expected_valid=True,
        )

        after = path.read_bytes()

        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
