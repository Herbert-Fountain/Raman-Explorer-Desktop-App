"""Throwaway: print Stage 4a cell summary in human-friendly form."""
import yaml
from pathlib import Path

p = Path(r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\processed\huh7_singlecell_5_26_26\cells_log.yaml")
log = yaml.safe_load(p.read_text())

print("=== Stage 4a results ===")
print()
print(f"Total DAPI markers detected: {log['n_dapi_markers']}")
print(f"Cells after filtering:       {log['n_cells_after_filtering']}")
print(f"Segmentation method:         {log['seg_method']}")
print()
print("Cells by scan_class:")
for k, v in log["cells_by_class"].items():
    print(f"  {k:<10} {v}")
print()
print("Raman pixels per cell (in-scan only):")
for k, v in log["raman_px_per_cell"].items():
    print(f"  {k:<8} {v}")
