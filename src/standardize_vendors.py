
#########################################################################
#
# Script name: standardize_vendors.py
#
# Objective:
# To standardize inconsistent pharmaceutical vendor names using
# regex-based normalization and RapidFuzz matching, automatically
# identify approved vendors, store high-confidence matches in
# PostgreSQL, and export low-confidence matches for manual review.
#
# Created By: Shoumya Bharti
#
# Created Date: 22/12/2026
#
# Modified Date:
#
# Comment:
# Reads approved vendor details and raw invoice records from CSV files,
# normalizes vendor names, performs exact and fuzzy string matching,
# routes matches based on a configurable similarity threshold,
# stores automated matches in PostgreSQL, and exports unmatched
# or low-confidence records to a manual review CSV file.
#
#########################################################################


#########################################################################
#
# PSEUDOCODE:
#
# Step 1: Import libraries and load configuration settings.
# Step 2: Create required directories and configure logging.
# Step 3: Connect to PostgreSQL and initialize the database table.
# Step 4: Read master vendor and raw invoice CSV files.
# Step 5: Normalize master vendor names and create a lookup dictionary.
# Step 6: Normalize invoice names and perform exact matching.
# Step 7: Apply RapidFuzz matching to non-exact vendor names.
# Step 8: Separate automatic matches from manual review records.
# Step 9: Save automatic matches to PostgreSQL and export manual review.
# Step 10: Log execution summary and close the database connection.
#
#########################################################################


#<< CODE IMPLEMENTATION >>


# Step 1: Import libraries and load configuration settings.

import re
import sys
import logging
import configparser

from pathlib import Path

import pandas as pd

from rapidfuzz import process, fuzz

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# Define project directory.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load configuration file.
config = configparser.ConfigParser()

CONFIG_FILE = BASE_DIR / "config" / "settings.ini"

if not CONFIG_FILE.exists():
    raise FileNotFoundError(
        f"Configuration file not found: {CONFIG_FILE}"
    )

config.read(CONFIG_FILE)

# Read database configuration.
DB_HOST = config.get("database", "host")
DB_PORT = config.getint("database", "port")
DB_NAME = config.get("database", "dbname")
DB_USER = config.get("database", "user")
DB_PASSWORD = config.get("database", "password")

# Read file paths from configuration.
MASTER_CSV = BASE_DIR / config.get(
    "paths", "master_vendors_csv"
)

INVOICE_CSV = BASE_DIR / config.get(
    "paths", "raw_invoices_csv"
)

SQL_FILE = BASE_DIR / config.get(
    "paths", "sql_init_file"
)

MANUAL_REVIEW_CSV = BASE_DIR / config.get(
    "paths", "manual_review_csv"
)

LOG_FILE = BASE_DIR / config.get(
    "paths", "log_file"
)

# Read matching threshold from configuration.
AUTO_MATCH_THRESHOLD = config.getfloat(
    "matching", "auto_match_threshold"
)


# Step 2: Create required directories and configure logging.

LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

MANUAL_REVIEW_CSV.parent.mkdir(
    parents=True,
    exist_ok=True
)

# Configure logging to terminal and log file.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_FILE, encoding="utf-8")
    ],
    force=True
)

logger = logging.getLogger(__name__)

logger.info(
    "STEP 1 COMPLETED: Configuration settings loaded successfully."
)

logger.info(
    "STEP 2 COMPLETED: Required directories created and logging configured."
)


# Step 3: Connect to PostgreSQL and initialize the database table.

def initialize_database():

    # Create PostgreSQL connection URL.
    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=DB_PORT,
        database=DB_NAME
    )

    engine = create_engine(database_url)

    # Read SQL initialization file.
    if not SQL_FILE.exists():
        raise FileNotFoundError(
            f"SQL initialization file not found: {SQL_FILE}"
        )

    with open(SQL_FILE, "r", encoding="utf-8") as sql_file:
        sql_script = sql_file.read()

    # Initialize database table inside a transaction.
    with engine.begin() as conn:
        conn.exec_driver_sql(sql_script)

    logger.info(
        "STEP 3 COMPLETED: PostgreSQL connection established "
        "and staging table initialized."
    )

    return engine


