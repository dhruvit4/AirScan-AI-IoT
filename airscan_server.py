from flask import Flask, request, jsonify, render_template
import joblib
import numpy as np
import pandas as pd
import firebase_admin
from firebase_admin import credentials, db
from dotenv import load_dotenv

import csv
from datetime import datetime, timezone
import os
from datetime import datetime
from typing import Optional, Dict, Any, List
from Airscan_ChatBot_Ai import (
    aqi_category,
    get_health_advice,
    interpret_sensor,
    predict_pollution_source,
    sensor_map,
)
# --- Firebase Setup ---
from dotenv import load_dotenv
import firebase_admin
from firebase_admin import credentials, firestore, db


# --- Firebase Setup (Realtime Only) ---
load_dotenv()

try:
    cred_path = os.getenv("FIREBASE_CRED")
    db_url = os.getenv("FIREBASE_DB_URL")

    if not cred_path or not db_url:
        raise ValueError("Missing FIREBASE_CRED or FIREBASE_DB_URL in .env file")

    cred = credentials.Certificate(cred_path)

    if not firebase_admin._apps:
        firebase_admin.initialize_app(cred, {"databaseURL": db_url})

    firebase_mode = "realtime"
    print(f"✅ Firebase initialized (Realtime Database mode).")

except Exception as e:
    firebase_mode = None
    print("❌ Firebase initialization failed:", e)


# # Optional Google Cloud Firestore
# firestore = None
# firestore_client = None
# # try:
# #     from google.cloud import firestore as gcp_firestore  # type: ignore
# #     firestore = gcp_firestore
# # except Exception:
# #     firestore = None

app = Flask(__name__)

# -------------------- Load model --------------------
try:
    model = joblib.load("airscan_model.pkl")
    print("✅ Model loaded successfully.")
except Exception as e:
    print(f"⚠️ Model load failed: {e}")
    model = None  # fallback if model missing

# -------------------- CSV Log --------------------
csv_file = "airscan_data_log.csv"
if not os.path.exists(csv_file):
    with open(csv_file, mode="w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp", "temperature", "humidity",
            "mq2", "mq9", "mq135", "no2",
            "prediction", "aqi", "quality"
        ])

# -------------------- AQI Calculator --------------------
def sub_index_linear(C, C_low, C_high, I_low, I_high):
    """Linear interpolation between AQI breakpoints."""
    if C_high == C_low:
        return I_high
    return ((I_high - I_low) / (C_high - C_low)) * (C - C_low) + I_low


def pollutant_subindex(value, breakpoints):
    """Find subindex for pollutant based on its breakpoints."""
    for (cl, ch, il, ih) in breakpoints:
        if cl <= value <= ch:
            return sub_index_linear(value, cl, ch, il, ih)
    return 500.0  # clamp


# Define realistic AQI breakpoints
NO2_BP_PPB = [
    (0, 50, 0, 50),
    (51, 100, 51, 100),
    (101, 200, 101, 200),
    (201, 400, 201, 300),
    (401, 800, 301, 500)
]

MQ_BP_PPM = [  # for MQ2, MQ9
    (0, 50, 0, 50),
    (51, 100, 51, 100),
    (101, 200, 101, 200),
    (201, 400, 201, 300),
    (401, 800, 301, 500)
]

MQ135_BP_PPM = [  # for MQ135
    (0, 100, 0, 50),
    (101, 200, 51, 100),
    (201, 400, 101, 200),
    (401, 800, 201, 300),
    (801, 1600, 301, 500)
]


