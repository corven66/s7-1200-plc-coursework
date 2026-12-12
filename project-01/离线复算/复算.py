"""Run the bundled offline checks from any working directory."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
jobs = [['check_fb.py', '../原生回读/喷泉控制.xml'], ['check_ob.py', '../原生回读/主程序.xml']]
for job in jobs:
    subprocess.run([sys.executable, "-B", "-X", "utf8", *job], cwd=root, check=True)
print("PASS")
