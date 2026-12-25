# YantGuard Phase 1 — Data Engineering Toolkit

## 1. Project Overview

This project provides an independent toolkit for generating and validating synthetic AI usage data for YantGuard Phase 1.

The toolkit contains two main Python programs:

- `generate_data.py` generates synthetic valid and deliberately invalid CSV datasets.
- `validate_data.py` validates both datasets and generates a JSON data quality report.

The generator supports three dataset sizes: 10, 100, and 1,000 total records.

The project is designed for independent research and testing. It does not connect to real AI providers or the production database.

## 2. Objectives

The main objectives of this project are:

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
- Manual testing documentation.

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

The project files are located inside:

`research/data_engineering/`

Current folder structure:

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
    ├── README.md
    └── TEST.md
```

### Main Files

| File | Description |
|---|---|
| `DATA_CONTRACT.md` | Defines the synthetic data fields and validation rules. |
| `generate_data.py` | Generates valid and invalid synthetic records. |
| `validate_data.py` | Checks the CSV datasets and generates the quality report. |
| `README.md` | Explains installation, execution, and usage. |
| `TEST.md` | Documents manual testing cases and results. |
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

- Python 3.9 or newer.
- Visual Studio Code or another code editor.
- Terminal access.

The toolkit uses Python's standard library, including:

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

Run this command:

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

Using the same dataset size and seed should produce identical records in the same order.

### Expected Dataset Counts

The `--size` argument represents the combined number of data rows in both CSV files.

| Total records | Valid records | Invalid records |
|---:|---:|---:|
| 10 | 9 | 1 |
| 100 | 90 | 10 |
| 1,000 | 900 | 100 |

The generator writes the following files:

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

This allows the input files and output report location to be specified explicitly.

### Understanding the Terminal Output

An example of the successful workflow output is:

```text
Valid dataset status: passed
Invalid test dataset status: passed
Total records: 1000
Report saved to: research/data_engineering/reports/quality_report.json
```

The meanings are different:

- **Valid dataset status: passed** means that no validation errors were found in the valid dataset.
- **Invalid test dataset status: passed** means that the validator detected at least one validation error in the deliberately invalid dataset.

It does not mean that the deliberately invalid records themselves are valid.

## 8. How to Read the Quality Report

The quality report is stored in:

`reports/quality_report.json`

Open the file in Visual Studio Code.

The report contains two main sections:

### Summary

The summary includes:

- `total_records_across_files`
- `valid_records`
- `invalid_records`
- `valid_file_status`
- `invalid_file_status`

These fields provide an overview of the validation results.

### Files

The `files` section contains separate information about:

- `valid_dataset`
- `invalid_test_dataset`

Each file result contains:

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

For example, an error message may identify a negative token count or an unknown provider.

### Important Report Interpretation

The report's file statuses indicate whether the expected validation behaviour occurred.

They do not automatically guarantee that every error category or every deliberately invalid row was detected.

The summary counts and individual error details should be compared with the actual CSV files before the report is treated as fully accurate.

## 9. Data Validation Rules

The validator checks the synthetic data according to the following rules.

| Field | Validation rule |
|---|---|
| `request_id` | Required and must be unique within its dataset. |
| `timestamp` | Required ISO 8601 datetime with timezone information. |
| `user_name` | Optional; when present, must match a fictional user. |
| `department_id` | Required and must match a known synthetic department. |
| `provider_id` | Required and must match a known synthetic provider. |
| `model_name` | Required and must be registered under the specified provider. |
| `input_tokens` | Optional when unknown; must be a non-negative integer when present. |
| `output_tokens` | Optional when unknown; must be a non-negative integer when present. |
| `total_tokens` | Must equal input plus output tokens when both components are known. |
| `cost_usd` | Optional when unknown; must be a valid non-negative decimal when present. |
| `status_code` | Must be a documented synthetic status code: 200 or 500. |
| `success` | Required; must be 0 or 1 and consistent with the status code. |
| `latency_ms` | Optional; must be a non-negative integer when present. |
| `error` | Optional synthetic error description. |

### Status Code Mapping

The synthetic dataset uses the following status mapping:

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

The total token count is arithmetically consistent with the two components, so the negative token value is the intended validation error in this example.

## 11. Testing Instructions

Automated testing uses Python's built-in `unittest` framework.

Run the tests from the YantGuard repository root.

### Run All Automated Tests

```bash
python3 -m unittest discover -s research/data_engineering/tests -v
```

### Generator Tests

The file `tests/test_generator.py` contains seven automated tests:

1. Generate 10 records.
2. Generate 100 records.
3. Generate 1,000 records.
4. Check reproducibility using the same seed.
5. Check that generated records have 14 fields.
6. Check uniqueness of valid request IDs.
7. Check that unsupported dataset sizes are rejected.

### Validation Tests

The file `tests/test_validation.py` contains seven automated tests:

1. Confirm that valid generated records pass.
2. Confirm that deliberately invalid records are detected.
3. Detect duplicate request IDs.
4. Reject negative token counts.
5. Accept zero costs.
6. Detect multiple errors in one record.
7. Confirm that the quality report includes both datasets.

### Manual Testing

Additional manual tests are documented in:

`TEST.md`

The manual test plan covers missing values, incorrect totals, unknown costs, malformed CSV records, empty datasets, report accuracy, original dataset preservation, and incorrectly accepted or rejected records.

Manual tests must be executed separately. Their actual results should be recorded only after execution.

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
Ran 14 tests in 0.015s

OK
```

