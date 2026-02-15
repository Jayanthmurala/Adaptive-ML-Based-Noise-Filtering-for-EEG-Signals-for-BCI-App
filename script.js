/**
 * NEUROPULSE EEG MONITOR
 * Live + Filtered (delayed) display
 */

const CONFIG = {
    SAMPLING_RATE: 256,
    CHUNK_DURATION: 0.2,
    BUFFER_SECONDS: 12,
    LAG_CHUNKS: 3,
    NOISE_LEVEL: 0.0,
    DISPLAY_SMOOTH: 3,
    Y_RANGE: 3.5
};

class SignalEngine {
    constructor() {
        this.isActive = true;
        this.hasSerial = true;
        this.buffer = {
            time: [],
            raw: [],
            filteredTime: [],
            filtered: []
        };
        this.filteredQueue = [];
        this.globalTime = 0;
        this.filteredTime = 0;
        this.listeners = [];
        this.noiseMultiplier = 1.0;
        this.filterMode = 'ai'; // 'ai' or 'traditional'
        this.loop();
    }

    subscribe(callback) { this.listeners.push(callback); }
    emit(data) { this.listeners.forEach(cb => cb(data)); }

    injectNoiseBurst() {
        this.noiseMultiplier = 6.0;
        setTimeout(() => this.noiseMultiplier = 1.0, 2000);
    }

    async loop() {
        if (!this.isActive) return;
        const start = performance.now();
        try { await this.cycle(); } catch (e) { console.warn(e); }
        const elapsed = performance.now() - start;
        const nextDelay = Math.max(0, 200 - elapsed);
        setTimeout(() => this.loop(), nextDelay);
    }

    async cycle() {
        const t0 = performance.now();
        const res = await fetch('http://localhost:5000/api/live-chunk', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                duration: CONFIG.CHUNK_DURATION,
                sampling_rate: CONFIG.SAMPLING_RATE
            })
        });

        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            if (data && data.error === 'no_serial_data') {
                this.hasSerial = false;
                this.emit({ noSerialData: true });
                return;
            }
            throw new Error('Signal generation failed');
        }
        const data = await res.json();
        this.hasSerial = true;

        const noisy = data.signal;
        const clean_ref = data.clean_reference || data.signal;
        const newTime = this.normalizeTimeAxis(data.time);

        this.appendToBuffer(newTime, noisy, this.buffer.time, this.buffer.raw);

        const filteredResult = await this.filterSignal(noisy, clean_ref);
        const filteredLatency = filteredResult.latencyMs;

        this.filteredQueue.push({ time: newTime, filtered: filteredResult.signal });
        if (this.filteredQueue.length > CONFIG.LAG_CHUNKS) {
            const delayed = this.filteredQueue.shift();
            this.appendToBuffer(delayed.time, delayed.filtered, this.buffer.filteredTime, this.buffer.filtered);
            if (delayed.time.length > 0) this.filteredTime = delayed.time[delayed.time.length - 1];
        }

        const liveLatency = Math.round(performance.now() - t0);

        const snr = this.calculateSNR(clean_ref, noisy);
        const spectrum = this.mockSpectrum();

        this.emit({
            snr,
            spectrum,
            latencyLive: liveLatency,
            latencyFiltered: filteredLatency
        });
    }

    appendToBuffer(timeArr, signalArr, timeBuffer, signalBuffer) {
        const maxPoints = CONFIG.BUFFER_SECONDS * CONFIG.SAMPLING_RATE;
        timeBuffer.push(...timeArr);
        signalBuffer.push(...signalArr);
        if (timeBuffer.length > maxPoints) timeBuffer.splice(0, timeBuffer.length - maxPoints);
        if (signalBuffer.length > maxPoints) signalBuffer.splice(0, signalBuffer.length - maxPoints);
    }

    clearBuffers() {
        this.buffer.time = [];
        this.buffer.raw = [];
        this.buffer.filteredTime = [];
        this.buffer.filtered = [];
        this.filteredQueue = [];
        this.filteredTime = 0;
    }

    normalizeTimeAxis(timeArr) {
        if (!timeArr || timeArr.length === 0) return [];
        const first = timeArr[0];
        const last = timeArr[timeArr.length - 1];
        const looksRelative = first < 1.0 && last <= (first + CONFIG.CHUNK_DURATION + 0.5);

        let aligned = timeArr;
        if (looksRelative) {
            aligned = timeArr.map(t => t + this.globalTime);
        }

        if (aligned.length > 0) {
            this.globalTime = aligned[aligned.length - 1];
        }
        return aligned;
    }

    async filterSignal(noisy, clean) {
        const t0 = performance.now();
        try {
            const res = await fetch('http://localhost:5000/api/filter-signal', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    noisy_signal: noisy,
                    clean_signal: clean,
                    use_traditional: this.filterMode === 'traditional'
                })
            });
            if (!res.ok) throw new Error('Filter failed');
            const data = await res.json();
            return {
                signal: data.filtered_signal || this.movingAverage(noisy, 5),
                latencyMs: Math.round(performance.now() - t0)
            };
        } catch (e) {
            return {
                signal: this.movingAverage(noisy, 5),
                latencyMs: Math.round(performance.now() - t0)
            };
        }
    }

    movingAverage(values, windowSize) {
        const result = [];
        let sum = 0;
        for (let i = 0; i < values.length; i++) {
            sum += values[i];
            if (i >= windowSize) sum -= values[i - windowSize];
            const denom = i < windowSize ? i + 1 : windowSize;
            result.push(sum / denom);
        }
        return result;
    }

    smoothForDisplay(values) {
        if (CONFIG.DISPLAY_SMOOTH <= 1) return values;
        return this.movingAverage(values, CONFIG.DISPLAY_SMOOTH);
    }

    calculateSNR(clean, noisy) {
        let signalPower = 0;
        let noisePower = 0;
        for (let i = 0; i < clean.length; i++) {
            signalPower += clean[i] * clean[i];
            const n = noisy[i] - clean[i];
            noisePower += n * n;
        }
        const snr = 10 * Math.log10((signalPower + 1e-9) / (noisePower + 1e-9));
        return snr;
    }

    mockSpectrum() {
        return {
            'Delta': Math.random(),
            'Theta': Math.random(),
            'Alpha': this.noiseMultiplier > 2 ? 0.1 : Math.random() * 2,
            'Beta': this.noiseMultiplier > 2 ? 5.0 : Math.random(),
            'Gamma': Math.random() * 0.5
        };
    }
}

