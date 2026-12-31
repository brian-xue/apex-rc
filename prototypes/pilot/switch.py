"""As root on the computer itself: gives the simulations of a measured game another priority every few seconds, in random order, and writes down when. All else stays as it is.
So every arm sees the same race, the same load and the same host.    switch.py <container> <folder> <seconds of a block> <arm> [<arm> ...]
An arm: nice, or nice/slice in ms, as in  0  -5  -5/1    CLOCK_MONOTONIC, like the ticks."""
import ctypes, json, os, pathlib, random, struct, subprocess, sys, time
name, to, block, arms = sys.argv[1], pathlib.Path(sys.argv[2]), float(sys.argv[3]), sys.argv[4:]
to.mkdir(parents=True, exist_ok=True); libc = ctypes.CDLL(None, use_errno=True); SET = {"x86_64": 314, "aarch64": 274}[os.uname().machine]
def give(tid, nice, slice_ms):
    a = struct.pack("IIQiIQQQ", 48, 0, 0, nice, 0, int(slice_ms * 1e6), 0, 0)  # SCHED_OTHER; sched_runtime is the slice that it asks for (Linux 6.12), 0: the usual one
    if libc.syscall(SET, tid, a, 0): return os.strerror(ctypes.get_errno())
def get(tid):
    b = ctypes.create_string_buffer(56)
    libc.syscall(SET + 1, tid, b, 56, 0); z = struct.unpack("IIQiIQQQ", b.raw[:48]); return dict(policy=z[1], nice=z[3], runtime=z[5])
top = None
while not top:
    top = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", name], capture_output=True, text=True).stdout.strip(); time.sleep(0.5)
group = pathlib.Path(f"/sys/fs/cgroup/system.slice/docker-{top}.scope")
def simulations():
    """Children of the measured service that were started like it, but are neither the builder (idle) nor the packer (nice 5)."""
    z = {}
    for p in group.joinpath("cgroup.procs").read_text().split():
        try: z[p] = (pathlib.Path(f"/proc/{p}/cmdline").read_bytes().decode(), pathlib.Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except OSError: pass
    service = [p for p, (c, _) in z.items() if "import inside" in c]
    return [p for p, (c, parent) in z.items() if "spawn_main" in c and parent in service and os.sched_getscheduler(int(p)) == 0 and os.getpriority(os.PRIO_PROCESS, int(p)) != 5]
out, order = (to / "blocks.jsonl").open("w", buffering=1), []
r = random.Random(1); seen = set()
while group.exists():
    t = time.monotonic()
    try: them = simulations()
    except OSError: break
    if len(them) < 2: time.sleep(1); continue
    if not order: order = r.sample(arms, len(arms))
    arm = order.pop(); nice, _, s = arm.partition("/"); errors = set()
    for p in them:
        for tid in os.listdir(f"/proc/{p}/task"):
            try: errors.add(give(int(tid), int(nice), float(s or 0)))
            except OSError: pass
    try: got = get(int(them[0]))
    except Exception: got = None
    out.write(json.dumps(dict(t=time.monotonic(), arm=arm, pids=them, errors=[e for e in errors if e], got=got)) + "\n")
    time.sleep(max(0, t + block - time.monotonic()))