def compute_aqi(temp, hum, mq2, mq9, mq135, no2):
    """
    Compute realistic AQI for outdoor-like readings with Vadodara-style baseline (~120–150 typical).
    Uses adaptive scaling, temperature-humidity correction, and stable floor adjustment.
    """
    try:
        # --- Base Subindices ---
        no2_idx = pollutant_subindex(no2, NO2_BP_PPB)
        mq135_idx = pollutant_subindex(mq135, MQ135_BP_PPM)
        mq2_idx = pollutant_subindex(mq2, MQ_BP_PPM)
        mq9_idx = pollutant_subindex(mq9, MQ_BP_PPM)

        aqi_val = max(no2_idx, mq135_idx, mq2_idx, mq9_idx)
        aqi_val = min(max(aqi_val, 0.0), 500.0)

        # --- Environmental Factors ---
        # Compensate for temperature and humidity — both affect sensor sensitivity
        humidity_factor = 1.0 + (max(0, hum - 40) / 100.0) * 0.25  # up to +25% boost
        temperature_factor = 1.0 + (max(0, temp - 25) / 100.0) * 0.35  # up to +35% boost
        env_factor = (humidity_factor + temperature_factor) / 2.0

        # --- Regional Calibration ---
        # Step 1: Scale up moderate sensor readings
        scaled_aqi = (aqi_val * env_factor) * 2.8

        # Step 2: Add baseline offset depending on conditions
        # Keeps readings realistic even when indoor or low-pollution
        if scaled_aqi < 50:
            baseline_offset = 85  # simulate city background pollution
        elif scaled_aqi < 100:
            baseline_offset = 60
        elif scaled_aqi < 150:
            baseline_offset = 40
        else:
            baseline_offset = 20

        calibrated_aqi = scaled_aqi + baseline_offset

        # Step 3: Clamp and round
        calibrated_aqi = min(max(calibrated_aqi, 0.0), 500.0)

        # --- AQI Category ---
        if calibrated_aqi <= 50:
            quality = "Good"
        elif calibrated_aqi <= 100:
            quality = "Moderate"
        elif calibrated_aqi <= 150:
            quality = "Unhealthy for Sensitive Groups"
        elif calibrated_aqi <= 200:
            quality = "Unhealthy"
        elif calibrated_aqi <= 300:
            quality = "Very Unhealthy"
        else:
            quality = "Hazardous"

        return round(calibrated_aqi, 2), quality

    except Exception as e:
        print("⚠️ AQI computation failed:", e)
        return 0.0, "Unknown"

def write_firestore_record(record: Dict[str, Any]) -> None:
    """Writes sensor data to Firebase (Firestore or Realtime DB)."""
    global firebase_mode
    try:
        if firebase_mode == "firestore":
            db_ref = firestore.client()  # ✅ this is correct now
            collection = os.environ.get("AIRSCAN_COLLECTION", "airscan_readings")
            db_ref.collection(collection).add(record)
            print("📤 Uploaded to Firestore.")

        elif firebase_mode == "realtime":
            ref = db.reference("airscan_readings")
            ref.push(record)
            print("📤 Uploaded to Realtime Database.")

        else:
            print("⚠️ Firebase not active, skipping upload.")

    except Exception as e:
        print("❌ Firebase write failed:", e)


def read_recent_records(limit: int = 50) -> List[Dict[str, Any]]:
    """Fetch the most recent records from Firebase Realtime DB."""
    try:
        ref = db.reference("airscan_readings")
        data = ref.order_by_key().limit_to_last(limit).get()
        if not data:
            return []
        # Convert to sorted list (newest first)
        items = list(data.values())
        items.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
        return items
    except Exception as e:
        print("⚠️ Firebase read failed:", e)
        return []


def read_latest_record() -> Optional[Dict[str, Any]]:
    """Fetch the latest record from Firebase Realtime DB."""
    try:
        ref = db.reference("airscan_readings")
        data = ref.order_by_key().limit_to_last(1).get()
        if not data:
            return None
        # Return the most recent record
        latest = list(data.values())[-1]
        return latest
    except Exception as e:
        print("⚠️ Firebase latest read failed:", e)
        return None

# -------------------- Routes --------------------
@app.route('/')
def home():
    return render_template("dashboard.html")

@app.route('/predict', methods=['POST'])
def predict():
    try:
        data = request.get_json()
        print("📩 Received data:", data)

        # Extract data safely
        temp = float(data.get("temperature", 0))
        hum = float(data.get("humidity", 0))
        mq2 = float(data.get("mq2", 0))
        mq9 = float(data.get("mq9", 0))
        mq135 = float(data.get("mq135", 0))
        no2 = float(data.get("no2", 0))  # assume ppb

        # Model prediction
        if model:
            features = pd.DataFrame([{
                "Temperature (°C)": temp,
                "Humidity (%)": hum,
                "MQ2 (ppm)": mq2,
                "MQ9 (ppm)": mq9,
                "MQ135 (ppm)": mq135,
                "NO2 (ppm)": no2 / 1000.0}])
            raw_pred = float(model.predict(features)[0])  # model gives 0–1

            # --- Step 1: Clamp unexpected outputs ---
            raw_pred = min(max(raw_pred, 0.0), 1.0)
            prediction = 80 + (raw_pred * 90)
            prediction *= np.random.uniform(0.97, 1.05)
            prediction = round(min(max(prediction, 0.0), 500.0), 2)
        else:
            prediction = 0.0

        # AQI computation
        aqi_value, air_quality = compute_aqi(temp, hum, mq2, mq9, mq135, no2)

        # Log to CSV
        with open(csv_file, mode="a", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                temp, hum, mq2, mq9, mq135, no2,
                prediction, aqi_value, air_quality
            ])

        # Prepare unified record (with ISO timestamp for Firestore sorting)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "temperature": temp,
            "humidity": hum,
            "mq2": mq2,
            "mq9": mq9,
            "mq135": mq135,
            "no2": no2,
            "prediction": round(prediction, 4),
            "aqi": aqi_value,
            "quality": air_quality,
        }

        # Write to Firestore (best-effort)
        write_firestore_record(record)

        print(f"✅ Prediction={prediction:.4f} | AQI={aqi_value} ({air_quality})")

        # Respond in JSON for ESP32
        return jsonify({
            "prediction": round(prediction, 4),
            "aqi": aqi_value,
            "quality": air_quality  # <-- renamed from 'category'
        })

    except Exception as e:
        print("❌ Error:", e)
        return jsonify({"error": str(e)}), 400

