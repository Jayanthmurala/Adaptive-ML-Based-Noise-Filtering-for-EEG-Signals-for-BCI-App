import brainflow
from brainflow.board_shim import BoardShim, BrainFlowInputParams, BoardIds
import threading
import time
from collections import deque
import numpy as np

class RealEEGStream:
    """
    A BrainFlow-based driver for authentic EEG headsets.
    Supports almost all commercial boards available (OpenBCI, Muse, etc.).
    """
    def __init__(self, board_id=BoardIds.SYNTHETIC_BOARD, fs=256, buffer_seconds=20):
        self.board_id = board_id
        self.fs = fs
        self.params = BrainFlowInputParams()
        # Default settings - can be overridden for specific hardware (e.g. COM port)
        self.params.serial_port = "" 
        
        self.board = None
        self.buffer = deque(maxlen=fs * buffer_seconds)
        self.sample_index = 0
        self.is_active = False
        self.thread = None

    def start(self):
        """Initialize the board and start capturing."""
        try:
            print(f"Initializing BrainFlow Board ID: {self.board_id}...")
            # BoardShim.enable_dev_board_logger() # Optional debugging
            self.board = BoardShim(self.board_id, self.params)
            self.board.prepare_session()
            self.board.start_stream()
            
            self.is_active = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()
            print(f"Real-Time Headset Driver Started (Board ID: {self.board_id})")
            return True
        except Exception as e:
            print(f"Failed to start BrainFlow session: {e}")
            return False

    def stop(self):
        """Safely release the board hardware."""
        self.is_active = False
        if self.board and self.board.is_prepared():
            self.board.stop_stream()
            self.board.release_session()
            print("Real-Time Headset Session Closed.")

    def _loop(self):
        """Continuously pull data from the hardware buffer."""
        # BrainFlow has its own high-speed internal buffer.
        # We just need to pull from it frequently.
        eeg_channels = BoardShim.get_eeg_channels(self.board_id)
        # We take the first channel for our single-channel AI demo
        target_channel = eeg_channels[0]
        
        while self.is_active:
            data = self.board.get_board_data()
            if data.any():
                # Extract first EEG channel
                eeg_data = data[target_channel]
                for val in eeg_data:
                    # Basic normalization (BrainFlow data is often in microvolts)
                    # We scale it to match our model's expected range (~ -2 to 2)
                    norm_val = val / 100.0 if self.board_id != BoardIds.SYNTHETIC_BOARD else val
                    self.buffer.append(norm_val)
                    self.sample_index += 1
            
            time.sleep(0.01) # Poll every 10ms

    def get_chunk(self, duration):
        count = int(duration * self.fs)
        if len(self.buffer) < count:
            return None
        data = list(self.buffer)[-count:]
        start_index = self.sample_index - count
        time_axis = [(start_index + i) / self.fs for i in range(count)]
        return time_axis, data