class GraphController {
    constructor(engine) {
        this.engine = engine;
        this.markers = [];
        this.waterfallData = Array(50).fill(0).map(() => Array(5).fill(0));
        this.initPlots();
        this.animate();
    }

    addMarker() {
        const now = this.engine.globalTime;
        this.markers.push({
            type: 'line', x0: now, x1: now,
            y0: 0, y1: 1, xref: 'x', yref: 'paper',
            line: { color: '#ff4d4d', width: 2, dash: 'dot' }
        });
        if (this.markers.length > 6) this.markers.shift();
    }

    initPlots() {
        this.initSinglePlot('plot-live', '#2ef2a3', 'RAW');
        this.initSinglePlot('plot-filtered', '#5ac8ff', 'FILTERED');
        this.initWaterfall();
    }

    initWaterfall() {
        const data = [{
            z: this.waterfallData,
            x: ['DELTA', 'THETA', 'ALPHA', 'BETA', 'GAMMA'],
            type: 'heatmap',
            colorscale: [
                [0, '#0d1621'],
                [0.2, '#1a3a5a'],
                [0.5, '#2ef2a3'],
                [0.8, '#ffd600'],
                [1.0, '#ff4d4d']
            ],
            showscale: false
        }];

        const layout = {
            paper_bgcolor: 'rgba(0,0,0,0)',
            plot_bgcolor: 'rgba(0,0,0,0)',
            margin: { t: 5, r: 10, b: 30, l: 45 },
            xaxis: { side: 'bottom', color: '#7a8796', fixedrange: true },
            yaxis: { visible: false, fixedrange: true }
        };

        Plotly.newPlot('plot-waterfall', data, layout, { displayModeBar: false, responsive: true });
    }

