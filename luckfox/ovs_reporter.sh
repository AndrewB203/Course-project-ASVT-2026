#!/bin/sh
# OVS reporter: Luckfox Pico -> backend (телеметрия каждые 5 сек)
URL="http://192.168.137.1:8000/api/device/telemetry"
TOKEN="ovs-device-2026"

while true; do
  TEMP_RAW=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo 0)
  TEMP_C=$((TEMP_RAW / 1000))
  UP=$(cut -d. -f1 /proc/uptime)
  LOAD=$(cut -d' ' -f1 /proc/loadavg)
  PID=$(pidof ovs_power_daemon || echo 0)
  MODE="active"
  [ -f /run/ovs_mode ] && MODE=$(cat /run/ovs_mode)

  JSON="{\"temp_c\":$TEMP_C,\"uptime_s\":$UP,\"load\":$LOAD,\"daemon_pid\":$PID,\"mode\":\"$MODE\"}"
  wget -q -O /dev/null --timeout=5 \
    --header="Content-Type: application/json" \
    --header="X-Device-Token: $TOKEN" \
    --post-data="$JSON" "$URL" 2>/dev/null
  sleep 5
done