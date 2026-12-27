"""Runs bench.py (all tests, all tiers) and then make_report.py, copying all output to results/run_log.txt."""
import os
import runpy
import sys
import traceback
from datetime import datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))
os.makedirs("results", exist_ok=True)
log = open(os.path.join("results", "run_log.txt"), "a", encoding="utf-8", buffering=1)


class Tee:
    def __init__(self, *s):
        self.s = s

    def write(self, x):
        for st in self.s:
            st.write(x)
            st.flush()

    def flush(self):
        for st in self.s:
            st.flush()


sys.stdout = Tee(sys.__stdout__, log)
sys.stderr = Tee(sys.__stderr__, log)
print(f"\n##### run started {datetime.now():%Y-%m-%d %H:%M:%S} #####")
try:
    sys.argv = ["bench.py"] + sys.argv[1:]
    runpy.run_path("bench.py", run_name="__main__")
    print("\n##### benchmarks finished - building Section IV #####")
    sys.argv = ["make_report.py"]
    runpy.run_path("make_report.py", run_name="__main__")
    print(f"\n##### ALL DONE {datetime.now():%H:%M:%S} - open Section_IV_Results_and_Discussion.docx #####")
except SystemExit as e:
    if e.code not in (0, None):
        print(f"\n##### STOPPED: {e.code} #####")
        raise
except BaseException:
    traceback.print_exc()
    print("\n##### ERROR - check the error message above #####")
    sys.exit(1)
