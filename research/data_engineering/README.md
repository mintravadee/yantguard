# YantGuard Phase 1 — Data Engineering Toolkit

## 1. Project Overview

This project provides an independent Data Engineering toolkit for YantGuard Phase 1.

It generates and validates synthetic AI usage data to support data quality research and testing.

The toolkit contains two main Python programs:

- `generate_data.py` generates synthetic valid and deliberately invalid CSV datasets.
- `validate_data.py` validates both datasets and generates a JSON data quality report.

The generator supports three dataset sizes: 10, 100, and 1,000 total records.

This project is designed for independent research and testing. It does not connect to real AI providers or the production database.

## 2. Objectives

The main objectives are:

1. Define a synthetic data contract for AI usage records.
2. Generate realistic but fictional AI usage datasets.
3. Support different dataset sizes for testing.
4. Produce separate valid and invalid datasets.
5. Validate data structure, data types, and consistency.
6. Identify deliberately introduced data quality problems.
7. Generate a JSON report containing validation results.
8. Provide automated tests for the generator and validator.
9. Document installation, execution, and testing procedures.
10. Prepare the toolkit for independent team review.

## 3. Scope and Limitations

### Scope

This project includes:

- A synthetic AI usage data contract.
- A Python data generator.
- A Python data quality validator.
- A valid synthetic CSV dataset.
- A deliberately invalid CSV test dataset.
- A JSON data quality report.
- Automated generator and validation tests.
- Testing instructions and results documented in this README.

### Limitations and Restrictions

The toolkit:

- Uses fictional users, departments, providers, and model identifiers.
- Does not call real AI providers.
- Does not use real API keys or credentials.
- Does not use production employee information or usage records.
- Does not connect to the operational database.
- Does not modify the production database schema.
- Does not modify the main YantGuard application.
- Does not modify existing YantGuard application tests.

The synthetic data is intended for testing only. It must not be treated as actual production usage data.

## 4. Folder Structure

All project files are located inside:

`research/data_engineering/`

Project structure:

```text
research/
└── data_engineering/
    ├── datasets/
    │   ├── invalid_requests.csv
    │   └── synthetic_requests.csv
    ├── reports/
    │   └── quality_report.json
    ├── tests/
    │   ├── test_generator.py
    │   └── test_validation.py
    ├── DATA_CONTRACT.md
    ├── generate_data.py
    ├── validate_data.py
    └── README.md
```

### Main Files

| File | Description |
|---|---|
| `DATA_CONTRACT.md` | Defines the synthetic data fields and validation rules. |
| `generate_data.py` | Generates valid and invalid synthetic records. |
| `validate_data.py` | Checks the CSV datasets and generates the quality report. |
| `README.md` | Explains project setup, execution, testing, and results. |
| `test_generator.py` | Contains automated generator tests. |
| `test_validation.py` | Contains automated validator tests. |

### Output Files

| File | Description |
|---|---|
| `synthetic_requests.csv` | Contains valid synthetic records. |
| `invalid_requests.csv` | Contains deliberately invalid test records. |
| `quality_report.json` | Contains validation results for both datasets. |

## 5. Python Requirements

The project requires:

- Python 3.
- Visual Studio Code or another code editor.
- Terminal access.

The toolkit uses Python standard libraries, including:

- `csv`
- `json`
- `argparse`
- `random`
- `datetime`
- `decimal`
- `pathlib`
- `unittest`

No third-party Python packages are required.

### Check Python Installation

Run:

```bash
python3 --version
```

The project does not require a separate package installation step.

Run all project commands from the YantGuard repository root directory.

## 6. How to Generate Synthetic Data

The generator creates two separate CSV files:

1. A valid dataset.
2. A deliberately invalid dataset.

### Generate the Default Dataset

```bash
python3 research/data_engineering/generate_data.py
```

The default dataset size is 1,000 total records.

### Generate 10 Records

```bash
python3 research/data_engineering/generate_data.py --size 10
```

### Generate 100 Records