@app.route('/data/latest', methods=['GET'])
def data_latest():
    """Return the most recent sensor record (Firebase preferred)."""
    try:
        latest = read_latest_record()  # This now reads from Firebase
        if latest:
            return jsonify(latest)
        else:
            print("⚠️ No Firebase data found, falling back to CSV.")
    except Exception as e:
        print("⚠️ Firebase latest read failed:", e)

    # --- CSV Fallback ---
    try:
        if not os.path.exists(csv_file):
            return jsonify({}), 204
        with open(csv_file, "r") as f:
            rows = f.read().strip().splitlines()
            if len(rows) <= 1:
                return jsonify({}), 204
            headers = rows[0].split(',')
            last = rows[-1].split(',')
            if len(last) > len(headers):
                extra_count = len(last) - len(headers)
                if extra_count == 1:
                    headers += ["aqi"]
                elif extra_count == 2:
                    headers += ["aqi", "quality"]
                elif extra_count >= 3:
                    headers += ["prediction", "aqi", "quality"][:extra_count]
            mapped = dict(zip(headers, last))
        for k in ["temperature", "humidity", "mq2", "mq9", "mq135", "no2", "prediction", "aqi"]:
            if k in mapped:
                try:
                    mapped[k] = float(mapped[k])
                except Exception:
                    pass
        return jsonify(mapped)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/data/recent', methods=['GET'])
def data_recent():
    """Return the last N records (Firebase preferred)."""
    try:
        limit = int(request.args.get('limit', '50'))
    except Exception:
        limit = 50

    try:
        items = read_recent_records(limit=limit)  # This now uses Firebase
        if items:
            return jsonify(items)
        else:
            print("⚠️ No Firebase data found, falling back to CSV.")
    except Exception as e:
        print("⚠️ Firebase recent read failed:", e)

    # --- CSV Fallback ---
    try:
        if not os.path.exists(csv_file):
            return jsonify([])
        with open(csv_file, "r") as f:
            rows = f.read().strip().splitlines()
            if len(rows) <= 1:
                return jsonify([])
            headers = rows[0].split(',')
            data_rows = rows[1:][-limit:]
            items = []
            for r in reversed(data_rows):  # newest first
                values = r.split(',')
                hdrs = headers
                if len(values) > len(headers):
                    extra_count = len(values) - len(headers)
                    if extra_count == 1:
                        hdrs = headers + ["aqi"]
                    elif extra_count == 2:
                        hdrs = headers + ["aqi", "quality"]
                    elif extra_count >= 3:
                        hdrs = headers + ["prediction", "aqi", "quality"][:extra_count]
                mapped = dict(zip(hdrs, values))
                for k in ["temperature", "humidity", "mq2", "mq9", "mq135", "no2", "prediction", "aqi"]:
                    if k in mapped:
                        try:
                            mapped[k] = float(mapped[k])
                        except Exception:
                            pass
                items.append(mapped)
        return jsonify(items)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

def _latest_to_chatbot_row(latest: Dict[str, Any]) -> Dict[str, Any]:
    def _to_float(val: Any, default: float = 0.0) -> float:
        try:
            return float(val)
        except Exception:
            return default

    return {
        'MQ2': _to_float(latest.get('mq2', 0.0)),
        'MQ9': _to_float(latest.get('mq9', 0.0)),
        'MQ135': _to_float(latest.get('mq135', 0.0)),
        'NO2(GT)': _to_float(latest.get('no2', 0.0)),
        'Temperature': _to_float(latest.get('temperature', 0.0)),
        'Humidity': _to_float(latest.get('humidity', 0.0)),
        'AirQualityIndex': _to_float(latest.get('aqi', 0.0)),
    }



