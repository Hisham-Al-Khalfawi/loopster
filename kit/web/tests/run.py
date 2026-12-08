#!/usr/bin/env python3
"""Fast runner for the Python unit tests in kit/web/tests.

    python3 -B kit/web/tests/run.py [--all | --changed [<range>]] [--slow] [--jobs N|auto] [-v] [module ...]

Runs each test module in its own process (several at a time) with its own temporary directory, then prints
each module's time, the 10 slowest tests and a unittest-style summary. Exit 0 when every test passed, 1 when
one failed, 2 for a usage error.

  (no option)        every module, tests marked slow skipped
  --all              every module and every test, slow ones included (the full-test steps and CI parity)
  --slow             also run the tests marked slow in the selected modules
  --changed [range]  only the modules the changed files touch, from tests.map (git diff HEAD plus untracked
                     files, or `git diff --name-only <range>`); a path that no line matches selects every module
  --jobs N|auto      processes at a time; auto = the CPU count, at most 8 (default auto)
  --list             print the selected modules and exit
  --durations N      how many of the slowest tests to print (default 10)
  -v                 print every module's unittest output, not only the failing ones

`python3 -B -m unittest discover -s kit/web/tests` still finds and runs every test, slow ones included.
A slow test carries the `@slow` decorator from `slowmark.py`; the runner skips it by setting LOOPSTER_TESTS_SKIP_SLOW=1.
"""
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import io
import multiprocessing
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
MAP = os.path.join(HERE, "tests.map")


