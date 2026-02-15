import mne
import numpy as np
import threading
import time
from collections import deque

class PhysioNetStream:
    """
    A standalone class to handle real-world EEG playback from PhysioNet.
    This mimics the SerialStream interface but uses authentic clinical data.
    """
    def __init__(self, subject=1, fs=256, buffer_seconds=20):
        self.subject = subject
        self.fs = fs
        self.buffer = deque(maxlen=fs * buffer_seconds)
        self.sample_index = 0
        self.is_active = False
        self.thread = None
        self.raw_data = None
        self.current_pos = 0

    def load_data(self):
        """Pre-load the authentic data from PhysioNet."""
        try:
            print(f"Loading PhysioNet data for Subject {self.subject}...")
            # Load Task 1 (Baseline, eyes open)
            raw_fnames = mne.datasets.eegbci.load_data(self.subject, [1])
            raw = mne.io.read_raw_edf(raw_fnames[0], preload=True, verbose=False)
            
            # Match our project's sampling rate
            raw.resample(self.fs)
            
            # Flatten the first channel and normalize it to match our AI training scale
            data = raw.get_data(picks=[0]).flatten()
            self.raw_data = (data - np.mean(data)) / (np.std(data) + 1e-9)
            self.raw_data = self.raw_data * 0.7 # Scaling for consistency
            
            print(f"Successfully loaded {len(self.raw_data)} samples of real EEG.")
            return True
        except Exception as e:
            print(f"Error loading PhysioNet data: {e}")
            return False

    def start(self):
        if self.raw_data is None:
            if not self.load_data():
                return
        
        self.is_active = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        print("PhysioNet Playback Engine Started.")

    def stop(self):
        self.is_active = False

    def _loop(self):
        """A simple loop that feeds the buffer at the correct sampling rate."""
        interval = 1.0 / self.fs
        while self.is_active:
            val = self.raw_data[self.current_pos]
            self.buffer.append(val)
            self.sample_index += 1
            
            # Loop the data
            self.current_pos = (self.current_pos + 1) % len(self.raw_data)
            
            # Control the timing
            time.sleep(interval)

    def get_chunk(self, duration):
        count = int(duration * self.fs)
        if len(self.buffer) < count:
            return None
        data = list(self.buffer)[-count:]
        start_index = self.sample_index - count
        time_axis = [(start_index + i) / self.fs for i in range(count)]
        return time_axis, data