```bash
python3 research/data_engineering/generate_data.py --size 100
```

### Generate 1,000 Records

```bash
python3 research/data_engineering/generate_data.py --size 1000
```

### Reproducibility

The generator supports a random seed.

Example:

```bash
python3 research/data_engineering/generate_data.py --size 1000 --seed 42
```

Using the same dataset size and seed with the same generator code produces reproducible records.

### Expected Dataset Counts

The `--size` argument represents the combined number of data rows in both CSV files.

| Total records | Valid records | Invalid records |
|---:|---:|---:|
| 10 | 9 | 1 |
| 100 | 90 | 10 |
| 1,000 | 900 | 100 |

The generator writes:

**`datasets/synthetic_requests.csv`**

Contains valid synthetic request records.

**`datasets/invalid_requests.csv`**

Contains deliberately invalid records for testing the validator.

Both files follow the 14-field synthetic data structure.

**Important:** Running the generator overwrites both existing dataset CSV files. Back up previous datasets before generating new data when they need to be preserved.

### Generated Record Fields

The datasets contain these 14 fields:

1. `request_id`
2. `timestamp`
3. `user_name`
4. `department_id`
5. `provider_id`
6. `model_name`
7. `input_tokens`
8. `output_tokens`
9. `total_tokens`
10. `cost_usd`
11. `status_code`
12. `success`
13. `latency_ms`
14. `error`

Empty CSV cells represent null or unavailable values where permitted by the data contract.

## 7. How to Validate the Dataset

Run the validator:

```bash
python3 research/data_engineering/validate_data.py
```

The validator reads:

- `datasets/synthetic_requests.csv`
- `datasets/invalid_requests.csv`

It checks the records against the synthetic data contract.

After validation, it creates:

`reports/quality_report.json`

### Custom Input and Report Paths

The validator supports custom file paths.

Example:

```bash
python3 research/data_engineering/validate_data.py \
  --valid-file research/data_engineering/datasets/synthetic_requests.csv \
  --invalid-file research/data_engineering/datasets/invalid_requests.csv \
  --report research/data_engineering/reports/quality_report.json
```

This allows the input files and report output location to be specified explicitly.

### Understanding the Terminal Output

An example of the successful workflow output is:

```text
Valid dataset status: passed
Invalid test dataset status: passed
Total records: 1000
Report saved to: research/data_engineering/reports/quality_report.json
```

The meanings are different:

- **Valid dataset status: passed** means no validation errors were found in the valid dataset.
- **Invalid test dataset status: passed** means the validator detected validation errors in the deliberately invalid dataset.

It does not mean that the deliberately invalid records themselves are valid.

## 8. How to Read the Quality Report

The quality report is stored in:

`reports/quality_report.json`

Open the file in Visual Studio Code.

The report contains two main sections.

### Summary

The summary provides an overview of both datasets, including:

- `total_records_across_files`
- `valid_records`
- `invalid_records`
- `valid_file_status`
- `invalid_file_status`

### Files

The `files` section contains separate information about:

- `valid_dataset`
- `invalid_test_dataset`

Each file result contains information such as:

- Source file path.
- Expected content type.
- Total records.
- Number of rows with errors.
- Validation status.
- Missing columns.
- Individual record errors.

### Record Error Details

The `record_errors` section identifies problems found during validation.

Each error entry includes:

- `row_number`: The CSV row number.
- `request_id`: The synthetic request identifier, when available.
- `errors`: A list of validation messages.

For example, an error may identify a negative token count or an unknown provider.

### Important Report Interpretation

The report's file statuses indicate whether the expected validation behaviour occurred.

They do not automatically guarantee that every error category or every deliberately invalid row was detected.

The summary counts and individual error details should be compared with the actual CSV files before the report is treated as fully accurate.

The comparison for the current 1,000-record dataset is documented in Section 12.

## 9. Data Validation Rules

The approved synthetic data contract defines the following rules:

