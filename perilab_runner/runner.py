"""Orchestration behind the CLI and the MCP tools. Every command returns rows (dicts), one per case."""

import os
import shutil
import time
from pathlib import Path

from . import backends, config, provenance
from . import case as _case
from .backends.base import ACTIVE, RESULTS
from .diagnosis import diagnose

WAITING = "waiting"  # selected for submission, waiting for backend capacity
PREFLIGHT_DIR = ".preflight"
DONE = ("completed", "failed")


def label(c):
    c = Path(c)
    return f"{c.parent.name}/{c.name}"


def local_log(c):
    """Logs pulled into <case>/results: newest PeriLab log, then the server log and the job's run log."""
    res = Path(c) / RESULTS
    perilab = sorted(res.glob(f"{Path(_case.DECK).stem}_*.log"), key=lambda p: p.stat().st_mtime)[-1:]
    files = [*perilab, res / "perilab.log", res / "run.log"]
    return "\n".join(p.read_text(errors="replace") for p in files if p.is_file())


def failed(rows):
    return any(r["status"] == "failed" or r.get("error") or r.get("diagnosis") for r in rows)


class Runner:
    def __init__(self, project=None, user=None, start="."):
        self.project = config.load_project(start) if project is None else project
        self._user = user
        self._backends = {}

    @property
    def user(self):
        if self._user is None:
            self._user = config.load_user()
        return self._user

    def backend(self, name=None):
        cfg = config.backend(name, self.user, self.project)
        if cfg["name"] not in self._backends:
            self._backends[cfg["name"]] = backends.get(cfg, self.project)
        return self._backends[cfg["name"]]

    def interval(self, cases):
        names = {_case.read_state(c).get("backend") for c in cases} - {None}
        return min((self.backend(n).cfg.get("poll_interval", self.backend(n).poll_interval) for n in names),
                   default=30)

    def row(self, c, status=None, note="", **extra):
        s = _case.read_state(c)
        status = status or s.get("status") or ("pending" if _case.pending(c) else "new")
        note = note or (s.get("error") or "" if status == "failed" else "")
        runtime = s.get("runtime")
        if status == "running" and s.get("started"):
            runtime = round(time.time() - s["started"], 1)
        return {"case": label(c), "path": str(c), "status": status, "runtime": runtime, "note": note, **extra}

    # --- submit / dispatch / poll ------------------------------------------------------------------------------
    def auto(self):
        """Backend picker for --backend auto: first backend (project `backends` list, else all) with free capacity,
        counting the cases assigned in this call; if none is free, the first reachable one (cases wait there)."""
        names = self.project.get("backends") or list(self.user.get("backends", {}))
        free = {}
        for n in names:
            try:
                free[n] = list(self.backend(n).capacity([]))
            except Exception:  # unreachable or misconfigured: not a candidate
                continue
        if not free:
            raise config.ConfigError(f"--backend auto: none of {', '.join(names) or 'no backends'} is reachable")

        def pick(c):
            for n, f in free.items():
                ranks = self.backend(n).job_params(c)["ranks"]
                if (f[0] is None or f[0] > 0) and (f[1] is None or f[1] >= ranks):
                    f[0] = None if f[0] is None else f[0] - 1
                    f[1] = None if f[1] is None else f[1] - ranks
                    return self.backend(n)
            return self.backend(next(iter(free)))
        return pick

    def submit(self, paths, backend=None, force=False, preflight=False):
        rows, todo = [], []
        pick = self.auto() if backend == "auto" else None
        for c in _case.discover(paths, include_pending=True):
            s = _case.read_state(c)
            if reason := _case.pending(c):
                rows.append(self.row(c, "pending", reason))
            elif (s.get("status") == WAITING or s.get("job_id")) and not force:
                rows.append(self.row(c, note="already submitted (--force resubmits)"))
            else:
                b = pick(c) if pick else self.backend(backend)
                _case.update_state(c, status=WAITING, backend=b.name, job_id=None, error=None, invalid=None)
                todo.append(c)
        if preflight and todo:
            checked = self.preflight(todo, None)  # each case on the backend it was assigned to
            for r, c in zip(checked, list(todo), strict=True):
                if r["status"] != "ok":
                    _case.update_state(c, status=None)
                    rows.append(r)
                    todo.remove(c)
        # Slurm time limit from the estimate (dry run, earlier runs of the study); no extra job
        if slurm := [c for c in todo if self.backend(_case.read_state(c)["backend"]).cfg["type"] == "slurm"]:
            self.estimate(slurm)
        return rows + self.dispatch(todo)

    def dispatch(self, cases):
        """Submit waiting cases as far as the backend capacity allows; one row per waiting case."""
        rows, groups = [], {}
        states = {c: _case.read_state(c) for c in cases}
        for c, s in states.items():
            if s.get("status") == WAITING:
                groups.setdefault(s["backend"], []).append(c)
        for name, waiting in groups.items():
            b = self.backend(name)
            # ponytail: counts only the cases of this call; other running invocations are seen via the server only
            active = [s.get("ranks") or 1 for s in states.values()
                      if s.get("backend") == name and s.get("status") in ACTIVE]
            try:
                free_jobs, free_ranks = b.capacity(active)
            except Exception as e:  # server down: keep waiting
                rows += [self.row(c, note=f"capacity check failed: {e}") for c in waiting]
                continue
            for c in waiting:
                ranks = b.job_params(c)["ranks"]
                if free_ranks is not None and ranks > free_ranks and not active:
                    _case.update_state(c, status="failed", error=f"needs {ranks} ranks, {name} allows {free_ranks}")
                    rows.append(self.row(c, note=_case.read_state(c)["error"]))
                    continue
                if (free_jobs is not None and free_jobs <= 0) or (free_ranks is not None and ranks > free_ranks):
                    rows.append(self.row(c, note="waiting for capacity"))
                    continue
                try:
                    job = b.submit(c)
                except Exception as e:
                    rows.append(self.row(c, note=f"submit error: {e}"))
                    continue
                free_jobs = None if free_jobs is None else free_jobs - 1
                free_ranks = None if free_ranks is None else free_ranks - ranks
                active.append(ranks)
                rows.append(self.row(c, note=f"job {job} on {name}"))
        return rows

    def poll(self, c):
        b = self.backend(_case.read_state(c)["backend"])
        try:
            status, progress, detail = b.state(c)
        except Exception as e:
            return self.row(c, note=f"poll error: {e}")
        if status in DONE:
            try:
                self.finish(c, b)
            except Exception as e:
                return self.row(c, note=f"pull error: {e}", error=True)
            status = _case.read_state(c)["status"]  # finish may turn an aborted run into failed
        note = " ".join(x for x in (f"{progress:.0%}" if progress is not None and status in ACTIVE else "",
                                    detail or "") if x)
        return self.row(c, status, note)

    def finish(self, c, b=None, exodus=False):
        """Pull results and record the PeriLab commit/version (log [Summary], header, else backend)."""
        b = b or self.backend(_case.read_state(c)["backend"])
        files = b.pull(c, self.project.get("pull", config.DEFAULT_PULL), exodus)
        text = local_log(c)
        if not text:
            try:
                text = b.log(c)
            except Exception:
                text = ""
        info = provenance.from_log(text)
        prov = dict(_case.read_state(c).get("provenance") or {})
        prov.update({k: v for k, v in info.items() if v})
        if not prov.get("commit") and (v := b.version()):
            prov["commit"], prov["commit_source"] = v, "backend"
        extra = {}
        if info["summary"].get("status") == "aborted":  # PeriLab may abort with exit code 0
            extra = {"status": "failed", "error": info["summary"].get("error") or "aborted"}
        _case.update_state(c, provenance=prov, **extra)
        return files

    # --- commands ----------------------------------------------------------------------------------------------
    def active_cases(self):
        if not self.project.get("root"):
            raise config.ConfigError(f"no {config.PROJECT_FILE} found: pass cases or studies")
        return [c for c in _case.discover([self.project["cases"]])
                if _case.read_state(c).get("status") in (WAITING, *ACTIVE)]

    def status(self, paths=None):
        cases = _case.discover(paths, include_pending=True) if paths else self.active_cases()
        return [self.poll(c) if _case.read_state(c).get("status") in ACTIVE else self.row(c) for c in cases]

    def wait(self, paths, timeout=None):
        """Submit waiting cases, poll until all are done, pull, report. Restartable: all state is in .run.json."""
        cases, t0 = _case.discover(paths), time.time()
        while True:
            self.dispatch(cases)
            busy = []
            for c in cases:
                st = _case.read_state(c).get("status")
                if st in ACTIVE:
                    st = self.poll(c)["status"]
                if st in (WAITING, *ACTIVE):
                    busy.append(c)
            if not busy or (timeout is not None and time.time() - t0 >= timeout):
                return self.report(paths)  # includes pending cases
            time.sleep(self.interval(busy))

    def pull(self, paths, exodus=False):
        rows = []
        for c in _case.discover(paths, include_pending=True):
            if not _case.read_state(c).get("job_id"):
                rows.append(self.row(c, note="not submitted"))
                continue
            try:
                files = self.finish(c, exodus=exodus)
            except Exception as e:
                rows.append(self.row(c, note=f"pull error: {e}", error=True))
                continue
            rows.append(self.row(c, note=f"{len(files)} files"))
        return rows

    def report(self, paths):
        rows = []
        for c in _case.discover(paths, include_pending=True):
            s = _case.read_state(c)
            prov = s.get("provenance") or {}
            notes = []
            if prov.get("commit"):
                notes.append(f"commit {prov['commit']}")  # PeriLab reports short hashes (+ "-dirty")
            elif prov.get("version"):
                notes.append(f"PeriLab {prov['version']}")
            if prov.get("deck_hash"):
                notes.append(f"deck {prov['deck_hash'][:8]}")
            if s.get("invalid"):
                notes.append(f"INVALID: {s['invalid']['reason']}")
            if s.get("error"):
                notes.append(s["error"])
            r = self.row(c, note=", ".join(notes), backend=s.get("backend"), commit=prov.get("commit"),
                         deck_hash=prov.get("deck_hash"), invalid=s.get("invalid"))
            if r["status"] in DONE:
                log = local_log(c)
                if not log and r["status"] == "failed":
                    try:
                        log = self.backend(s["backend"]).log(c)
                    except Exception:
                        log = ""
                d = diagnose(log, sorted((Path(c) / RESULTS).glob("*.csv")))
                if r["status"] == "failed" or d["csv"] or d["hints"]:
                    r["diagnosis"] = d
            rows.append(r)
        return rows

    def preflight(self, paths, backend=None, timeout=900):
        """PeriLab dry run (1 rank, short job) in <case>/.preflight: validation, estimate, PeriLab version."""
        rows = []
        for c in _case.discover(paths):
            b = self.backend(backend or _case.read_state(c).get("backend"))
            pre = Path(c) / PREFLIGHT_DIR
            shutil.rmtree(pre, ignore_errors=True)
            pre.mkdir()
            for f in _case.upload_files(c):
                shutil.copy2(f, pre / f.name)
            _case.write_state(pre, {"job": {"ranks": 1, "threads": 1,
                                            "time_limit": b.cfg.get("preflight_time_limit", "00:15:00")}})
            try:
                b.submit(pre, dry_run=True)
                t0 = time.time()
                while (st := b.state(pre))[0] in ACTIVE:
                    if time.time() - t0 > timeout:
                        raise TimeoutError(f"dry run not finished after {timeout} s")
                    time.sleep(min(b.cfg.get("poll_interval", b.poll_interval), 10))
                b.pull(pre, ["*.log", "*.txt"])
                log = local_log(pre) or b.log(pre)
            except Exception as e:
                rows.append(self.row(c, "failed", f"preflight error: {e}", error=True))
                continue
            est, info = provenance.estimate(log), provenance.from_log(log)
            ok = st[0] == "completed" and info["summary"].get("status", "completed") == "completed"
            _case.update_state(c, estimate={**est, "backend": b.name, "commit": info["commit"]})
            notes = [f"est. {fmt_seconds(est['runtime_s'])}" if "runtime_s" in est else "",
                     f"{est['filesize_b'] / 1e6:.0f} MB output" if "filesize_b" in est else "",
                     f"PeriLab {info['commit'] or info['version'] or '?'} on {b.name}"]
            r = self.row(c, "ok" if ok else "failed", ", ".join(n for n in notes if n), estimate=est,
                         commit=info["commit"], version=info["version"])
            if not ok:
                r["diagnosis"] = diagnose(log)
            rows.append(r)
        return rows

    def invalidate(self, paths, before, reason, repo=None):
        repo = repo or os.environ.get("PERILAB_REPO") or self.user.get("perilab_repo")
        if not repo:
            raise config.ConfigError("invalidate needs the PeriLab.jl git repository: --repo, PERILAB_REPO "
                                     "or perilab_repo in backends.toml")
        rows = []
        for c in _case.discover(paths, include_pending=True):
            commit = (_case.read_state(c).get("provenance") or {}).get("commit")
            if not commit:
                rows.append(self.row(c, note="no commit recorded: left as is"))
            elif provenance.is_older(repo, commit, before):
                _case.update_state(c, invalid={"reason": reason, "before": before, "commit": commit})
                rows.append(self.row(c, note=f"marked invalid (commit {commit[:12]})"))
            else:
                rows.append(self.row(c, note=f"kept (commit {commit[:12]})"))
        return rows


    def estimate(self, paths, backend=None):
        """Runtime estimate per case from the dry run and earlier runs of the same study; stored in .run.json and
        used for the Slurm time limit."""
        from . import estimate as est

        rows = []
        for c in _case.discover(paths):
            b = self.backend(backend or _case.read_state(c).get("backend"))
            ranks = b.job_params(c)["ranks"]
            e = est.estimate(c, ranks, b.name, _case.discover([c.parent]))
            old = _case.read_state(c).get("estimate", {})
            keep = {k: v for k, v in old.items()  # dry-run values of this backend
                    if old.get("backend") == b.name and k not in ("planned_s", "planned_ranks")}
            if e["runtime_s"] is None:
                _case.update_state(c, estimate=keep)  # no stale plan: the backend's time_limit applies
                why = ("the dry run is only a lower bound for AM/multistep decks; " if "dry_run_lower_bound"
                       in e["sources"] else "run preflight or ")
                rows.append(self.row(c, note=f"no estimate for {b.name}: {why}complete a run of the study"))
                continue
            _case.update_state(c, estimate={**keep, "backend": b.name, "planned_s": e["runtime_s"],
                                            "planned_ranks": ranks})
            src = ", ".join(f"{k} {fmt_seconds(v)}" if k != "history_runs" else f"{v} runs"
                            for k, v in e["sources"].items())
            limit = f", time limit {b.job_params(c)['time_limit']}" if b.cfg["type"] == "slurm" else ""
            rows.append(self.row(c, note=f"{fmt_seconds(e['runtime_s'])} on {ranks} ranks ({src}){limit}",
                                 estimate=e))
        return rows

    # --- cleanup -----------------------------------------------------------------------------------------------
    def clean(self, paths=None, older_than=None, invalid=False):
        """What clean would delete: (rows, plan). Only finished cases with .run.json; never CSVs or logs."""
        import re

        if paths:
            cases = _case.discover(paths, include_pending=True)
        elif self.project.get("root"):
            cases = _case.discover([self.project["cases"]], include_pending=True)
        else:
            raise config.ConfigError(f"no {config.PROJECT_FILE} found: pass cases or studies")
        now, plan = time.time(), []
        for c in cases:
            s = _case.read_state(c)
            if not s or s.get("status") in (WAITING, *ACTIVE) or (invalid and not s.get("invalid")):
                continue
            if older_than is not None and now - (s.get("finished") or s.get("submitted") or now) < older_than * 86400:
                continue
            local = [p for pat in ("results/*.e", "results/*.exo") for p in c.glob(pat)]
            local += [p for d in (c, c / RESULTS) if d.is_dir() for p in d.iterdir()
                      if re.fullmatch(r"core(\.\d+)?", p.name)]
            local += [p for p in c.glob(f"{RESULTS}_interrupted_*") if p.is_dir()]
            local += [c / PREFLIGHT_DIR] if (c / PREFLIGHT_DIR).is_dir() else []
            remote = s.get("remote_dir") if not s.get("remote_cleaned") else None
            if local or remote:
                plan.append({"case": c, "local": local, "remote": remote, "backend": s.get("backend")})
        remote_sizes = {}
        for name in {p["backend"] for p in plan if p["remote"]}:
            try:
                remote_sizes.update(self.backend(name).sizes([p["remote"] for p in plan if p["backend"] == name
                                                              and p["remote"]]))
            except Exception:  # unreachable: listed without size
                pass
        rows = []
        for p in plan:
            size = sum(_size(f) for f in p["local"]) + remote_sizes.get(p["remote"], 0)
            parts = [f"{len(p['local'])} local ({', '.join(sorted({_kind(f) for f in p['local']}))})"] if p["local"] \
                else []
            if p["remote"]:
                parts.append(f"remote {p['remote']}" + ("" if p["remote"] in remote_sizes else " (size unknown)"))
            s = _case.read_state(p["case"])
            flags = [f for f in ("INVALID" if s.get("invalid") else "", s.get("status")) if f]
            p["size"] = size
            rows.append(self.row(p["case"], note=f"{size / 1e6:.1f} MB: {'; '.join(parts)} [{', '.join(flags)}]",
                                 size=size))
        return rows, plan

    def clean_delete(self, plan):
        for p in plan:
            for f in p["local"]:
                shutil.rmtree(f) if f.is_dir() else f.unlink()
        for name in {p["backend"] for p in plan if p["remote"]}:
            self.backend(name).remove([p["remote"] for p in plan if p["backend"] == name and p["remote"]])
        for p in plan:
            if p["remote"]:
                _case.update_state(p["case"], remote_cleaned=time.time())

    # --- analysis ----------------------------------------------------------------------------------------------
    def analyze(self, paths, analysis, remote=False, **opts):
        """Run a generic analysis locally (or next to the results on the backend with remote=True).
        tensile/field: one row per case (result stored in .run.json); convergence: one row for the series."""
        if remote:
            return self.analyze_remote(paths, analysis, **opts)
        try:
            from .analysis import convergence, fields, tensile
        except ImportError as e:
            raise config.ConfigError(f'analysis needs the analysis extra ({e.name}): '
                                     'pip install "perilab-runner[analysis]"') from None
        cases = _case.discover(paths)
        if analysis == "convergence":
            out = convergence.analyze(cases, opts["h"], opts["quantity"])
            note = (f"order {out['order']:.2f}, extrapolated {out['extrapolated']:.6g}" if out["order"] is not None
                    else "no observed order")
            return [{"case": f"{len(cases)} levels", "status": "warn" if out["warnings"] else "ok",
                     "runtime": None, "note": "; ".join([note, *out["warnings"]]), "result": out}]
        fn = {"tensile": tensile.analyze_case, "field": fields.analyze_case}[analysis]
        rows = []
        for c in cases:
            try:
                out = fn(c, **opts)
            except (FileNotFoundError, KeyError, ValueError, IndexError) as e:
                rows.append(self.row(c, "failed", f"{analysis}: {e}", error=True))
                continue
            if analysis == "tensile":
                note = (f"k={out['k'] or float('nan'):.4g} F_max={out['F_max_smooth']:.4g} "
                        f"(median {out['F_max_median']:.4g}) u_break={out['u_break']:.4g}"
                        + (f" osc={out['oscillation']:.1%}" if out["oscillation"] is not None else ""))
            else:
                note = f"{out['var']} at t={out['time']:.4g}: mean {out.get('mean', float('nan')):.4g} (n={out['n']})"
            warnings = out.get("warnings", [])
            rows.append(self.row(c, "warn" if warnings else "ok", "; ".join([note, *warnings]), result=out))
        return rows

    def analyze_remote(self, paths, analysis, **opts):
        """Feature 9: only the small result comes back, Exodus files never move."""
        if analysis == "convergence":
            raise config.ConfigError("convergence works on stored values: run it locally")
        argv = [analysis]
        for k, v in opts.items():
            if v is not None:
                argv += [f"--{k.replace('_', '-')}", *map(str, v if isinstance(v, (list, tuple)) else [v])]
        name = opts.get("name") or (analysis if analysis == "tensile" else f"field_{opts.get('var')}")
        rows = []
        for c in _case.discover(paths):
            b = self.backend(_case.read_state(c).get("backend"))
            if not hasattr(b, "remote_analyze"):
                rows.append(self.row(c, "failed", f"backend type {b.cfg['type']} cannot run remote analyses",
                                     error=True))
                continue
            try:
                r = b.remote_analyze(c, argv)[0]
            except Exception as e:
                rows.append(self.row(c, "failed", f"remote {analysis}: {e}", error=True))
                continue
            if r.get("result") is not None:
                s = _case.read_state(c)
                _case.update_state(c, analysis={**s.get("analysis", {}), name: r["result"]})
            rows.append(self.row(c, r["status"], f"{r['note']} (on {b.name})", result=r.get("result"),
                                 error=r.get("error")))
        return rows

    def compare(self, paths, metrics=()):
        from .analysis import compare

        return compare.table(_case.discover(paths, include_pending=True), metrics)


def _size(p):
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size


def _kind(p):
    if p.name == PREFLIGHT_DIR:
        return "preflight"
    if p.name.startswith(f"{RESULTS}_interrupted_"):
        return "interrupted results"
    return "core dump" if p.name.startswith("core") else "exodus"


def fmt_seconds(s):
    if s is None:
        return "-"
    s = int(round(s))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{s % 3600 // 60:02d}m"
