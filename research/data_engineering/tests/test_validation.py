import csv
import sys
import tempfile
import unittest
from pathlib import Path

# Add the project folder to the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generate_data
import validate_data


class TestDataValidation(unittest.TestCase):

    def write_test_csv(self, path, records):
        """Write records to a temporary CSV."""

        with path.open("w", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(
                csv_file,
                fieldnames=generate_data.FIELDS,
            )
            writer.writeheader()
            writer.writerows(records)

    def test_valid_dataset_passes(self):
        """Valid records should pass validation."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "valid.csv"

            valid_rows, _ = generate_data.generate_dataset(100, seed=42)
            self.write_test_csv(path, valid_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["rows_with_errors"], 0)

    def test_invalid_dataset_is_detected(self):
        """Deliberately invalid records should be detected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "invalid.csv"

            _, invalid_rows = generate_data.generate_dataset(100, seed=42)
            self.write_test_csv(path, invalid_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=False,
            )

            self.assertEqual(result["status"], "passed")
            self.assertGreater(result["rows_with_errors"], 0)

    def test_duplicate_request_id_is_detected(self):
        """Duplicate request IDs should be rejected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "duplicate.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)

            # Add a duplicate record.
            test_rows = valid_rows + [valid_rows[0].copy()]
            self.write_test_csv(path, test_rows)

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertIn(
                "Duplicate request_id",
                str(result["record_errors"]),
            )

    def test_negative_tokens_are_rejected(self):
        """Negative token counts should be rejected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "negative_tokens.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)
            record = valid_rows[0].copy()

            # Introduce a negative token count.
            record["input_tokens"] = "-100"
            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertIn(
                "input_tokens cannot be negative",
                str(result["record_errors"]),
            )

    def test_zero_cost_is_accepted(self):
        """A confirmed zero cost should be accepted."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "zero_cost.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)
            record = valid_rows[0].copy()

            record["cost_usd"] = "0.00000000"
            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["rows_with_errors"], 0)

    def test_unknown_cost_is_accepted(self):
        """An empty cost should be treated as unknown."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "unknown_cost.csv"

            valid_rows, _ = generate_data.generate_dataset(100, seed=42)
            record = valid_rows[0].copy()

            # Empty cost represents an unknown value.
            record["cost_usd"] = ""
            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["rows_with_errors"], 0)

    def test_multiple_errors_in_one_record(self):
        """Multiple errors in one record should be detected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "multiple_errors.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)
            record = valid_rows[0].copy()

            # Introduce two validation errors.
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
        """The report should contain both dataset results."""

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
            self.assertIn("valid_dataset", report["files"])
            self.assertIn("invalid_test_dataset", report["files"])

    def test_incorrect_total_tokens_are_rejected(self):
        """An incorrect total token count should be rejected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "incorrect_total.csv"

            valid_rows, _ = generate_data.generate_dataset(100, seed=42)

            # Select a record with known token counts.
            record = next(
                row.copy()
                for row in valid_rows
                if row["input_tokens"] != ""
                and row["output_tokens"] != ""
            )

            # Make the total incorrect.
            record["total_tokens"] = str(
                int(record["input_tokens"])
                + int(record["output_tokens"])
                + 1
            )

            self.write_test_csv(path, [record])

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertIn(
                "total_tokens must equal",
                str(result["record_errors"]),
            )

    def test_extra_csv_value_is_rejected(self):
        """A CSV row with extra values should be rejected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "extra_value.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)
            record = valid_rows[0]

            # Add one unexpected CSV value.
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(generate_data.FIELDS)
                writer.writerow(
                    [record[field] for field in generate_data.FIELDS]
                    + ["unexpected_extra_value"]
                )

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertIn(
                "CSV row contains extra values",
                str(result["record_errors"]),
            )

    def test_missing_csv_value_is_rejected(self):
        """A CSV row with missing values should be rejected."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing_value.csv"

            valid_rows, _ = generate_data.generate_dataset(10, seed=42)
            record = valid_rows[0]

            # Remove the final column value.
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(generate_data.FIELDS)
                writer.writerow(
                    [record[field] for field in generate_data.FIELDS[:-1]]
                )

            result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            self.assertEqual(result["status"], "failed")
            self.assertIn(
                "CSV row has fewer values",
                str(result["record_errors"]),
            )

    def test_empty_dataset_is_rejected(self):
        """An empty CSV dataset should not pass validation."""

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "empty.csv"

            # Create a CSV containing headers but no records.
            self.write_test_csv(path, [])

            # Check the empty file as a valid dataset.
            valid_result = validate_data.validate_file(
                path,
                expected_valid=True,
            )

            # Check the same empty file as an invalid test dataset.
            invalid_result = validate_data.validate_file(
                path,
                expected_valid=False,
            )

            # Neither empty dataset should be accepted.
            self.assertEqual(valid_result["status"], "failed")
            self.assertEqual(invalid_result["status"], "failed")


if __name__ == "__main__":
    unittest.main()
