import os
import numpy as np
import torch
import matplotlib.pyplot as plt
from model import load_model, denoise_signal
from signal_utils import add_noise, calculate_snr
from physionet_stream import PhysioNetStream

def calculate_emse(clean, denoised):
    """Calculate Excess Mean Square Error as per the base paper."""
    error = clean - denoised
    mse = np.mean(error**2)
    with np.errstate(divide='ignore'):
        emse_db = 10 * np.log10(mse + 1e-12)
    return emse_db

def run_scientific_validation(model_path='models/eeg_denoiser.pth', num_subjects=5):
    print(f"=== STARTING MULTI-SUBJECT SCIENTIFIC VALIDATION (Subjects 1-{num_subjects}) ===")
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    
    if not os.path.exists(model_path):
        print(f"ERROR: Model file {model_path} not found. Train it first!")
        return
        
    model = load_model(model_path, device)
    
    results = []
    
    for sub_id in range(1, num_subjects + 1):
        try:
            print(f"\nProcessing PhysioNet Subject S{sub_id:03d}...")
            stream = PhysioNetStream(subject=sub_id)
            if not stream.load_data():
                continue
            
            # Use a consistent 5-second slice for comparison
            fs = stream.fs
            count = int(5.0 * fs)
            clean_signal = stream.raw_data[:count]
            time = np.linspace(0, 5.0, count)
            
            # Add Artifacts (Challenging Environment: noise_level 2.5)
            noisy_emg = add_noise(clean_signal, noise_type='mixed', noise_level=2.5)
            
            # Apply AI Algorithm
            denoised_signal = denoise_signal(model, noisy_emg, device)
            
            # Calculate Metrics
            snr_before = calculate_snr(clean_signal, noisy_emg)
            snr_after = calculate_snr(clean_signal, denoised_signal)
            snri = snr_after - snr_before
            emse = calculate_emse(clean_signal, denoised_signal)
            
            results.append({
                'id': f"S{sub_id:03d}",
                'snr_pre': snr_before,
                'snr_post': snr_after,
                'snri': snri,
                'emse': emse
            })
            
            # Generate one plot for the first subject as a reference
            if sub_id == 1:
                plt.figure(figsize=(10, 8))
                plt.subplot(3,1,1); plt.plot(time, noisy_emg, 'r', label='Noisy'); plt.title('Contaminated EEG'); plt.legend()
                plt.subplot(3,1,2); plt.plot(time, denoised_signal, 'b', label='AI Filtered'); plt.title('Enhanced EEG (CNN-DAE)'); plt.legend()
                plt.subplot(3,1,3); plt.plot(time, clean_signal-denoised_signal, 'g', label='Error'); plt.title('Residual Error'); plt.legend()
                plt.tight_layout()
                plt.savefig('research_results_plot.png', dpi=300)

        except Exception as e:
            print(f"Error processing subject {sub_id}: {e}")

    # 5. Print Final Comparison Table (For PPT/Thesis)
    print("\n" + "="*75)
    print(f"{'Subject ID':<12} | {'SNR Pre (dB)':<12} | {'SNR Post (dB)':<12} | {'SNRI (dB)':<10} | {'EMSE (dB)':<10}")
    print("-" * 75)
    for r in results:
        print(f"{r['id']:<12} | {r['snr_pre']:>12.4f} | {r['snr_post']:>12.4f} | {r['snri']:>10.4f} | {r['emse']:>10.4f}")
    
    # Calculate Averages
    avg_snri = np.mean([r['snri'] for r in results])
    avg_emse = np.mean([r['emse'] for r in results])
    print("-" * 75)
    print(f"{'AVERAGE':<12} | {'-':<12} | {'-':<12} | {avg_snri:>10.4f} | {avg_emse:>10.4f}")
    print("="*75)

    # Save Table Data to a file for Kimi/PPT
    with open('research_comparison_table.txt', 'w') as f:
        f.write("MULTI-SUBJECT COMPARATIVE PERFORMANCE (PHYSIONET EEGMMIDB)\n")
        f.write("="*75 + "\n")
        f.write(f"{'Subject ID':<12} | {'SNR Pre':<8} | {'SNR Post':<8} | {'SNRI':<8} | {'EMSE':<8}\n")
        for r in results:
            f.write(f"{r['id']:<12} | {r['snr_pre']:>8.2f} | {r['snr_post']:>8.2f} | {r['snri']:>8.2f} | {r['emse']:>8.2f}\n")
        f.write("-" * 75 + "\n")
        f.write(f"PROPOSED CNN-DAE AVERAGE SNRI: {avg_snri:.4f} dB\n")
        f.write(f"PROPOSED CNN-DAE AVERAGE EMSE: {avg_emse:.4f} dB\n")

if __name__ == "__main__":
    run_scientific_validation()
