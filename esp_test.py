import serial
import time

# change COM port according to your system
PORT = "COM9"        # Example for Windows
BAUD_RATE = 115200   # Must match ESP32 serial baud rate

try:
    esp32 = serial.Serial(PORT, BAUD_RATE, timeout=1)
    time.sleep(2)  # wait for ESP32 reset

    print("Connected to ESP32...")

    while True:
        if esp32.in_waiting > 0:
            data = esp32.readline().decode('utf-8').strip()
            print("Received:", data)

except serial.SerialException as e:
    print("Error:", e)

except KeyboardInterrupt:
    print("Stopped by user")

finally:
    if 'esp32' in locals() and esp32.is_open:
        esp32.close()
