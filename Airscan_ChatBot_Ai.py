# ===================== AirScan Chatbot =====================
import pandas as pd
import matplotlib.pyplot as plt

# --------------------- Helper Functions ---------------------

def aqi_category(aqi):
    if aqi <= 50:
        return "Good"
    elif aqi <= 100:
        return "Moderate"
    elif aqi <= 150:
        return "Unhealthy for Sensitive Groups"
    elif aqi <= 200:
        return "Unhealthy"
    elif aqi <= 300:
        return "Very Unhealthy"
    else:
        return "Hazardous"

def get_health_advice(aqi):
    if aqi <= 50:
        return "Air quality is good. Safe to go outside."
    elif aqi <= 100:
        return "Air quality is moderate. Generally safe for most people."
    elif aqi <= 150:
        return "Sensitive individuals should reduce outdoor activities."
    elif aqi <= 200:
        return "Air quality is unhealthy. Limit outdoor activities."
    elif aqi <= 300:
        return "Air quality is very unhealthy. Stay indoors, use air purifiers."
    else:
        return "Air quality is hazardous. Avoid going outside."

def interpret_sensor(sensor, value):
    thresholds = {
        'CO(GT)': 9.0,
        'NOx(GT)': 200,
        'NO2(GT)': 100,
        'Winsen ZPH02': 0.5,
        'Temperature': 35,
        'Humidity': 70
    }
    if sensor not in thresholds:
        return "No guidance available."
    limit = thresholds[sensor]
    if value <= limit:
        return "Yes, air is relatively safe."
    else:
        return "Warning! Sensor level high. Take precautions."

def predict_pollution_source(latest_row):
    co = latest_row.get('CO(GT)', 0)
    nox = latest_row.get('NOx(GT)', 0)
    if co > 2.0 and nox > 150:
        return "Traffic / Vehicle Emissions"
    elif co < 2.0 and nox < 50:
        return "Natural / Low Pollution"
    else:
        return "Industrial / Mixed Sources"

# --------------------- Sensor Mapping ---------------------
# --------------------- Sensor Mapping ---------------------
sensor_map = {
    'mq2': 'MQ2',
    'mq9': 'MQ9',
    'mq135': 'MQ135',
    'no2': 'NO2(GT)',
    'temperature': 'Temperature',
    'humidity': 'Humidity',
    'dht22': 'Temperature',  # alias for temperature sensor
    'aqi': 'AirQualityIndex'
}
def interpret_sensor(sensor, value):
    thresholds = {
        'MQ2': 300,           # ppm (LPG/CH4)
        'MQ9': 200,           # ppm (CO/CH4)
        'MQ135': 400,         # ppm (air pollutants)
        'NO2(GT)': 100,       # ppb
        'Temperature': 35,    # °C
        'Humidity': 70        # %
    }
    if sensor not in thresholds:
        return "No guidance available."
    limit = thresholds[sensor]
    if value <= limit:
        return "Safe level — air quality is acceptable."
    else:
        return "Warning! Elevated sensor reading. Possible pollution risk."


# ===================== Chatbot Function =====================
def chatbot(df):
    print("\n=== Welcome to AirScan Air Quality Chatbot ===")
    print("Type 'exit' to quit.")

    numeric_cols = df.select_dtypes(include='number').columns.tolist()  # all numeric columns

    while True:
        query = input("\nAsk something (AQI / gases / source / trend / recommend / sensor value): ").lower()
        if query == "exit":
            print("Goodbye!")
            break

        latest = df.iloc[-1]  # use latest row

        # ---------------- AQI Queries ----------------
        if "aqi" in query or "air quality" in query:
            aqi = latest['AirQualityIndex']
            print(f"Current AQI: {aqi}")
            print("Category:", aqi_category(aqi))
            print("Health Advice:", get_health_advice(aqi))

        # ---------------- Sensor-specific Queries ----------------
        elif any(sensor in query for sensor in sensor_map.keys()):
            print("Current Sensor Levels:")
            found = False
            for key, col in sensor_map.items():
                if key in query and col in latest:
                    val = latest[col]
                    print(f"{col}: {val}")
                    found = True
                    if key != 'aqi':
                        advice = interpret_sensor(col, val)
                        print(f"Safety Advice: {advice}")
            if not found:
                print("Sensor not recognized. Try: CO, NOx, NO2, Winsen, Temperature, Humidity, AQI")

        # ---------------- Health Recommendation ----------------
        elif "health" in query or "recommend" in query or "advice" in query or "go outside" in query:
            found_sensor = False
            for key, col in sensor_map.items():
                if key in query and col != 'aqi':
                    val = latest[col]
                    advice = interpret_sensor(col, val)
                    print(f"{col}: {val} --> {advice}")
                    found_sensor = True
            if not found_sensor:
                aqi = latest['AirQualityIndex']
                print(f"AQI: {aqi}")
                print("Category:", aqi_category(aqi))
                print("Health Advice:", get_health_advice(aqi))

        # ---------------- All Gases / Numeric Sensors ----------------
        elif "gas" in query or "gases" in query or "sensors" in query:
            print("Current Numeric Sensor Levels:")
            for col in numeric_cols:
                print(f"{col}: {latest[col]}")

        # ---------------- Pollution Source ----------------
        elif "source" in query or "pollution" in query:
            print("Predicted Pollution Source:", predict_pollution_source(latest))

        # ---------------- Trend Plot ----------------
        elif "trend" in query or "plot" in query:
            print("Plotting trends for all numeric columns...")
            plt.ion()  # Interactive mode
            plt.figure(figsize=(12,6))
            for col in numeric_cols:
                plt.plot(df[col], label=col)
            plt.title("Trends of All Numeric Features")
            plt.xlabel("Time Index")
            plt.ylabel("Value")
            plt.legend()
            plt.show()
            plt.pause(0.1)  # Allow plot to render without blocking

        else:
            print("Sorry, I didn't understand. Try AQI, gases, source, trend, recommend, or sensor value.")

# ===================== USAGE =====================
# Assuming 'df' is your Pandas DataFrame with columns:
# ['CO(GT)', 'NOx(GT)', 'NO2(GT)', 'Winsen ZPH02', 'Temperature', 'Humidity', 'AirQualityIndex', ...]
# Uncomment below to run chatbot standalone:
# if __name__ == "__main__":
#     df = pd.read_csv("your_data.csv")  # Load your data here
#     chatbot(df)
