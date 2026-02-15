from flask import Flask, request, jsonify
from flask_cors import CORS
import numpy as np
import os
import torch
import threading
import time
from collections import deque

try:
    import serial
except Exception:
    serial = None

from signal_utils import generate_eeg_signal, add_noise, calculate_snr, bandpass_filter
from model import load_model, denoise_signal
from physionet_stream import PhysioNetStream
from real_eeg_stream import RealEEGStream

app = Flask(__name__)
CORS(app)

SERIAL_PORT = os.environ.get('EEG_SERIAL_PORT', 'COM9')
SERIAL_BAUD = int(os.environ.get('EEG_SERIAL_BAUD', '115200'))
SERIAL_FS = int(os.environ.get('EEG_SERIAL_FS', '256'))
BUFFER_SECONDS = int(os.environ.get('EEG_BUFFER_SECONDS', '20'))

# Global variables
model = None
device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')

# Signal Sources
ACTIVE_SOURCE = 'serial' # 'serial', 'physionet', or 'real_sensor'
physio_stream = PhysioNetStream(subject=1, fs=SERIAL_FS)
real_stream = RealEEGStream(fs=SERIAL_FS)

class SerialStream:
    def __init__(self, port, baud, fs, buffer_seconds=20):
        self.port = port
        self.baud = baud
        self.fs = fs
        self.buffer = deque(maxlen=fs * buffer_seconds)
        self.sample_index = 0
        self.serial = None
        self.active = False
        self.thread = None
        self.reconnector = None
        self.last_sample_time = 0.0
        self.last_error = None
        self.reconnect_interval = 2.0

    def start(self):
        if serial is None:
            self.last_error = "pyserial_missing"
            print("pyserial not installed. Serial streaming disabled.")
            return
        try:
            self.serial = serial.Serial(self.port, self.baud, timeout=0.5)
            self.active = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
            print(f"Serial stream started on {self.port} @ {self.baud} bps")
        except Exception as e:
            print(f"Failed to open serial port {self.port}: {e}")
            self.last_error = str(e)
            self.serial = None

    def start_reconnector(self):
        if self.reconnector and self.reconnector.is_alive():
            return
        self.reconnector = threading.Thread(target=self._reconnect_loop, daemon=True)
        self.reconnector.start()

    def _reconnect_loop(self):
        while True:
            if serial is None:
                time.sleep(self.reconnect_interval)
                continue
            if self.serial is None:
                self.start()
            time.sleep(self.reconnect_interval)

    def _loop(self):
        while self.active and self.serial:
            try:
                line = self.serial.readline().decode(errors='ignore').strip()
                if not line:
                    continue
                # Expecting a single numeric sample per line
                value = float(line)
                self.buffer.append(value)
                self.sample_index += 1
                self.last_sample_time = time.time()
            except Exception:
                continue

    def stop(self):
        self.active = False
        if self.serial:
            try:
                self.serial.close()
            except Exception:
                pass
            self.serial = None

    def get_chunk(self, duration):
        count = int(duration * self.fs)
        if len(self.buffer) < count:
            return None
        data = list(self.buffer)[-count:]
        start_index = self.sample_index - count
        time_axis = [(start_index + i) / self.fs for i in range(count)]
        return time_axis, data

    def send_command(self, command):
        if self.serial:
            try:
                self.serial.write((command + "\n").encode())
            except Exception:
                pass

    def status(self):
        has_pyserial = serial is not None
        connected = False
        reason = None

        if not has_pyserial:
            reason = "pyserial_missing"
        elif self.serial is None:
            reason = "port_closed"
        else:
            connected = (time.time() - self.last_sample_time) < 2.0
            if not connected:
                reason = "no_data"

        return {
            "has_pyserial": has_pyserial,
            "port": self.port,
            "baud": self.baud,
            "fs": self.fs,
            "connected": connected,
            "reason": reason,
            "last_error": self.last_error
        }

serial_stream = SerialStream(SERIAL_PORT, SERIAL_BAUD, SERIAL_FS, BUFFER_SECONDS)

def initialize_model():
    """Load the trained model on startup."""
    global model
    model_path = 'models/eeg_denoiser.pth'
    
    if os.path.exists(model_path):
        try:
            model = load_model(model_path, device)
            print(f"Model loaded successfully from {model_path}")
        except Exception as e:
            print(f"Error loading model: {e}")
            print("Model will need to be trained first.")
    else:
        print(f"Model file not found at {model_path}")
        print("Please train the model first by running: python train_model.py")

def initialize_serial():
    serial_stream.start()
    serial_stream.start_reconnector()

@app.route('/api/generate-signal', methods=['POST'])
def generate_signal():
    """Generate a synthetic EEG signal."""
    try:
        data = request.get_json(silent=True) or {}
        duration = data.get('duration', 5.0)
        sampling_rate = data.get('sampling_rate', 256)
        
        # Generate signal
        eeg_data = generate_eeg_signal(duration, sampling_rate, num_channels=1)
        
        response = {
            'signal': eeg_data['signal'][0].tolist(),
            'time': eeg_data['time'].tolist(),
            'sampling_rate': eeg_data['sampling_rate'],
            'duration': duration
        }
        
        return jsonify(response), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/live-chunk', methods=['POST'])