# Step 4: Read master vendor and raw invoice CSV files.

def read_input_files():

    if not MASTER_CSV.exists():
        raise FileNotFoundError(
            f"Master vendor CSV not found: {MASTER_CSV}"
        )

    if not INVOICE_CSV.exists():
        raise FileNotFoundError(
            f"Raw invoice CSV not found: {INVOICE_CSV}"
        )

    master_df = pd.read_csv(MASTER_CSV)

    invoice_df = pd.read_csv(INVOICE_CSV)

    # Validate required master columns.
    required_master_columns = {
        "vendor_id",
        "vendor_name"
    }

    # Validate required invoice columns.
    required_invoice_columns = {
        "invoice_id",
        "raw_vendor_name",
        "invoice_amount_usd",
        "invoice_date"
    }

    if not required_master_columns.issubset(master_df.columns):
        raise ValueError(
            "Master vendor CSV is missing required columns."
        )

    if not required_invoice_columns.issubset(invoice_df.columns):
        raise ValueError(
            "Raw invoice CSV is missing required columns."
        )

    if master_df.empty:
        raise ValueError(
            "Master vendor CSV contains no records."
        )

    if invoice_df.empty:
        raise ValueError(
            "Raw invoice CSV contains no records."
        )

    # Validate master vendor data.
    if master_df[
        ["vendor_id", "vendor_name"]
    ].isnull().any().any():
        raise ValueError(
            "Master vendor ID or vendor name contains missing values."
        )

    # Validate invoice data.
    if invoice_df[
        ["invoice_id", "raw_vendor_name",
         "invoice_amount_usd", "invoice_date"]
    ].isnull().any().any():
        raise ValueError(
            "Invoice CSV contains missing required values."
        )

    # Convert invoice amount into numeric format.
    invoice_df["invoice_amount_usd"] = pd.to_numeric(
        invoice_df["invoice_amount_usd"],
        errors="raise"
    )

    # Convert invoice date into date format.
    invoice_df["invoice_date"] = pd.to_datetime(
        invoice_df["invoice_date"],
        errors="raise"
    ).dt.date

    logger.info(
        "STEP 4 COMPLETED: Input CSV files loaded and validated. "
        "Master vendors: %s | Invoices: %s",
        len(master_df),
        len(invoice_df)
    )

    return master_df, invoice_df


# Step 5: Normalize master vendor names and create a lookup dictionary.

def normalize_vendor_name(text: str) -> str:

    # Convert text to lowercase and remove boundary spaces.
    normalized = str(text).lower().strip()

    # Expand common vendor abbreviations.
    normalized = re.sub(
        r"\bpharma\b",
        "pharmaceuticals",
        normalized
    )

    normalized = re.sub(
        r"\bres\b",
        "research",
        normalized
    )

    # Remove corporate legal entity suffixes.
    normalized = re.sub(
        r"\b(pvt|private|ltd|limited|inc|incorporated|llc|llp|corp|corporation|ag|gmbh)\b",
        " ",
        normalized
    )

    # Remove punctuation and special characters.
    normalized = re.sub(
        r"[^a-z0-9\s]",
        " ",
        normalized
    )

    # Collapse multiple spaces and strip final whitespace.
    normalized = re.sub(
        r"\s+",
        " ",
        normalized
    ).strip()

    return normalized


def create_master_lookup(master_df):

    master_lookup = {}

    for _, row in master_df.iterrows():

        normalized_name = normalize_vendor_name(
            row["vendor_name"]
        )

        if not normalized_name:
            raise ValueError(
                f"Empty normalized vendor name: {row['vendor_name']}"
            )

        if normalized_name in master_lookup:
            raise ValueError(
                f"Duplicate normalized master name: {normalized_name}"
            )

        # Map normalized name to original vendor details.
        master_lookup[normalized_name] = (
            str(row["vendor_id"]),
            row["vendor_name"]
        )

    logger.info(
        "STEP 5 COMPLETED: Master vendor normalization completed. "
        "Lookup entries created: %s",
        len(master_lookup)
    )

    return master_lookup


# Step 6: Normalize invoice names and perform exact matching.