| Field | Data validation rule |
|---|---|
| `request_id` | Required and unique across the complete dataset. |
| `timestamp` | Required ISO 8601 datetime with timezone information. |
| `user_name` | Optional; when present, must match a fictional user. |
| `department_id` | Required and must match a known synthetic department. |
| `provider_id` | Required and must match a known synthetic provider. |
| `model_name` | Required and must be registered under the specified provider. |
| `input_tokens` | Optional when unknown; must be a non-negative integer when present. |
| `output_tokens` | Optional when unknown; must be a non-negative integer when present. |
| `total_tokens` | Must equal input plus output tokens when both components are known. |
| `cost_usd` | Optional when unknown; must be a valid non-negative decimal when present. |
| `status_code` | Required; must be a documented synthetic status code. |
| `success` | Required; must be 0 or 1 and consistent with the status code. |
| `latency_ms` | Optional; must be a non-negative integer when present. |
| `error` | Optional synthetic error description. |

### Status Code Mapping

The synthetic dataset uses the following mapping:

| Status code | Meaning | Success |
|---:|---|---:|
| 200 | Successful request | 1 |
| 500 | Failed request | 0 |

A failed AI request is not automatically invalid data.

The request outcome and data quality result are two different concepts.

### Unknown Values and Zero Values

Unknown values and confirmed zero values must be distinguished.

For example:

- Empty `cost_usd` means cost is unknown or unavailable.
- `cost_usd = 0.00000000` means the confirmed cost is zero.
- Empty token values mean token information is unknown.
- A negative token count is invalid.

Null values must not automatically be converted to zero.

**Implementation note:** The data contract requires request ID uniqueness across the complete dataset. The current validator checks duplicates separately within each CSV file. Checking uniqueness across both files remains an improvement.

## 10. Example Valid and Invalid Records

The following are illustrative synthetic examples, not copied from production data.

### Valid Example

```csv
request_id,timestamp,user_name,department_id,provider_id,model_name,input_tokens,output_tokens,total_tokens,cost_usd,status_code,success,latency_ms,error
req_000001,2026-12-24T10:30:00Z,synthetic_user_001,dept_001,provider_001,model-alpha,100,50,150,0.00060000,200,1,240,
```

Why this example is valid:

- The request ID is present.
- The timestamp includes timezone information.
- The user and department mapping is valid.
- The provider and model combination is registered.
- The input and output token counts are non-negative.
- The total token count equals 100 plus 50.
- The cost is non-negative.
- The status code and success value are consistent.

### Invalid Example

```csv
request_id,timestamp,user_name,department_id,provider_id,model_name,input_tokens,output_tokens,total_tokens,cost_usd,status_code,success,latency_ms,error
req_000002,2026-12-24T10:30:00Z,synthetic_user_001,dept_001,provider_001,model-alpha,-100,200,100,0.00000000,200,1,240,
```

Why this example is invalid:

- `input_tokens` is negative.
- Token counts cannot be negative under the synthetic data contract.

The total token count is arithmetically consistent with the two components, so the negative token value is the intended validation error.

## 11. Testing Instructions

Automated testing uses Python's built-in `unittest` framework.

Run all tests from the YantGuard repository root.

### Run All Automated Tests

```bash
python3 -m unittest discover -s research/data_engineering/tests -v
```

### Generator Tests

The file `tests/test_generator.py` contains seven automated tests:

1. `test_all_records_have_14_fields` — Checks that generated records follow the 14-field data contract.
2. `test_generate_1000_records` — Checks generation of a 1,000-row dataset.
3. `test_generate_100_records` — Checks generation of a 100-row dataset.
4. `test_generate_10_records` — Checks generation of a 10-row dataset.
5. `test_invalid_size_is_rejected` — Checks that unsupported dataset sizes raise an error.
6. `test_reproducibility_with_same_seed` — Checks that the same seed produces identical records.
7. `test_valid_request_ids_are_unique` — Checks that valid records have unique request IDs.

### Validation Tests

The file `tests/test_validation.py` contains twelve automated tests:

1. `test_duplicate_request_id_is_detected` — Checks duplicate request ID detection.
2. `test_empty_dataset_is_rejected` — Checks that an empty CSV dataset does not pass validation.
3. `test_extra_csv_value_is_rejected` — Checks that extra values in a CSV row are rejected.
4. `test_incorrect_total_tokens_are_rejected` — Checks incorrect total token calculations.
5. `test_invalid_dataset_is_detected` — Checks detection of deliberately invalid records.
6. `test_missing_csv_value_is_rejected` — Checks that rows with missing CSV values are rejected.
7. `test_multiple_errors_in_one_record` — Checks whether multiple errors in one record are detected.
8. `test_negative_tokens_are_rejected` — Checks that negative token counts are rejected.
9. `test_report_contains_both_datasets` — Checks that the quality report contains results for both datasets.
10. `test_unknown_cost_is_accepted` — Checks that an empty cost is treated as unknown.
11. `test_valid_dataset_passes` — Checks that valid records pass validation.
12. `test_zero_cost_is_accepted` — Checks that a confirmed zero cost is accepted.

### Manual Verification Checklist

The following areas require additional verification. Record results here after performing each check.

| Test area | What to verify | Current status |
|---|---|---|
| JSON report accuracy | Compare summary counts and error details with actual CSV records for the current 1,000-record run. | Completed for current run |
| Original dataset preservation | Compare file checksums before and after validation. | Completed |
| Failed requests | Confirm a failed request with otherwise valid fields is accepted. | Needs additional testing |
| Incorrect status combinations | Confirm inconsistent `status_code` and `success` values are rejected. | Needs additional testing |
| Output path safety | Confirm generated files cannot be written outside the permitted project directory. | Code review finding |
| Partial unknown token usage | Check a record where only one token count is unknown. | Code review finding |
| Cross-file duplicate detection | Check whether the same request ID appearing in both CSV files is detected. | Improvement needed |

## 12. Actual Testing Results

### Dataset Generation

The generator was executed using:

```bash
python3 research/data_engineering/generate_data.py --size 1000
```

The actual Terminal output confirmed:

```text
Generation completed.
Valid rows: 900
Invalid rows: 100
Total rows: 1000; seed: 42
```

**Result:** Generation completed successfully.

Automated generator tests also confirmed that sizes 10, 100, and 1,000 are supported.

### Dataset Validation

The validator was executed using:

```bash
python3 research/data_engineering/validate_data.py
```

The actual Terminal output confirmed:

```text
Valid dataset status: passed
Invalid test dataset status: passed
Total records: 1000
Report saved to: research/data_engineering/reports/quality_report.json
```

**Result:** Both dataset validation checks completed and the JSON report was created.

### Automated Testing

The automated test suite was executed using:

```bash
python3 -m unittest discover -s research/data_engineering/tests -v
```

The actual Terminal output confirmed:

```text
Ran 19 tests in 0.019s

OK
```

**Automated test summary:**

| Result | Count |
|---|---:|
| Total automated tests | 19 |
| Passed | 19 |
| Failed | 0 |
| Errors | 0 |

All seven generator tests passed:

- `test_all_records_have_14_fields`
- `test_generate_1000_records`
- `test_generate_100_records`
- `test_generate_10_records`
- `test_invalid_size_is_rejected`
- `test_reproducibility_with_same_seed`
- `test_valid_request_ids_are_unique`

All twelve validation tests passed:

- `test_duplicate_request_id_is_detected`
- `test_empty_dataset_is_rejected`
- `test_extra_csv_value_is_rejected`
- `test_incorrect_total_tokens_are_rejected`
- `test_invalid_dataset_is_detected`
- `test_missing_csv_value_is_rejected`
- `test_multiple_errors_in_one_record`
- `test_negative_tokens_are_rejected`
- `test_report_contains_both_datasets`
- `test_unknown_cost_is_accepted`
- `test_valid_dataset_passes`
- `test_zero_cost_is_accepted`

### JSON Report Accuracy Verification

