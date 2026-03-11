import json
import logging
import os
import time
from datetime import datetime
from typing import Any

import gspread
import requests
import schedule
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials


# =============================
# Base paths
# =============================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
LOGS_DIR = os.path.join(BASE_DIR, "logs")

os.makedirs(CONFIG_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)


# =============================
# Load environment variables
# =============================
load_dotenv()

GOOGLE_SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME")
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credentials.json")


# =============================
# Load config.json
# =============================
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

if not os.path.exists(CONFIG_PATH):
    raise FileNotFoundError(
        f"config.json not found at: {CONFIG_PATH}\n"
        f"Create config/config.json before running the script."
    )

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = json.load(f)

API_URL = config.get("api_url", "https://api.coingecko.com/api/v3/simple/price")
CRYPTO_IDS = config.get("crypto_ids", ["bitcoin", "ethereum"])
VS_CURRENCY = config.get("vs_currency", "usd")
WORKSHEET_NAME = config.get("worksheet_name", "Prices")
UPDATE_INTERVAL_MINUTES = config.get("update_interval_minutes", 60)
CLEAR_SHEET_BEFORE_UPLOAD = config.get("clear_sheet_before_upload", True)


# =============================
# Logging setup
# =============================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(LOGS_DIR, "app.log")),
        logging.StreamHandler(),
    ],
)


# =============================
# Validation
# =============================
def validate_env() -> None:
    required = {
        "GOOGLE_SHEET_NAME": GOOGLE_SHEET_NAME,
        "GOOGLE_SERVICE_ACCOUNT_FILE": GOOGLE_SERVICE_ACCOUNT_FILE,
    }

    missing = [key for key, value in required.items() if not value]

    if missing:
        raise ValueError(f"Missing environment variables: {', '.join(missing)}")

    credentials_path = os.path.join(BASE_DIR, GOOGLE_SERVICE_ACCOUNT_FILE)
    if not os.path.exists(credentials_path):
        raise FileNotFoundError(
            f"Google credentials file not found: {credentials_path}"
        )

    if not isinstance(CRYPTO_IDS, list) or not CRYPTO_IDS:
        raise ValueError("config.json must contain a non-empty 'crypto_ids' list")

    if not isinstance(UPDATE_INTERVAL_MINUTES, int) or UPDATE_INTERVAL_MINUTES <= 0:
        raise ValueError("'update_interval_minutes' must be a positive integer")


# =============================
# Google Sheets helpers
# =============================
def get_gspread_client() -> gspread.Client:
    credentials_path = os.path.join(BASE_DIR, GOOGLE_SERVICE_ACCOUNT_FILE)

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]

    creds = Credentials.from_service_account_file(
        credentials_path,
        scopes=scopes,
    )

    client = gspread.authorize(creds)
    return client


def get_or_create_worksheet(
    spreadsheet: gspread.Spreadsheet,
    title: str,
    rows: int = 200,
    cols: int = 10,
) -> gspread.Worksheet:
    try:
        ws = spreadsheet.worksheet(title)
        logging.info("Opened existing worksheet: %s", title)
        return ws
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=title, rows=rows, cols=cols)
        logging.info("Created worksheet: %s", title)
        return ws


# =============================
# API helpers
# =============================
def fetch_crypto_prices(max_retries: int = 3, delay_seconds: int = 2) -> dict[str, Any]:
    logging.info("Fetching crypto prices from API...")

    params = {
        "ids": ",".join(CRYPTO_IDS),
        "vs_currencies": VS_CURRENCY,
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
        "include_market_cap": "true",
    }

    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(API_URL, params=params, timeout=30)
            response.raise_for_status()

            data = response.json()

            if not isinstance(data, dict):
                logging.error("API response is not a dictionary.")
                return {}

            logging.info("Fetched crypto data successfully for %s coin(s).", len(data))
            return data

        except requests.RequestException as e:
            logging.warning(
                "API request failed on attempt %s/%s: %s",
                attempt,
                max_retries,
                e,
            )
            if attempt < max_retries:
                time.sleep(delay_seconds)
            else:
                logging.error("API request failed after all retries.")
                return {}
        except ValueError as e:
            logging.error("Failed to parse API response: %s", e)
            return {}

    return {}