    initSinglePlot(containerId, color, label) {
        const trace = {
            x: [0],
            y: [0],
            type: 'scattergl',
            mode: 'lines',
            line: { color, width: 1.5 },
            name: label
        };

        const layout = {
            paper_bgcolor: 'rgba(0,0,0,0)',
            plot_bgcolor: 'rgba(0,0,0,0)',
            margin: { t: 20, r: 10, b: 30, l: 45 },
            showlegend: false,
            xaxis: { showgrid: true, gridcolor: '#1b2430', color: '#7a8796' },
            yaxis: { showgrid: true, gridcolor: '#1b2430', range: [-5, 5], fixedrange: true, color: '#7a8796' },
            shapes: []
        };

        Plotly.newPlot(containerId, [trace], layout, { displayModeBar: false, responsive: true });
    }

    animate() {
        requestAnimationFrame(() => this.animate());
        if (!this.engine.hasSerial) return;
        if (this.engine.buffer.time.length < 10) return;

        const nowLive = this.engine.globalTime;
        const windowSec = 10;
        const liveRange = [nowLive - windowSec, nowLive];

        const liveY = this.engine.smoothForDisplay(this.engine.buffer.raw);
        Plotly.update('plot-live',
            { x: [this.engine.buffer.time], y: [liveY] },
            { 'xaxis.range': liveRange, 'yaxis.range': [-CONFIG.Y_RANGE, CONFIG.Y_RANGE], shapes: this.markers }
        );

        const nowFiltered = this.engine.filteredTime || nowLive;
        const filteredRange = [nowFiltered - windowSec, nowFiltered];

        const filteredY = this.engine.smoothForDisplay(this.engine.buffer.filtered);
        Plotly.update('plot-filtered',
            { x: [this.engine.buffer.filteredTime], y: [filteredY] },
            { 'xaxis.range': filteredRange, 'yaxis.range': [-CONFIG.Y_RANGE, CONFIG.Y_RANGE], shapes: this.markers }
        );

        // Update Waterfall if ready
        if (this.engine.latestSpectrum) {
            const row = [
                this.engine.latestSpectrum.Delta,
                this.engine.latestSpectrum.Theta,
                this.engine.latestSpectrum.Alpha,
                this.engine.latestSpectrum.Beta,
                this.engine.latestSpectrum.Gamma
            ];
            this.waterfallData.push(row);
            if (this.waterfallData.length > 50) this.waterfallData.shift();

            Plotly.restyle('plot-waterfall', { z: [this.waterfallData] });
            this.engine.latestSpectrum = null; // Clear to prevent double update
        }
    }
}

class UIManager {
    constructor(engine, graph) {
        this.engine = engine;
        this.graph = graph;
        this.activeSource = 'serial';
        this.bindEvents();
        this.engine.subscribe(data => this.render(data));
        this.updateTime();
        this.pollSerialStatus();
    }

