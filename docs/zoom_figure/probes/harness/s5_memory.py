"""Peak working set for a job. Each job runs in a fresh child so the OS peak belongs to that job. Also compares a sampling thread, and shows why
the OS peak cannot be used inside a long-lived process."""
import os, sys, time, json, subprocess, threading
HERE = os.path.dirname(os.path.abspath(__file__))
DIC = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
FL = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
MB = 1 << 20
if len(sys.argv) > 2 and sys.argv[1] == "child":
    sys.path.insert(0, HERE)
    import psutil, numpy as np
    me = psutil.Process()
    job = sys.argv[2]
    base = me.memory_info()
    samples = {"s5ms": 0, "s50ms": 0}
    stop = [False]

    def sampler(key, dt):
        while not stop[0]:
            samples[key] = max(samples[key], me.memory_info().rss)
            time.sleep(dt)

    ts = [threading.Thread(target=sampler, args=("s5ms", 0.005), daemon=True), threading.Thread(target=sampler, args=("s50ms", 0.05), daemon=True)]
    [t.start() for t in ts]
    t0 = time.perf_counter()
    if job == "alloc1g":
        a = np.ones(1024 * MB, np.uint8)
        time.sleep(0.5)
        del a
    elif job == "spike_short":
        # touched and freed in a few ms
        a = np.ones(150 * MB, np.uint8)
        del a
    elif job == "alloc_untouched":
        a = np.zeros(2048 * MB, np.uint8)  # calloc: not touched, not in working set
        time.sleep(0.2)
        del a
    elif job == "real_whole_dic":
        import tifffile
        a = tifffile.imread(DIC, key=0)
        del a
    elif job == "real_whole_fl":
        import tifffile
        a = tifffile.imread(FL, key=0)
        del a
    elif job == "real_stream_dic":
        import zf_read
        a = zf_read.decimated(DIC, 8)
        del a
    elif job == "real_stream_fl":
        import zf_read
        a = zf_read.decimated(FL, 8, plane=2)
        del a
    dt = time.perf_counter() - t0
    time.sleep(0.05)
    stop[0] = True
    m = me.memory_info()
    print(json.dumps(dict(job=job, secs=round(dt, 2), base_MB=base.rss // MB, os_peak_wset_MB=m.peak_wset // MB, os_peak_private_MB=m.peak_pagefile // MB,
                          sampler_5ms_MB=samples["s5ms"] // MB, sampler_50ms_MB=samples["s50ms"] // MB, end_rss_MB=m.rss // MB)))
    sys.exit(0)

for job in ("alloc1g", "spike_short", "alloc_untouched", "real_stream_dic", "real_whole_dic", "real_stream_fl", "real_whole_fl"):
    r = subprocess.run([sys.executable, "-B", __file__, "child", job], capture_output=True, text=True, timeout=300)
    print(r.stdout.strip() or r.stderr[-400:], flush=True)

# Inside one process the OS peak never comes back down.
import psutil, numpy as np
me = psutil.Process()
print("one process: start peak", me.memory_info().peak_wset // MB)
a = np.ones(800 * MB, np.uint8)
del a
p1 = me.memory_info().peak_wset // MB
print("  after an 800 MB job, peak", p1)
b = np.ones(100 * MB, np.uint8)
del b
print("  after a 100 MB job, peak", me.memory_info().peak_wset // MB, "(unchanged, so it cannot score the second job)")