# =============================
# Data formatting
# =============================
def format_rows(data: dict[str, Any]) -> list[list[Any]]:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    rows: list[list[Any]] = [[
        "Coin",
        "Currency",
        "Price",
        "24h Change (%)",
        "24h Volume",
        "Market Cap",
        "Last Updated",
    ]]

    for coin in CRYPTO_IDS:
        coin_data = data.get(coin, {})
        rows.append([
            coin,
            VS_CURRENCY,
            coin_data.get(VS_CURRENCY, ""),
            coin_data.get(f"{VS_CURRENCY}_24h_change", ""),
            coin_data.get(f"{VS_CURRENCY}_24h_vol", ""),
            coin_data.get(f"{VS_CURRENCY}_market_cap", ""),
            timestamp,
        ])

    return rows


# =============================
# Google Sheets upload
# =============================
def upload_rows(ws: gspread.Worksheet, rows: list[list[Any]]) -> None:
    if not rows:
        logging.warning("No rows to upload.")
        return

    if CLEAR_SHEET_BEFORE_UPLOAD:
        ws.clear()
        logging.info("Cleared worksheet before upload: %s", ws.title)

    ws.update(range_name="A1", values=rows)
    logging.info("Uploaded %s row(s) to worksheet: %s", len(rows), ws.title)


def apply_formatting(ws: gspread.Worksheet, total_rows: int) -> None:
    last_row = max(total_rows, 2)

    try:
        ws.freeze(rows=1)

        ws.batch_format([
            {
                "range": "A1:G1",
                "format": {
                    "backgroundColor": {"red": 0.11, "green": 0.46, "blue": 0.70},
                    "textFormat": {
                        "bold": True,
                        "foregroundColor": {"red": 1, "green": 1, "blue": 1},
                        "fontSize": 11,
                    },
                    "horizontalAlignment": "CENTER",
                },
            },
            {
                "range": f"C2:F{last_row}",
                "format": {
                    "horizontalAlignment": "CENTER",
                },
            },
            {
                "range": f"C2:C{last_row}",
                "format": {
                    "numberFormat": {
                        "type": "NUMBER",
                        "pattern": "0.00",
                    },
                },
            },
            {
                "range": f"D2:D{last_row}",
                "format": {
                    "numberFormat": {
                        "type": "NUMBER",
                        "pattern": "0.00",
                    },
                },
            },
            {
                "range": f"E2:F{last_row}",
                "format": {
                    "numberFormat": {
                        "type": "NUMBER",
                        "pattern": "#,##0.00",
                    },
                },
            },
        ])

        ws.columns_auto_resize(0, 7)
        logging.info("Applied worksheet formatting: %s", ws.title)

    except Exception as e:
        logging.warning("Formatting failed for worksheet %s: %s", ws.title, e)


# =============================
# Main job
# =============================
def run_crypto_job() -> None:
    try:
        logging.info("Starting crypto price tracker job...")
        print("Starting crypto price tracker job...")

        validate_env()

        client = get_gspread_client()
        spreadsheet = client.open(GOOGLE_SHEET_NAME)
        worksheet = get_or_create_worksheet(spreadsheet, WORKSHEET_NAME)

        data = fetch_crypto_prices()
        if not data:
            logging.warning("No crypto data returned from API.")
            print("No crypto data returned from API.")
            return

        rows = format_rows(data)
        upload_rows(worksheet, rows)
        apply_formatting(worksheet, len(rows))

        logging.info("Crypto dashboard updated successfully.")
        print("Crypto dashboard updated successfully.")

    except gspread.GSpreadException as e:
        logging.exception("Google Sheets error: %s", e)
        print(f"Google Sheets error: {e}")
    except Exception as e:
        logging.exception("Unexpected error: %s", e)
        print(f"Something went wrong: {e}")


# =============================
# Scheduler
# =============================
if __name__ == "__main__":
    run_crypto_job()

    schedule.every(UPDATE_INTERVAL_MINUTES).minutes.do(run_crypto_job)
    logging.info(
        "Scheduler started. Running every %s minute(s).",
        UPDATE_INTERVAL_MINUTES,
    )
    print(f"Scheduler started. Running every {UPDATE_INTERVAL_MINUTES} minute(s).")

    while True:
        schedule.run_pending()
        time.sleep(60)