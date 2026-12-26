
import sys
import unittest
from pathlib import Path

# Allow this test file to import generate_data.py
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import generate_data


class TestDataGenerator(unittest.TestCase):

    def test_generate_10_records(self):
        """Check generation of a 10-row dataset."""

        valid_rows, invalid_rows = generate_data.generate_dataset(
            10,
            seed=42,
        )

        self.assertEqual(len(valid_rows), 9)
        self.assertEqual(len(invalid_rows), 1)
        self.assertEqual(len(valid_rows) + len(invalid_rows), 10)

    def test_generate_100_records(self):
        """Check generation of a 100-row dataset."""

        valid_rows, invalid_rows = generate_data.generate_dataset(
            100,
            seed=42,
        )

        self.assertEqual(len(valid_rows), 90)
        self.assertEqual(len(invalid_rows), 10)
        self.assertEqual(len(valid_rows) + len(invalid_rows), 100)

    def test_generate_1000_records(self):
        """Check generation of a 1,000-row dataset."""

        valid_rows, invalid_rows = generate_data.generate_dataset(
            1000,
            seed=42,
        )

        self.assertEqual(len(valid_rows), 900)
        self.assertEqual(len(invalid_rows), 100)
        self.assertEqual(len(valid_rows) + len(invalid_rows), 1000)

    def test_reproducibility_with_same_seed(self):
        """Check that the same seed produces identical records."""

        first_run = generate_data.generate_dataset(
            100,
            seed=42,
        )

        second_run = generate_data.generate_dataset(
            100,
            seed=42,
        )

        self.assertEqual(first_run, second_run)

    def test_all_records_have_14_fields(self):
        """Check that generated records follow the approved data contract."""

        valid_rows, invalid_rows = generate_data.generate_dataset(
            100,
            seed=42,
        )

        for record in valid_rows + invalid_rows:
            self.assertEqual(
                set(record.keys()),
                set(generate_data.FIELDS),
            )

    def test_valid_request_ids_are_unique(self):
        """Check that valid records have unique request IDs."""

        valid_rows, _ = generate_data.generate_dataset(
            1000,
            seed=42,
        )

        request_ids = [
            record["request_id"]
            for record in valid_rows
        ]

        self.assertEqual(
            len(request_ids),
            len(set(request_ids)),
        )

    def test_invalid_size_is_rejected(self):
        """Check that unsupported dataset sizes raise an error."""

        with self.assertRaises(ValueError):
            generate_data.generate_dataset(
                500,
                seed=42,
            )


if __name__ == "__main__":
    unittest.main()