def match_vendor_names(invoice_df, master_lookup):

    auto_matches = []
    manual_reviews = []

    exact_count = 0
    fuzzy_auto_count = 0
    fuzzy_review_count = 0

    normalized_master_names = list(master_lookup.keys())

    for _, invoice in invoice_df.iterrows():

        raw_vendor_name = invoice["raw_vendor_name"]

        normalized_invoice_name = normalize_vendor_name(
            raw_vendor_name
        )

        matched_vendor_id = None
        matched_vendor_name = None
        similarity_score = 0.0
        match_method = None

        # Check for an identical normalized master name.
        if normalized_invoice_name in master_lookup:

            matched_vendor_id, matched_vendor_name = (
                master_lookup[normalized_invoice_name]
            )

            similarity_score = 100.0
            match_method = "EXACT"

            exact_count += 1

        else:

            # Exact matching was unsuccessful.
            # Continue to RapidFuzz matching in Step 7.
            pass

    logger.info(
        "STEP 6 COMPLETED: Exact matching performed. "
        "Exact matches identified: %s",
        exact_count
    )

    # Return the records for the fuzzy matching stage.
    # Exact matches are retained in the automatic match list.
    return (
        exact_count,
        auto_matches,
        manual_reviews,
        fuzzy_auto_count,
        fuzzy_review_count
    )


# Step 7 and Step 8: Perform fuzzy matching and route records.

def perform_fuzzy_matching(
    invoice_df,
    master_lookup,
    auto_matches,
    manual_reviews,
    exact_count
):

    fuzzy_auto_count = 0
    fuzzy_review_count = 0

    normalized_master_names = list(master_lookup.keys())

    # Process invoice records for exact and fuzzy matching.
    for _, invoice in invoice_df.iterrows():

        raw_vendor_name = invoice["raw_vendor_name"]

        normalized_invoice_name = normalize_vendor_name(
            raw_vendor_name
        )

        # Skip records that already have an exact match.
        if normalized_invoice_name in master_lookup:

            matched_vendor_id, matched_vendor_name = (
                master_lookup[normalized_invoice_name]
            )

            auto_matches.append({
                "invoice_id": invoice["invoice_id"],
                "raw_vendor_name": raw_vendor_name,
                "matched_vendor_id": matched_vendor_id,
                "matched_vendor_name": matched_vendor_name,
                "similarity_score": 100.0,
                "match_method": "EXACT",
                "invoice_amount_usd": invoice["invoice_amount_usd"],
                "invoice_date": invoice["invoice_date"]
            })

            continue

        # Find closest master vendor using RapidFuzz.
        best_match = process.extractOne(
            normalized_invoice_name,
            normalized_master_names,
            scorer=fuzz.token_sort_ratio
        )

        if best_match is not None:

            candidate_name = best_match[0]

            similarity_score = round(
                best_match[1],
                2
            )

            matched_vendor_id, matched_vendor_name = (
                master_lookup[candidate_name]
            )

        else:

            matched_vendor_id = None
            matched_vendor_name = None
            similarity_score = 0.0

        # Apply the configured matching threshold.
        if similarity_score >= AUTO_MATCH_THRESHOLD:

            auto_matches.append({
                "invoice_id": invoice["invoice_id"],
                "raw_vendor_name": raw_vendor_name,
                "matched_vendor_id": matched_vendor_id,
                "matched_vendor_name": matched_vendor_name,
                "similarity_score": similarity_score,
                "match_method": "FUZZY",
                "invoice_amount_usd": invoice["invoice_amount_usd"],
                "invoice_date": invoice["invoice_date"]
            })

            fuzzy_auto_count += 1

        else:

            manual_reviews.append({
                "invoice_id": invoice["invoice_id"],
                "raw_vendor_name": raw_vendor_name,
                "invoice_amount_usd": invoice["invoice_amount_usd"],
                "invoice_date": invoice["invoice_date"],
                "matched_vendor_id": matched_vendor_id,
                "matched_vendor_name": matched_vendor_name,
                "match_method": "REJECTED",
                "similarity_score": similarity_score
            })

            fuzzy_review_count += 1

    logger.info(
        "STEP 7 COMPLETED: RapidFuzz matching completed. "
        "Fuzzy matches evaluated: %s",
        fuzzy_auto_count + fuzzy_review_count
    )

    logger.info(
        "STEP 8 COMPLETED: Match routing completed. "
        "Automatic matches: %s | Manual review: %s",
        len(auto_matches),
        len(manual_reviews)
    )

    return (
        auto_matches,
        manual_reviews,
        fuzzy_auto_count,
        fuzzy_review_count
    )


