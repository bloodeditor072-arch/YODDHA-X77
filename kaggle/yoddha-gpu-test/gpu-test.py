import os, sys, shutil, subprocess
print("========== YODDHA X77 KAGGLE GPU TEST ==========")
print("Python:", sys.version)
print("Disk free:", shutil.disk_usage("/kaggle/working").free // (1024**3), "GB")

try:
    import torch
    print("PyTorch:", torch.__version__)
    print("CUDA available:", torch.cuda.is_available())
    if torch.cuda.is_available():
        print("GPU count:", torch.cuda.device_count())
        for i in range(torch.cuda.device_count()):
            print("GPU", i, ":", torch.cuda.get_device_name(i))
            print("VRAM GB:", round(torch.cuda.get_device_properties(i).total_memory / 1024**3, 2))
        x = torch.randn((4096, 4096), device="cuda")
        y = x @ x
        torch.cuda.synchronize()
        print("CUDA MATRIX TEST: PASS", tuple(y.shape))
    else:
        print("CUDA MATRIX TEST: FAIL - GPU unavailable")
except Exception as e:
    print("PYTORCH/CUDA ERROR:", repr(e))

try:
    r = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True)
    print("FFMPEG:", r.stdout.splitlines()[0] if r.returncode == 0 else "NOT FOUND")
except Exception as e:
    print("FFMPEG ERROR:", repr(e))

print("========== TEST FINISHED ==========")
