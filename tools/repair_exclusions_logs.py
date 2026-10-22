"""Divide the exclusions audit trails that hold other wells' rows (2026-10-21): a dry run unless --write.

    python tools/repair_exclusions_logs.py "data/targeting/sessions/<experiment>.rexp" [...]          # dry run
    python tools/repair_exclusions_logs.py "data/targeting/sessions/<experiment>.rexp" [...] --write  # rewrite

For each well of each experiment: how its exclusions_log.csv divides between the well and the others, whether
every foreign row is still in its owner's own log, and whether replaying the well's own rows gives exactly its
saved exclusions (raman.session.exclusion_log_repair). With --write, each well the plan clears is rewritten:
its own rows stay as exclusions_log.csv, the others move into exclusions_log_foreign.csv, every other member is
copied and checked byte for byte, and the original bundle is kept in wells/_originals_2026-10-21. A refused
well is never written. Close the app first: it must not have any of these wells open.
"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from raman.session import exclusion_log_repair as rep  # noqa: E402

ORIGINALS = "_originals_2026-10-21"


def _report(folder):
    wells = rep.read_experiment(folder)
    plans = rep.plan_experiment(wells)
    lines = [f"== {os.path.basename(os.path.normpath(folder))}"]
    for w, p in plans.items():
        log = wells[w]
        if not log.lines:
            lines.append(f"   {w}: no exclusions log")
            continue
        owners = {}
        for _i, o in p.foreign:
            owners[o] = owners.get(o, 0) + 1
        frm = ", ".join(f"{n} from {o}" for o, n in owners.items()) or "none"
        lines.append(f"   {w}: {len(log.rows)} rows - {len(p.own)} its own, foreign: {frm}")
        if p.foreign:
            lines.append(f"      foreign rows still in their owner's log: "
                         f"{rep.foreign_rows_in_owner_logs(log, p, wells)} of {len(p.foreign)}")
        for i in p.by_sequence:
            lines.append(f"      placed by its neighbours: row {i + 2}: {log.rows[i].strip()}")
        lines.append(f"      replay of its own rows: {len(p.replayed)} excluded; saved: {len(log.excluded)}")
        lines.append("      -> REFUSED, left as it is: " + p.refused if p.refused
                     else ("      -> to repair" if p.needs_repair else "      -> nothing to repair"))
    return wells, plans, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("experiments", nargs="+", help="experiment folders (<name>.rexp)")
    ap.add_argument("--write", action="store_true", help="rewrite the wells the plan clears")
    args = ap.parse_args(argv)
    todo = []
    for folder in args.experiments:
        wells, plans, lines = _report(folder)
        print("\n".join(lines))
        todo += [(folder, wells[w], plans[w]) for w in plans if plans[w].needs_repair]
    if not args.write:
        print(f"\nDry run: {len(todo)} well(s) would be rewritten. Nothing was written.")
        return 0
    others = rep.app_sessions_open()
    if others:
        print(f"Refused: the app is running with a session open (process {', '.join(map(str, others))}). Close it "
              f"first: the open well's next save would write its mixed log back over the repaired bundle.")
        return 3
    need = sum(os.path.getsize(log.path) for _f, log, _p in todo)
    for folder in {f for f, _l, _p in todo}:
        free = shutil.disk_usage(folder).free
        if free < need * 1.1:
            print(f"Refused: {need / 1e9:.2f} GB is needed for the rewritten bundles and only "
                  f"{free / 1e9:.2f} GB is free.")
            return 2
    done, failed = [], []
    for folder, log, plan in todo:
        try:
            out = rep.rewrite_bundle(log, plan, os.path.join(folder, "wells", ORIGINALS))
        except Exception as exc:              # this well is left exactly as it was; the others go on
            print(f"   NOT repaired: {log.path}: {type(exc).__name__}: {exc} - the bundle is unchanged")
            failed.append(log.path)
            continue
        print(f"   rewrote {out['bundle']}: {out['own_rows']} own rows, {out['foreign_rows']} moved to "
              f"{rep.FOREIGN_MEMBER}; {out['members_checked']} other members identical; original kept as "
              f"{out['original_kept_as']}")
        done.append(out)
    print(json.dumps(done, indent=2))
    if failed:
        print(f"{len(failed)} well(s) were not repaired and are unchanged.")
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