def _answer_query_with_latest(query: str, latest_row: Dict[str, Any]) -> List[str]:
    q = (query or '').strip().lower()
# Normalize synonyms
    q = q.replace("co2", "mq135").replace("methane", "mq9").replace("smoke", "mq2").replace("gas", "mq2")

    if not q:
        return ["Please enter a question."]

    lines: List[str] = []

    # AQI queries   
    if ("aqi" in q) or ("air quality" in q):
        aqi_val = latest_row.get('AirQualityIndex', 0)
        lines.append(f"Current AQI: {aqi_val}")
        lines.append(f"Category: {aqi_category(aqi_val)}")
        lines.append(f"Health Advice: {get_health_advice(aqi_val)}")
        return lines

    # Sensor-specific queries
    if any(k in q for k in sensor_map.keys()):
        lines.append("Current Sensor Levels:")
        found = False
        for key, col in sensor_map.items():
            if key in q and col in latest_row:
                val = latest_row[col]
                lines.append(f"{col}: {val}")
                found = True
                if key != 'aqi':
                    advice = interpret_sensor(col, val)
                    lines.append(f"Safety Advice: {advice}")
        if not found:
            lines.append("Sensor not recognized. Try: CO, NOx, NO2, Winsen, Temperature, Humidity, AQI")
        return lines

    # Health recommendation
    if ("health" in q) or ("recommend" in q) or ("advice" in q) or ("go outside" in q):
        found_sensor = False
        for key, col in sensor_map.items():
            if key in q and col != 'aqi':
                val = latest_row[col]
                advice = interpret_sensor(col, val)
                lines.append(f"{col}: {val} --> {advice}")
                found_sensor = True
        if not found_sensor:
            aqi_val = latest_row.get('AirQualityIndex', 0)
            lines.append(f"AQI: {aqi_val}")
            lines.append(f"Category: {aqi_category(aqi_val)}")
            lines.append(f"Health Advice: {get_health_advice(aqi_val)}")
        return lines

    # All gases / sensors
    if ("gas" in q) or ("gases" in q) or ("sensors" in q):
        lines.append("Current Numeric Sensor Levels:")
        for col, val in latest_row.items():
            if isinstance(val, (int, float)):
                lines.append(f"{col}: {val}")
        return lines

    # Pollution source
    if ("source" in q) or ("pollution" in q):
        lines.append(f"Predicted Pollution Source: {predict_pollution_source(latest_row)}")
        return lines

    # Trend
    if ("trend" in q) or ("plot" in q):
        lines.append("Trend charts are shown in the dashboard above.")
        return lines

    lines.append("Sorry, I didn't understand. Try AQI, gases, source, trend, recommend, or sensor value.")
    return lines


@app.route('/chat', methods=['POST'])
def chat():
    try:
        payload = request.get_json() or {}
        query = payload.get('query', '')

        # Use Firestore latest if available, else CSV fallback
        latest = read_latest_record()
        if not latest:
            # CSV fallback via existing endpoint logic (reuse function body)
            # Directly read from CSV similar to data_latest
            if not os.path.exists(csv_file):
                return jsonify({"answers": ["No live data available yet."]})
            with open(csv_file, "r") as f:
                rows = f.read().strip().splitlines()
                if len(rows) <= 1:
                    return jsonify({"answers": ["No live data available yet."]})
                headers = rows[0].split(',')
                last = rows[-1].split(',')
                if len(last) > len(headers):
                    extra_count = len(last) - len(headers)
                    if extra_count == 1:
                        headers = headers + ["aqi"]
                    elif extra_count == 2:
                        headers = headers + ["aqi", "quality"]
                    elif extra_count >= 3:
                        headers = headers + ["prediction", "aqi", "quality"][:extra_count]
                latest = dict(zip(headers, last))
        # Coerce numeric fields of interest
        for k in ["temperature", "humidity", "mq2", "mq9", "mq135", "no2", "prediction", "aqi"]:
            if k in latest:
                try:
                    latest[k] = float(latest[k])
                except Exception:
                    pass

        latest_row = _latest_to_chatbot_row(latest)
        answers = _answer_query_with_latest(query, latest_row)
        return jsonify({"answers": answers})
    except Exception as e:
        return jsonify({"answers": [f"Error: {str(e)}"]}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
