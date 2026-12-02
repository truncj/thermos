"""Prometheus metrics. Existing names and labels are unchanged so Grafana
dashboards keep working."""
from prometheus_client import Counter, Gauge

current_temp_gauge = Gauge("current_temperature", "Temperature in F", labelnames=["room", "heat_status"])
target_temp_gauge = Gauge("target_temperature", "Temperature in F", labelnames=["room", "heat_status"])
heat_status_gauge = Gauge("heat_status", "Heat On/Off Status", labelnames=["room"])
response_time_gauge = Gauge("response_time", "Temp Sensor Response Time (wall clock seconds)", labelnames=["room"])
reset_error_counter = Counter("reset_error_count", "Failed temperature readings", labelnames=["room"])

# New
reading_age_gauge = Gauge("sensor_reading_age_seconds", "Age of the zone's last good reading", labelnames=["room"])
power_cycle_counter = Counter("sensor_power_cycle_count", "Temperature sensor bus power cycles")
