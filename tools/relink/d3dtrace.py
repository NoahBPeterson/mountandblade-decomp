#!/usr/bin/env python3
"""d3dtrace.py: run an exe from the game folder under CrossOver with a +d3d9 trace, press Play, wait, end it.

usage: d3dtrace.py EXE OUT.log [--secs N] [--max-mb N]

EXE is copied into the game folder as mb_trace.exe (the original exe is never touched); the trace is CrossOver's
--cx-log output. Compare two traces with the draw/texture summary at the end of the log (or tools of your choice).
"""
import argparse, os, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools", "relink"))
sys.path.insert(0, os.path.join(ROOT, "tools", "hybrid"))
GAME_WIN = r"C:\Program Files (x86)\Steam\steamapps\common\Mount and Blade" + "\\"
COPY = "mb_trace.exe"


def procs():
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    return [(int(l.split(None, 1)[0]), l.split(None, 1)[1]) for l in out.splitlines() if len(l.split(None, 1)) == 2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("exe")
    ap.add_argument("out")
    ap.add_argument("--secs", type=int, default=120)
    ap.add_argument("--max-mb", type=int, default=2000, help="end the run early once the log reaches this size")
    a = ap.parse_args()
    import crashrun as C
    import capture as K
    game = os.path.join(ROOT, "game")
    shutil.copyfile(a.exe, os.path.join(game, COPY))
    out = os.path.abspath(a.out)
    p = subprocess.Popen([C.CX, "--bottle", "Steam", "--cx-log", out, "--debugmsg", "+d3d9,+d3d", "--cx-app",
                          GAME_WIN + COPY], cwd=game, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    K.press(a.secs, "mb_trace")
    while time.time() - t0 < a.secs and (not os.path.exists(out) or os.path.getsize(out) < a.max_mb * 1e6):
        time.sleep(1)
    # End every process running the copy (CrossOver's wrapper starts it under several command spellings; on
    # 2026-10-25 a prefix match missed the game, which kept logging for 67 hours: a 19 GB log), then check.
    for _ in range(10):
        left = [pid for pid, cmd in procs() if COPY.lower() in cmd.lower() and pid != os.getpid()]
        if not left:
            break
        for pid in left:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
        time.sleep(1)
    else:
        sys.exit("d3dtrace: %s still running after 10 kill rounds; end it by hand (the log keeps growing)" % COPY)
    try:
        p.wait(30)
    except subprocess.TimeoutExpired:
        p.kill()
    print("%s: %.1f MB" % (os.path.relpath(out, ROOT), os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