def modules():
    return sorted(f[:-3] for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py"))


def jobs_value(text):
    if text == "auto":
        return max(1, min(8, os.cpu_count() or 1))
    n = int(text)
    if n < 1:
        raise ValueError(text)
    return n


# ---------------------------------------------------------------- tests.map and --changed

def read_map(path=MAP):
    """[(pattern, [modules] | 'all' | '-')] in file order; `@name = a,b` lines define groups used as `@name`."""
    rules, groups = [], {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            if line.startswith("@") and "=" in line:
                name, mods = (x.strip() for x in line.split("=", 1))
                groups[name] = [m for m in mods.split(",") if m]
                continue
            parts = line.split()
            pat, mods = parts[0], (parts[1] if len(parts) > 1 else "all")
            if mods not in ("all", "-"):
                out = []
                for m in mods.split(","):
                    if m.startswith("@"):
                        if m not in groups:
                            raise SystemExit("run.py: tests.map uses an undefined group '%s'" % m)
                        out += groups[m]
                    elif m:
                        out.append(m)
                mods = out
            rules.append((pat, mods))
    return rules


def select(files, rules, known):
    """The modules the changed files touch, and a list of notes. A test module selects itself; a path that no
    rule matches selects every module."""
    sel, notes = set(), []
    for f in files:
        f = f.strip()
        if not f:
            continue
        base = os.path.basename(f)
        if f.startswith("kit/web/tests/") and base.endswith(".py") and base[:-3] in known:
            sel.add(base[:-3])
            continue
        hit = None
        for pat, mods in rules:
            if fnmatch.fnmatchcase(f, pat):
                hit = mods
                break
        if hit is None:
            notes.append("%s is not in tests.map; running every module" % f)
            return list(known), notes
        if hit == "all":
            notes.append("%s selects every module" % f)
            return list(known), notes
        if hit == "-":
            continue
        for m in hit:
            if m not in known:
                raise SystemExit("run.py: tests.map names an unknown module '%s'" % m)
            sel.add(m)
    return sorted(sel), notes


def changed_files(rng):
    root = subprocess.run(["git", "-C", HERE, "rev-parse", "--show-toplevel"], capture_output=True,
                          text=True).stdout.strip()
    if not root:
        return None
    if rng:
        p = subprocess.run(["git", "-C", root, "diff", "--name-only", rng, "--"], capture_output=True, text=True)
        if p.returncode:
            raise SystemExit("run.py: --changed: bad git range '%s'" % rng)
        return p.stdout.splitlines()
    out = subprocess.run(["git", "-C", root, "diff", "--name-only", "HEAD", "--"], capture_output=True,
                         text=True).stdout.splitlines()
    out += subprocess.run(["git", "-C", root, "ls-files", "--others", "--exclude-standard"], capture_output=True,
                          text=True).stdout.splitlines()
    return out


# ---------------------------------------------------------------- units and workers

CHUNK = 3        # tests per unit for a class without class fixtures
CHUNK_FIXED = 8  # tests per unit for a class with setUpClass (each unit runs it again)
TIMES = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
                     "loop-kit", "webtests-times.json")


def _flat(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flat(t)
        else:
            yield t


def units_of(module):
    """[(module, [test ids])]: the module's tests in chunks of one class each, so a big module spreads over
    several workers. A module that does not load is one unit (its import error is reported there)."""
    sys.path.insert(0, HERE) if HERE not in sys.path else None
    try:
        tests = list(_flat(unittest.defaultTestLoader.loadTestsFromName(module)))
    except Exception:  # noqa: BLE001 - reported by the worker
        return [(module, [module])]
    if not tests or any(isinstance(t, unittest.loader._FailedTest) for t in tests):
        return [(module, [module])]
    by_class = {}
    for t in tests:
        by_class.setdefault(type(t), []).append(t.id())
    out = []
    for cls, ids in by_class.items():
        fixed = getattr(cls.setUpClass, "__func__", None) is not unittest.TestCase.setUpClass.__func__
        size = CHUNK_FIXED if fixed else CHUNK  # own or inherited setUpClass: each unit runs it again
        out += [(module, ids[i:i + size]) for i in range(0, len(ids), size)]
    return out


class TimedResult(unittest.TextTestResult):
    def startTest(self, test):
        self._t0 = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.times.append((test.id(), time.monotonic() - self._t0))


def _init_worker(skip_slow):
    sys.path.insert(0, HERE)
    os.environ["LOOPSTER_TESTS_SKIP_SLOW"] = "1" if skip_slow else "0"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True


def run_unit(unit, tmp, verbosity):
    """Run one unit in this worker process with its own temporary directory; return its result counts."""
    module, ids = unit
    os.makedirs(tmp)
    for k in ("TMPDIR", "TEMP", "TMP"):
        os.environ[k] = tmp
    tempfile.tempdir = None
    cwd = os.getcwd()
    stream = io.StringIO()
    TimedResult.times = []
    t0 = time.monotonic()
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(ids)
        r = unittest.TextTestRunner(stream=stream, verbosity=verbosity, resultclass=TimedResult).run(suite)
        res = {"run": r.testsRun, "failures": len(r.failures), "errors": len(r.errors),
               "skipped": len(r.skipped), "expected_failures": len(r.expectedFailures),
               "unexpected_successes": len(r.unexpectedSuccesses)}
    except Exception:  # noqa: BLE001 - a broken unit is an error, the run goes on
        import traceback
        stream.write(traceback.format_exc())
        res = {"run": 0, "failures": 0, "errors": 1, "skipped": 0, "expected_failures": 0,
               "unexpected_successes": 0}
    finally:
        os.chdir(cwd)
    res.update(module=module, wall=time.monotonic() - t0, times=TimedResult.times, output=stream.getvalue())
    return res


def load_times():
    try:
        with open(TIMES, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_times(times):
    try:
        os.makedirs(os.path.dirname(TIMES), exist_ok=True)
        with open(TIMES + ".tmp", "w", encoding="utf-8") as f:
            json.dump(times, f)
        os.replace(TIMES + ".tmp", TIMES)
    except OSError:
        pass


def main(argv):
    full = slow = verbose = listing = False
    changed, rng, jobs, names, durations = False, "", jobs_value("auto"), [], 10
    i = 0
    try:
        while i < len(argv):
            a = argv[i]
            if a == "--all":
                full = True
            elif a == "--slow":
                slow = True
            elif a == "--changed":
                changed = True
                if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                    rng = argv[i + 1]
                    i += 1
            elif a.startswith("--changed="):
                changed, rng = True, a.split("=", 1)[1]
            elif a == "--jobs":
                jobs = jobs_value(argv[i + 1])
                i += 1
            elif a.startswith("--jobs="):
                jobs = jobs_value(a.split("=", 1)[1])
            elif a == "--durations":
                durations = int(argv[i + 1])
                i += 1
            elif a in ("-v", "--verbose"):
                verbose = True
            elif a == "--list":
                listing = True
            elif a in ("-h", "--help"):
                print(__doc__.strip())
                return 0
            elif a.startswith("-"):
                raise ValueError(a)
            else:
                names.append(a[:-3] if a.endswith(".py") else os.path.basename(a))
            i += 1
    except (ValueError, IndexError):
        print("run.py: bad arguments (see --help)", file=sys.stderr)
        return 2
    if full and changed:
        print("run.py: --all and --changed exclude each other", file=sys.stderr)
        return 2

    known = modules()
    if names:
        bad = [n for n in names if n not in known]
        if bad:
            print("run.py: unknown module(s): %s" % " ".join(bad), file=sys.stderr)
            return 2
        sel = names
    elif changed:
        files = changed_files(rng)
        if files is None or not os.path.isfile(MAP):
            print("run.py: --changed needs a git work tree and tests.map; running every module", file=sys.stderr)
            sel = known
        else:
            sel, notes = select(files, read_map(), known)
            for n in notes:
                print("run.py: --changed: " + n, file=sys.stderr)
        print("run.py: --changed selects: %s" % (" ".join(sel) if len(sel) < len(known) else "every module")
              if sel else "run.py: --changed selects: no module")
    else:
        sel = known
    if listing:
        print("\n".join(sel))
        return 0
    if not sel:
        print("Ran 0 tests\n\nOK")
        return 0

    skip_slow = not (full or slow)
    units = [u for m in sel for u in units_of(m)]
    known_times = load_times()
    # the longest units first (times of earlier runs; else the biggest modules first), so none starts last
    units.sort(key=lambda u: (-known_times.get(",".join(u[1]), 0.0),
                              -os.path.getsize(os.path.join(HERE, u[0] + ".py"))))
    tmp_root = tempfile.mkdtemp(prefix="webtests-")
    verbosity = 2 if verbose else 1
    t0 = time.monotonic()
    try:
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=jobs, mp_context=ctx, initializer=_init_worker,
                                 initargs=(skip_slow,)) as pool:
            futs = [pool.submit(run_unit, u, os.path.join(tmp_root, "u%d" % i), verbosity)
                    for i, u in enumerate(units)]
            unit_results = []
            for u, f in zip(units, futs):
                try:
                    unit_results.append(f.result())
                except Exception as e:  # noqa: BLE001 - a worker that died
                    unit_results.append({"module": u[0], "run": 0, "failures": 0, "errors": 1, "skipped": 0,
                                         "expected_failures": 0, "unexpected_successes": 0, "wall": 0.0,
                                         "times": [], "output": "worker died: %r" % e})
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    wall = time.monotonic() - t0
    if not any(r["failures"] or r["errors"] for r in unit_results):
        known_times.update({",".join(u[1]): r["wall"] for u, r in zip(units, unit_results)})
        save_times(known_times)

    keys = ("run", "failures", "errors", "skipped", "expected_failures", "unexpected_successes")
    mods = {}
    for r in unit_results:
        m = mods.setdefault(r["module"], dict({k: 0 for k in keys}, module=r["module"], wall=0.0, times=[],
                                              output=""))
        for k in keys:
            m[k] += r[k]
        m["wall"] += r["wall"]
        m["times"] += r["times"]
        m["output"] += r["output"]
    results = sorted(mods.values(), key=lambda r: r["module"])
    bad = [r for r in results if r["failures"] or r["errors"] or r["unexpected_successes"]]
    for r in (results if verbose else bad):
        print("=" * 70)
        print("%s output:" % r["module"])
        print(r["output"].rstrip())
    print("=" * 70)
    print("Modules (%d in %d units, %d processes%s; time = the sum of the module's units):"
          % (len(results), len(units), jobs, "" if skip_slow else ", slow tests included"))
    for r in sorted(results, key=lambda r: -r["wall"]):
        extra = " (%d skipped)" % r["skipped"] if r["skipped"] else ""
        print("  %6.1fs  %-28s %4d tests%s  %s" % (r["wall"], r["module"], r["run"], extra,
                                                   "FAIL" if r in bad else "ok"))
    slowest = sorted(((t, n) for r in results for n, t in r["times"]), reverse=True)[:durations]
    print("Slowest tests (%d):" % len(slowest))
    for t, n in slowest:
        print("  %6.2fs  %s" % (t, n))
    tot = {k: sum(r[k] for r in results) for k in keys}
    print("-" * 70)
    print("Ran %d tests in %.1fs (wall time)" % (tot["run"], wall))
    print()
    labels = [("failures", "failures"), ("errors", "errors"), ("skipped", "skipped"),
              ("expected_failures", "expected failures"), ("unexpected_successes", "unexpected successes")]
    detail = ", ".join("%s=%d" % (label, tot[k]) for k, label in labels if tot[k])
    if bad:
        print("FAILED (%s) in: %s" % (detail, " ".join(r["module"] for r in bad)))
        return 1
    print("OK" + (" (%s)" % detail if detail else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