def live_chunk():
    """Get a live chunk from the active source."""
    try:
        data = request.get_json(silent=True) or {}
        duration = data.get('duration', 0.2)

        chunk = None
        source_name = ACTIVE_SOURCE

        if ACTIVE_SOURCE == 'serial':
            chunk = serial_stream.get_chunk(duration)
        elif ACTIVE_SOURCE == 'physionet':
            chunk = physio_stream.get_chunk(duration)
        else:
            chunk = real_stream.get_chunk(duration)

        if chunk is not None:
            time_axis, signal = chunk
            clean_ref = None

            # If it's research data (PhysioNet), we add noise to demonstrate filtering
            if source_name == 'physionet':
                clean_ref = list(signal)
                signal = add_noise(np.array(signal), noise_type='gaussian', noise_level=0.4).tolist()
            # If it's the Real Sensor, we do NOT add synthetic noise (it has real noise)

            return jsonify({
                'signal': signal,
                'clean_reference': clean_ref,
                'time': time_axis,
                'sampling_rate': SERIAL_FS,
                'duration': duration,
                'source': source_name
            }), 200

        return jsonify({'error': 'no_data', 'source': source_name}), 503
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/set-source', methods=['POST'])
def set_source():
    global ACTIVE_SOURCE
    data = request.json
    new_source = data.get('source', 'serial')
    
    if new_source == 'physionet' and ACTIVE_SOURCE != 'physionet':
        physio_stream.start()
    elif new_source == 'real_sensor' and ACTIVE_SOURCE != 'real_sensor':
        real_stream.start()
    
    # Stopping logic
    if new_source != 'physionet' and ACTIVE_SOURCE == 'physionet':
        physio_stream.stop()
    if new_source != 'real_sensor' and ACTIVE_SOURCE == 'real_sensor':
        real_stream.stop()
        
    ACTIVE_SOURCE = new_source
    return jsonify({'status': 'ok', 'active_source': ACTIVE_SOURCE}), 200

@app.route('/api/noise-burst', methods=['POST'])
def noise_burst():
    """Tell ESP32 to inject noise."""
    try:
        serial_stream.send_command("NOISE")
        return jsonify({'status': 'sent'}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/serial-status', methods=['GET'])
def serial_status():
    return jsonify(serial_stream.status()), 200

@app.route('/api/add-noise', methods=['POST'])
def add_noise_to_signal():
    """Add noise to a clean signal."""
    try:
        data = request.json
        clean_signal = np.array(data['signal'])
        noise_type = data.get('noise_type', 'gaussian')
        noise_level = data.get('noise_level', 0.5)
        
        # Add noise
        noisy_signal = add_noise(clean_signal, noise_type, noise_level)
        
        # Calculate SNR
        snr = calculate_snr(clean_signal, noisy_signal)
        
        response = {
            'noisy_signal': noisy_signal.tolist(),
            'snr': float(snr),
            'noise_type': noise_type,
            'noise_level': noise_level
        }
        
        return jsonify(response), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/filter-signal', methods=['POST'])
def filter_signal():
    """Filter a noisy signal using the DL model."""
    try:
        data = request.get_json(silent=True) or {}
        noisy_signal = np.array(data['noisy_signal'])
        clean_signal = np.array(data.get('clean_signal', []))
        
        # Apply DL filtering unless traditional is requested or model not available
        use_traditional = data.get('use_traditional', False)
        
        if model is not None and not use_traditional:
            filtered_signal = denoise_signal(model, noisy_signal, device)
        else:
            filtered_signal = bandpass_filter(noisy_signal, lowcut=0.5, highcut=40, sampling_rate=256, order=4)
        
        response = {
            'filtered_signal': filtered_signal.tolist(),
        }
        
        # Calculate SNR if clean signal is provided
        if len(clean_signal) > 0:
            # Handle mismatched lengths (e.g., sliding window vs latest chunk)
            clean_len = len(clean_signal)
            if clean_len <= len(noisy_signal):
                # Align to the most recent samples
                noisy_slice = noisy_signal[-clean_len:]
                filtered_slice = filtered_signal[-clean_len:]
                
                snr_before = calculate_snr(clean_signal, noisy_slice)
                snr_after = calculate_snr(clean_signal, filtered_slice)
                snr_improvement = snr_after - snr_before
                
                response['snr_before'] = float(snr_before)
                response['snr_after'] = float(snr_after)
                response['snr_improvement'] = float(snr_improvement)
            else:
                # If clean signal is longer (unlikely), skip metrics for this cycle
                pass
        
        return jsonify(response), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/model-info', methods=['GET'])
def get_model_info():
    """Get information about the model."""
    try:
        model_exists = model is not None
        model_path = 'models/eeg_denoiser.pth'
        model_file_exists = os.path.exists(model_path)
        
        info = {
            'model_loaded': model_exists,
            'model_file_exists': model_file_exists,
            'model_path': model_path,
            'device': str(device),
            'architecture': '1D Convolutional Autoencoder',
            'input_shape': '(batch, 1, 1280)',
            'output_shape': '(batch, 1, 1280)'
        }
        
        if model_exists:
            # Count parameters
            total_params = sum(p.numel() for p in model.parameters())
            trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
            info['total_parameters'] = total_params
            info['trainable_parameters'] = trainable_params
        
        return jsonify(info), 200
    
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint."""
    return jsonify({'status': 'healthy', 'model_loaded': model is not None}), 200

if __name__ == '__main__':
    print("=" * 60)
    print("EEG Signal Filtering - Flask Backend")
    print("=" * 60)

    # Initialize model and serial once
    initialize_model()
    initialize_serial()

    # Run Flask app without reloader to avoid double-opening COM port
    print("\nStarting Flask server on http://localhost:5000")
    print("Press Ctrl+C to stop the server")
    print("=" * 60)

    app.run(debug=True, use_reloader=False, host='0.0.0.0', port=5000)
