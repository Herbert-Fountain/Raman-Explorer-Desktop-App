# Capture the CURRENT focused position (X, Y, Z) from the Video Control and append
# to focus_log.csv. Run once each time the operator has focused a reference cell.
# READ-ONLY w.r.t. the instrument (only reads the live position/Z; moves nothing).
import sys, os, csv
sys.path.insert(0, r"C:\Code\Raman-Explorer-Desktop-App\src")
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass
from raman.targeting.witec_ui_driver import WitecUIDriver

LOG = r"C:\WitecRun\focus_log.csv"

def main():
    d = WitecUIDriver(); d.connect()
    x, y = d.get_sample_xy()
    z = d.get_software_z()
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["idx", "x_um", "y_um", "z_um"])
        # index = current row count
        n = sum(1 for _ in open(LOG)) - 1 if not new else 0
        w.writerow([n, f"{x:.4f}", f"{y:.4f}", f"{z:.4f}"])
    # echo the full log
    rows = list(csv.reader(open(LOG)))[1:]
    print(f"logged point #{len(rows)}: X={x:.1f}  Y={y:.1f}  Z={z:.3f}")
    zs = [float(r[3]) for r in rows]
    if len(zs) >= 2:
        print(f"  focus Z so far: min={min(zs):.2f}  max={max(zs):.2f}  "
              f"spread={max(zs)-min(zs):.2f} um  (over {len(rows)} points)")

if __name__ == "__main__":
    main()
