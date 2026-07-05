"""Quick session-zip inspector.

Answers the one question that matters when the spectral viewer is empty after a
reopen: does this saved session actually contain the bundled Raman analysis
(band_results.npz), or only a (possibly-stale) external-path reference / nothing?

Usage:
    python tools/inspect_session.py "C:\\path\\to\\your_session.zip"
"""
import json
import os
import sys
import zipfile


def main(path):
    if not os.path.exists(path):
        print(f"No such file: {path}")
        return 1
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        man = json.loads(z.read("manifest.json").decode("utf-8"))
    disp = man.get("display") or {}
    hashes = man.get("entry_hashes") or {}
    print(f"Session: {path}")
    print(f"  band_results.npz BUNDLED in zip  : {'band_results.npz' in names}")
    print(f"  entry_hashes has band_results    : {'band_results.npz' in hashes}")
    print(f"  external band_results_npz ref    : {disp.get('band_results_npz')}")
    print(f"  measured_ids (collected cells)   : {len(disp.get('measured_ids') or [])}")
    print(f"  bands_collected                  : {disp.get('bands_collected')}")
    print(f"  schema_version                   : {man.get('schema_version')}")
    print(f"  all entries                      : {sorted(names)}")
    print()
    if "band_results.npz" in names:
        print("=> Raman data IS bundled. If the viewer is still empty, that's a "
              "restore/display bug — tell me.")
    elif disp.get("band_results_npz"):
        ext = disp.get("band_results_npz")
        print("=> No bundle, only an external path reference:")
        print(f"   {ext}")
        print(f"   exists now? {os.path.exists(ext)}")
        print("   (This session was saved by OLDER code, before Raman was bundled "
              "in the zip.)")
    else:
        print("=> This session has NO Raman analysis saved at all (band_results was "
              "None when it was saved). 'no Raman yet' is correct for it.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('usage: python tools/inspect_session.py "<session.zip>"')
        sys.exit(1)
    sys.exit(main(sys.argv[1]))
