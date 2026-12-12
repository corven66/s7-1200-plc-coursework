"""Run the bundled offline checks from any working directory."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
jobs = [['check.py', '原始基线.xml', '../原生回读/出入库控制.xml', '复算结果']]
for job in jobs:
    subprocess.run([sys.executable, "-B", "-X", "utf8", *job], cwd=root, check=True)
print("PASS")