    bindEvents() {
        document.getElementById('btn-mark').addEventListener('click', () => {
            this.graph.addMarker();
        });

        document.getElementById('btn-interfere').addEventListener('click', () => {
            this.engine.injectNoiseBurst();
            fetch('http://localhost:5000/api/noise-burst', { method: 'POST' }).catch(() => { });
        });

        document.getElementById('btn-source').addEventListener('click', async () => {
            let next = 'serial';
            if (this.activeSource === 'serial') next = 'physionet';
            else if (this.activeSource === 'physionet') next = 'real_sensor';
            else next = 'serial';

            const res = await fetch('http://localhost:5000/api/set-source', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ source: next })
            });
            if (res.ok) {
                this.activeSource = next;
                const labels = { 'serial': 'ESP32', 'physionet': 'PHYSIONET', 'real_sensor': 'HEADSET' };
                const ids = { 'serial': 'ID: 492-04-X', 'physionet': 'ID: PHYSIONET-S001', 'real_sensor': 'ID: LIVE-USER' };

                document.getElementById('btn-source').textContent = `SOURCE: ${labels[next]}`;
                document.getElementById('subject-id').textContent = ids[next];
                this.engine.clearBuffers();
            }
        });

        document.getElementById('btn-toggle-filter').addEventListener('click', () => {
            const current = this.engine.filterMode;
            this.engine.filterMode = current === 'ai' ? 'traditional' : 'ai';

            const label = document.getElementById('filter-mode-label');
            const btn = document.getElementById('btn-toggle-filter');

            if (this.engine.filterMode === 'ai') {
                label.textContent = 'AI/DAE';
                btn.textContent = 'SWITCH TO TRADITIONAL';
            } else {
                label.textContent = 'BUTTERWORTH';
                btn.textContent = 'SWITCH TO AI';
            }
        });
    }

    render(data) {
        if (data.noSerialData) {
            this.engine.clearBuffers();
            document.getElementById('val-snr').textContent = '--';
            document.getElementById('val-nsr').textContent = '--';
            document.getElementById('latency-live').textContent = 'Latency: -- ms';
            document.getElementById('latency-filtered').textContent = 'Latency: -- ms';
            document.getElementById('val-band').textContent = '--';
            document.getElementById('val-state').textContent = 'NO DATA';
            return;
        }
        document.getElementById('val-snr').textContent = data.snr.toFixed(1);
        const noiseRatio = Math.pow(10, -data.snr / 10);
        document.getElementById('val-nsr').textContent = noiseRatio.toFixed(3);
        document.getElementById('latency-live').textContent = `Latency: ${data.latencyLive} ms`;
        document.getElementById('latency-filtered').textContent = `Latency: ${data.latencyFiltered} ms`;

        if (data.spectrum) {
            this.engine.latestSpectrum = data.spectrum; // For waterfall
            let pwrMax = 0; let dom = '';
            for (let [k, v] of Object.entries(data.spectrum)) {
                document.getElementById(`pwr-${k.toLowerCase()}`).textContent = v.toFixed(2);
                if (v > pwrMax) { pwrMax = v; dom = k; }
            }
            document.getElementById('val-band').textContent = dom.toUpperCase();

            // Update Brain Map
            this.updateBrainMap(dom);

            let state = 'IDLE';
            if (data.snr < 0) state = 'ARTIFACT';
            else if (dom === 'Alpha') state = 'RELAXED';
            else if (dom === 'Beta') state = 'FOCUSED';

            const el = document.getElementById('val-state');
            el.textContent = state;
            el.style.color = state === 'ARTIFACT' ? '#ff4d4d' : '#ffffff';
        }
    }

    updateBrainMap(dom) {
        // Reset all
        document.querySelectorAll('.brain-region').forEach(el => {
            el.className = 'brain-region';
        });

        const mapping = {
            'Alpha': 'brain-occipital', // Alpha is typically posterior (Visual)
            'Beta': 'brain-frontal',    // Beta is often frontal (Cognitive)
            'Theta': 'brain-central',   // Theta often central (Meditation/Flow)
            'Delta': 'brain-parietal'   // Delta (Sleep/Deep activity)
        };

        const targetId = mapping[dom];
        if (targetId) {
            const el = document.getElementById(targetId);
            el.classList.add(`active-${dom.toLowerCase()}`);
        }
    }

    updateTime() {
        setInterval(() => {
            const d = new Date();
            document.getElementById('time-display').textContent = d.toLocaleTimeString();
        }, 1000);
    }

    pollSerialStatus() {
        const el = document.getElementById('serial-status');
        const update = async () => {
            try {
                const res = await fetch('http://localhost:5000/api/serial-status');
                if (!res.ok) throw new Error('status');
                const data = await res.json();

                if (!data.has_pyserial) {
                    el.textContent = 'ESP32: PYserial MISSING';
                    el.className = 'status-pill status-warn';
                    this.engine.hasSerial = false;
                } else if (data.connected) {
                    el.textContent = `ESP32: CONNECTED (${data.port})`;
                    el.className = 'status-pill status-ok';
                    this.engine.hasSerial = true;
                } else {
                    const detail = data.last_error ? ` / ${data.last_error}` : '';
                    el.textContent = `ESP32: DISCONNECTED (${data.reason || 'no_data'}${detail})`;
                    el.className = 'status-pill status-bad';
                    this.engine.hasSerial = false;
                }
            } catch (e) {
                el.textContent = 'ESP32: STATUS ERROR';
                el.className = 'status-pill status-warn';
                this.engine.hasSerial = false;
            }
        };
        update();
        setInterval(update, 1000);
    }
}

const sys = new SignalEngine();
const graph = new GraphController(sys);
const ui = new UIManager(sys, graph);
