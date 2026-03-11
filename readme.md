# Crypto Price Tracker → Google Sheets

This project is a Python automation script that fetches cryptocurrency prices from an API and updates Google Sheets automatically on a schedule.

It is useful for building a simple crypto dashboard for tracking prices, 24-hour changes, trading volume, and market cap.

---

## Features

- Fetch live crypto prices from API
- Update Google Sheets automatically
- Create worksheet if it does not exist
- Format the Google Sheet
- Logging to terminal and file
- Error handling and retry logic
- Scheduler for automatic updates
- Configurable coins and currency

---

## Project Structure

```text
crypto_to_google_sheets/
│
├── main.py
├── .env
├── .gitignore
├── README.md
├── requirements.txt
├── credentials.json
├── config/
│   └── config.json
└── logs/