**Automated test summary:**

| Result | Count |
|---|---:|
| Total automated tests | 14 |
| Passed | 14 |
| Failed | 0 |
| Errors | 0 |

The seven generator tests passed:

- `test_all_records_have_14_fields`
- `test_generate_1000_records`
- `test_generate_100_records`
- `test_generate_10_records`
- `test_invalid_size_is_rejected`
- `test_reproducibility_with_same_seed`
- `test_valid_request_ids_are_unique`

The seven validation tests passed:

- `test_duplicate_request_id_is_detected`
- `test_invalid_dataset_is_detected`
- `test_multiple_errors_in_one_record`
- `test_negative_tokens_are_rejected`
- `test_report_contains_both_datasets`
- `test_valid_dataset_passes`
- `test_zero_cost_is_accepted`

### Testing Conclusion

The normal generation and validation workflow completed successfully.

All 14 automated test cases passed with no failures or execution errors.

However, additional manual testing is still required to verify the remaining edge cases and the full accuracy of the JSON report.

## 13. Known Limitations

The current toolkit has some limitations that require further testing or improvement.

1. Automated tests do not yet cover every rule in the data contract.
2. Empty datasets are not explicitly rejected by the current validator.
3. Malformed CSV rows with extra or missing values are not fully handled.
4. Duplicate detection reports later repeated occurrences, but does not necessarily mark the first record in a duplicate pair as invalid.
5. The JSON summary counts should be checked against the actual CSV rows, particularly when duplicate identifiers are present.
6. The invalid dataset validation status currently confirms that at least one error was detected. It does not confirm that every deliberately invalid record was detected.
7. The validator checks duplicate request IDs separately within each CSV file rather than across both datasets.
8. The small dataset modes do not include every invalid-data category. The 1,000-record mode includes all ten planned invalid categories.

These limitations should be considered during testing and independent review.

## 14. Future Improvements

Possible improvements for a later development phase include:

- Add more automated tests for missing values and incorrect total tokens.
- Improve malformed CSV detection.
- Reject empty datasets when records are expected.
- Improve duplicate ID handling and reporting.
- Improve JSON report accuracy.
- Add automated checks to compare expected and detected invalid record categories.
- Expand test coverage for unknown costs and failed requests.
- Add a clearer validation summary for team members.
- Improve documentation based on independent reviewer feedback.

These are future improvements and are not claimed as completed features.

## 15. Project Restrictions

The following restrictions apply to this Phase 1 project:

- Work only on branch `nior`.
- Create and modify files only inside `research/data_engineering/`.
- Do not modify the main YantGuard application.
- Do not modify production database code or schema.
- Do not modify existing YantGuard tests.
- Do not use real AI provider credentials.
- Do not use production records.
- Do not connect to operational databases.
- Submit work for independent review before merging.

## 16. Independent Review and Handover

Before submission, confirm:

- [ ] Data contract has been approved.
- [ ] Generator works with all supported dataset sizes.
- [ ] Reproducibility has been verified.
- [ ] Validator detects deliberately invalid records.
- [ ] JSON report has been reviewed.
- [ ] Automated tests have been executed.
- [ ] Manual test results have been documented.
- [ ] Another team member can follow the README and run the toolkit.
- [ ] The assignee can explain how the generator and validator work.
- [ ] Independent review has been requested.