The generated `quality_report.json` was compared with the expected results for the 1,000-record dataset.

**Expected results compared with actual results:**

| Measurement | Expected | Actual |
|---|---:|---:|
| Total records | 1,000 | 1,000 |
| Valid records | 900 | 900 |
| Invalid records | 100 | 100 |
| Valid dataset rows with errors | 0 | 0 |
| Invalid dataset rows with errors | 100 | 100 |
| Duplicate ID occurrences detected | 10 | 10 |

**Invalid data category comparison:**

| Invalid category | Expected records | Detected records |
|---|---:|---:|
| Missing request ID | 10 | 10 |
| Duplicate request ID | 10 | 10 |
| Negative tokens | 10 | 10 |
| Incorrect total tokens | 10 | 10 |
| Negative cost | 10 | 10 |
| Invalid timestamp | 10 | 10 |
| Unknown provider | 10 | 10 |
| Unknown department | 10 | 10 |
| Missing model name | 10 | 10 |
| Invalid status code | 10 | 10 |
| **Total** | **100** | **100** |

Both occurrences of all five duplicate request ID pairs were detected after updating the duplicate-checking logic.

**Result:** The generated JSON report matched the expected record counts and invalid record detections for this 1,000-record run.

### Original Dataset Preservation Verification

The original input CSV files were checked using SHA-256 checksums before and after running `validate_data.py`.

Command used:

```bash
shasum -a 256 research/data_engineering/datasets/synthetic_requests.csv research/data_engineering/datasets/invalid_requests.csv
```

The checksums were identical before and after validation.

| Dataset | SHA-256 checksum |
|---|---|
| `synthetic_requests.csv` | `6c5b28ecb7426b80f84acb6ef4072e4b34f068705b2e5a05b2934ff2004e91f7` |
| `invalid_requests.csv` | `79fc40113bcb05ae2dc7fb2ab55a80a93ebb0423968bbb41dc4f9b2af02fc185` |

The validator also completed successfully and generated the JSON quality report.

**Result:** Original dataset preservation was verified. Neither input CSV file changed during this validation run.

### Testing Conclusion

All 19 automated test cases passed with no failures or execution errors.

The 1,000-record quality report matched the expected record counts and invalid record detections.

Original dataset preservation was also verified using SHA-256 checksums before and after validation.

Further checks, including cross-file duplicate detection and failed-request/status combinations, remain separate verification and improvement activities.

## 13. Known Limitations

The current toolkit has some limitations that require further testing or improvement.

### Generator Code Review Findings

The review of `generate_data.py` identified:

1. **Output path safety:** The `write_csv(rows, path)` function accepts an arbitrary path. Although the normal command uses the intended dataset paths, the function does not independently prevent writing outside the permitted project directory.
2. **Partial unknown token usage:** The generator creates records where all token usage fields are unknown, but it does not deliberately generate a case where only one of `input_tokens` or `output_tokens` is unknown.
3. **Documentation:** Short docstrings and type hints could improve maintainability.

These are review findings. They have not yet been implemented or retested.

### Remaining Verification Areas

1. Failed requests and incorrect status combinations need additional tests.
2. The validator currently checks duplicate request IDs separately within each CSV file rather than across both datasets.
3. The small dataset modes do not include every invalid-data category. The 1,000-record mode includes all ten planned invalid categories.
4. The invalid dataset validation status confirms that at least one error was detected. It does not by itself confirm that every deliberately invalid record was detected. The actual 1,000-record comparison is documented in Section 12.

These limitations should be considered during testing and independent review.

## 14. Future Improvements

Possible improvements for a later development phase include:

- Restrict output-writing functions to approved project paths.
- Add a reproducible partial-unknown-token scenario.
- Improve duplicate ID handling and reporting across both datasets.
- Add a test for duplicate request IDs across both CSV files.
- Add more tests for failed requests and inconsistent status combinations.
- Add automated checks to compare expected and detected invalid record categories.
- Improve documentation based on independent reviewer feedback.

These are future improvements and are not claimed as completed features.