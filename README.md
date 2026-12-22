# Fuzzy Vendor Entity Matching & Standardization

## Project Overview

This project implements a Python-based fuzzy string matching system to standardize vendor names received from pharmaceutical invoice records.

Vendor names may contain spelling mistakes, abbreviations, different word orders, extra spaces, or legal entity suffixes. The system normalizes these names and uses exact matching and RapidFuzz similarity matching to identify the corresponding master vendor.

Records with a similarity score of 85 or above are automatically matched and stored in PostgreSQL. Records below the threshold are exported to a CSV file for manual review.

## Objectives

- Normalize inconsistent vendor names using Python regular expressions.
- Perform exact matching against standardized master vendor records.
- Apply fuzzy matching using RapidFuzz.
- Use a configurable similarity threshold of 85%.
- Store automatically matched invoice records in PostgreSQL.
- Export unmatched or low-confidence records for manual review.
- Maintain execution logs for monitoring and troubleshooting.

## Project Structure

```text
batch16-fuzzy-entity-matching/
├── config/
│   ├── settings.ini
│   └── settings.example.ini
├── data/
│   └── incoming/
│       ├── master_vendors.csv
│       └── raw_vendor_invoices.csv
├── logs/
├── output/
├── sql/
│   └── create_vendor_match_tables.sql
├── src/
│   └── standardize_vendors.py
├── .gitignore
├── README.md
└── requirements.txt
```

## Technologies Used

- Python
- Pandas
- RapidFuzz
- SQLAlchemy
- PostgreSQL
- Regular Expressions (`re`)
- Python Logging
- Git and GitHub

## Matching Workflow

1. Load configuration parameters from `settings.ini`.
2. Create required output and logging directories.
3. Connect to PostgreSQL and initialize the staging table.
4. Load and validate master vendor and invoice CSV files.
5. Normalize vendor names by handling casing, abbreviations, punctuation, legal suffixes, and whitespace.
6. Perform exact matching using normalized vendor names.
7. Apply fuzzy matching using `fuzz.token_sort_ratio` for records without an exact match.
8. Route records according to the configured similarity threshold.
9. Insert automatic matches into PostgreSQL and export manual-review records to CSV.
10. Log the execution summary.

## Matching Logic

| Matching condition | Action |
|---|---|
| Exact normalized match | Automatic match |
| Fuzzy similarity score ≥ 85 | Automatic match |
| Fuzzy similarity score < 85 | Manual review |

The matching threshold is configurable through `config/settings.ini`.

## Database

Automatically matched records are stored in the PostgreSQL staging table:

`stg_standardized_vendor_invoices`

The database operation clears previous staging records and inserts the latest automatic matches within a transaction.

## Installation and Execution

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure database settings

Create `config/settings.ini` using `config/settings.example.ini` as a reference and provide the appropriate PostgreSQL connection details.

### 3. Execute the script

```bash
python src/standardize_vendors.py
```

## Expected Execution Results

For the supplied sample dataset:

| Result | Count |
|---|---:|
| Total invoices processed | 8 |
| Exact matches | 3 |
| Fuzzy automatic matches | 3 |
| Manual review records | 2 |
| PostgreSQL records inserted | 6 |

The manual-review records are exported to:

`output/manual_review_vendors.csv`

Execution logs are written to:

`logs/fuzzy_matching.log`

## Author

**Shoumya Bharti**