# Step 9: Save automatic matches to PostgreSQL and export manual review.

def save_results(engine, auto_matches, manual_reviews):

    auto_columns = [
        "invoice_id",
        "raw_vendor_name",
        "matched_vendor_id",
        "matched_vendor_name",
        "similarity_score",
        "match_method",
        "invoice_amount_usd",
        "invoice_date"
    ]

    manual_columns = [
        "invoice_id",
        "raw_vendor_name",
        "invoice_amount_usd",
        "invoice_date",
        "matched_vendor_id",
        "matched_vendor_name",
        "match_method",
        "similarity_score"
    ]

    auto_df = pd.DataFrame(
        auto_matches,
        columns=auto_columns
    )

    manual_df = pd.DataFrame(
        manual_reviews,
        columns=manual_columns
    )

    # Clear previous records and insert new records transactionally.
    with engine.begin() as conn:

        conn.execute(
            text(
                "DELETE FROM stg_standardized_vendor_invoices"
            )
        )

        if not auto_df.empty:

            auto_df.to_sql(
                name="stg_standardized_vendor_invoices",
                con=conn,
                if_exists="append",
                index=False
            )

    logger.info(
        "PostgreSQL staging table updated. "
        "Records inserted: %s",
        len(auto_df)
    )

    # Export rejected records for manual review.
    manual_df.to_csv(
        MANUAL_REVIEW_CSV,
        index=False
    )

    logger.info(
        "Manual review CSV exported successfully. "
        "Records exported: %s",
        len(manual_df)
    )

    logger.info(
        "STEP 9 COMPLETED: Database persistence and manual review export completed."
    )

    return len(auto_df), len(manual_df)


# Step 10: Log execution summary and close the database connection.

def main():

    engine = None

    try:

        logger.info(
            "standardize_vendors.py execution started."
        )

        # Initialize PostgreSQL database.
        engine = initialize_database()

        # Read master and invoice CSV files.
        master_df, invoice_df = read_input_files()

        # Build normalized master vendor dictionary.
        master_lookup = create_master_lookup(master_df)

        # Perform exact matching and prepare match lists.
        (
            exact_count,
            auto_matches,
            manual_reviews,
            fuzzy_auto_count,
            fuzzy_review_count
        ) = match_vendor_names(
            invoice_df,
            master_lookup
        )

        # Perform fuzzy matching and threshold-based routing.
        (
            auto_matches,
            manual_reviews,
            fuzzy_auto_count,
            fuzzy_review_count
        ) = perform_fuzzy_matching(
            invoice_df,
            master_lookup,
            auto_matches,
            manual_reviews,
            exact_count
        )

        # Save automatic matches and manual review records.
        auto_count, manual_count = save_results(
            engine,
            auto_matches,
            manual_reviews
        )

        # Log final execution summary.
        logger.info("==================================================")
        logger.info("EXECUTION SUMMARY")
        logger.info("==================================================")

        logger.info(
            "Total invoices processed: %s",
            len(invoice_df)
        )

        logger.info(
            "Exact matches: %s",
            exact_count
        )

        logger.info(
            "Fuzzy automatic matches: %s",
            fuzzy_auto_count
        )

        logger.info(
            "Manual review / rejected records: %s",
            manual_count
        )

        logger.info(
            "Total PostgreSQL records inserted: %s",
            auto_count
        )

        logger.info("==================================================")

        logger.info(
            "STEP 10 COMPLETED: Execution summary logged successfully."
        )

        logger.info(
            "standardize_vendors.py execution completed successfully."
        )

    except Exception:

        logger.exception(
            "Execution failed due to an unexpected error."
        )

        raise

    finally:

        if engine is not None:

            engine.dispose()

            logger.info(
                "PostgreSQL database resources released."
            )


if __name__ == "__main__":
    main()
