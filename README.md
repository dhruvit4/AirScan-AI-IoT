# AirScan Server

This Flask app serves `/predict` for ESP32 posts, logs to CSV, and (optionally) writes readings to Google Cloud Firestore. It also exposes a live dashboard at `/`.

## Setup

1. Python environment

```bash
pip install -r requirements.txt
```

2. Google Cloud Firestore (optional but recommended)
- Create a GCP project and enable Firestore in Native mode
- Create a Service Account with Firestore permissions
- Download the JSON key and set environment variable:

```bash
set GOOGLE_APPLICATION_CREDENTIALS=C:\\path\\to\\service-account.json  # Windows
# export GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json   # Linux/macOS
```

- Optional: choose collection name (default `airscan_readings`)
```bash
set AIRSCAN_COLLECTION=airscan_readings
```

If credentials are missing, the server will still run and will only log to the local `airscan_data_log.csv`.

## Run

```bash
python airscan_server.py
```
- Open the dashboard: `http://localhost:5000/`
- ESP32 should POST JSON to `http://<server-ip>:5000/predict`

## API
- GET `/data/latest` → latest reading (Firestore preferred, CSV fallback)
- GET `/data/recent?limit=50` → recent readings array
- POST `/predict` → body: `{ temperature, humidity, mq2, mq9, mq135, no2 }`

## Notes
- Main prediction and AQI logic unchanged; added Firestore write is best-effort.
- Dashboard polls every 5 seconds to display live data.

