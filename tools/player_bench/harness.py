"""External harness. The only extra import root contains tests, no game or library code."""

import importlib.util
import os
import runpy
import sys
from pathlib import Path

app = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(app))
sys.path.insert(1, str(app / "vendor/racing"))
if not (app / ".venv").is_dir():
    assert sys.flags.isolated and os.environ["PATH"] == "/no-tools"
    assert all(Path(d).is_relative_to(app) for d in sys.path), sys.path
    absent = "gymnasium gymkhana pandas cv2 matplotlib onnx pygame pyqtgraph PyQt6 torch stable_baselines3"
    for denied in absent.split():
        assert importlib.util.find_spec(denied) is None, denied
    if (app / "launch.py").exists():
        runpy.run_path(str(app / "launch.py"))
    elif not (app / "lib/python3.11/site-packages/numba").exists():
        assert not importlib.util.find_spec("numba") and not importlib.util.find_spec("llvmlite")

sys.path.insert(0, str(Path("harness").resolve()))
task = sys.argv.pop(1)
if __name__ == "__main__":
    runpy.run_module(task, run_name="__main__", alter_sys=True)
