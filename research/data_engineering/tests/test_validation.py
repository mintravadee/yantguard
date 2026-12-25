import csv
import sys
import tempfile
import unittest
from pathlib import Path

# Allow this test file to import project modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generate_data
import validate_data


class TestDataValidation(unittest.TestCase):

    def write_test_csv(self, path, records):
        """Write temporary test records to a CSV file."""

        with path.open(
            "w",
            newline="",
            encoding="utf-8",
        ) as csv_file:

            writer = csv.DictWriter(
                csv_file,
                fieldnames=generate_data.FIELDS,
            )

            writer.writeheader()
            writer.writerows(records)

    def test_valid_dataset_passes(self):
        """Valid generated records should pass validation."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "valid.csv"

            valid_rows, _ = generate_data.generate_dataset(
                100,
                seed=42,
            )

            self.write_test_csv(path, valid_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["rows_with_errors"], 0)

    def test_invalid_dataset_is_detected(self):
        """Deliberately invalid generated records should be detected."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "invalid.csv"

            _, invalid_rows = generate_data.generate_dataset(
                100,
                seed=42,
            )

            self.write_test_csv(path, invalid_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=False,
            )

            self.assertEqual(result["status"], "passed")
            self.assertGreater(result["rows_with_errors"], 0)

    def test_duplicate_request_id_is_detected(self):
        """The validator should detect duplicate request IDs."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "duplicate.csv"

            valid_rows, _ = generate_data.generate_dataset(
                10,
                seed=42,
            )

            duplicate_record = valid_rows[0].copy()
            test_rows = valid_rows + [duplicate_record]

            self.write_test_csv(path, test_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")

            error_text = str(result["record_errors"])

            self.assertIn("Duplicate request_id", error_text)

    def test_negative_tokens_are_rejected(self):
        """Negative token counts should be reported as errors."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "negative_tokens.csv"

            valid_rows, _ = generate_data.generate_dataset(
                10,
                seed=42,
            )

            record = valid_rows[0].copy()
            record["input_tokens"] = "-100"

            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")

            error_text = str(result["record_errors"])

            self.assertIn("input_tokens cannot be negative", error_text)

    def test_zero_cost_is_accepted(self):
        """A confirmed zero cost should be accepted."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "zero_cost.csv"

            valid_rows, _ = generate_data.generate_dataset(
                10,
                seed=42,
            )

            record = valid_rows[0].copy()
            record["cost_usd"] = "0.00000000"

            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["rows_with_errors"], 0)

    def test_multiple_errors_in_one_record(self):
        """The validator should report multiple errors for one row."""

        with tempfile.TemporaryDirectory() as temp_dir:

            path = Path(temp_dir) / "multiple_errors.csv"

            valid_rows, _ = generate_data.generate_dataset(
                10,
                seed=42,
            )

            record = valid_rows[0].copy()
            record["input_tokens"] = "-100"
            record["provider_id"] = "provider_unknown"

            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["rows_with_errors"], 1)

            errors = result["record_errors"][0]["errors"]

            self.assertGreaterEqual(len(errors), 2)

    def test_report_contains_both_datasets(self):
        """The JSON report should cover both CSV datasets."""

        with tempfile.TemporaryDirectory() as temp_dir:

            folder = Path(temp_dir)

            valid_rows, invalid_rows = generate_data.generate_dataset(
                10,
                seed=42,
            )

            valid_path = folder / "valid.csv"
            invalid_path = folder / "invalid.csv"

            self.write_test_csv(valid_path, valid_rows)
            self.write_test_csv(invalid_path, invalid_rows)

            report = validate_data.build_report(
                valid_path,
                invalid_path,
            )

            self.assertEqual(
                report["summary"]["total_records_across_files"],
                10,
            )

            self.assertIn(
                "valid_dataset",
                report["files"],
            )

            self.assertIn(
                "invalid_test_dataset",
                report["files"],
            )


if __name__ == "__main__":
    unittest.main()
