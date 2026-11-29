"""Local backend: runs Julia/PeriLab as a detached subprocess in the case folder."""

import os
import shlex
import shutil
import subprocess
from pathlib import Path

from .. import case as _case
from .base import RESULTS, Backend, csv_progress, final_time, run_code

EXIT = ".exit"


def newest_log(*dirs):
    stem = Path(_case.DECK).stem
    logs = [p for d in dirs for p in Path(d).glob(f"{stem}_*.log")]
    return max(logs, key=lambda p: p.stat().st_mtime, default=None)


class Local(Backend):
    poll_interval = 10

    def submit(self, case, dry_run=False):
        case, p = Path(case), self.job_params(case)
        project = os.path.expandvars(os.path.expanduser(self.cfg["julia_project"]))
        julia = shlex.join([self.cfg.get("julia", "julia"), "-t", str(p["threads"]), f"--project={project}",
                            "-e", run_code(dry_run)])
        if p["ranks"] > 1:
            julia = f"{shlex.quote(self.cfg.get('mpiexec', 'mpiexec'))} -n {int(p['ranks'])} {julia}"
        (case / EXIT).unlink(missing_ok=True)
        shutil.rmtree(case / RESULTS, ignore_errors=True)
        proc = subprocess.Popen(["sh", "-c", f"{julia} > run.log 2>&1; echo $? > {EXIT}"], cwd=case,
                                start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.record_submit(case, proc.pid, status="running", ranks=p["ranks"])
        return str(proc.pid)

    def state(self, case):
        case = Path(case)
        s = _case.read_state(case)
        if (case / EXIT).is_file():
            rc = (case / EXIT).read_text().strip()
            status, detail = ("completed", None) if rc == "0" else ("failed", f"exit code {rc}")
            self.record_status(case, status, error=detail)
            return status, 1.0 if status == "completed" else None, detail
        try:
            os.kill(int(s["job_id"]), 0)
        except (ProcessLookupError, ValueError):
            # ponytail: pid reuse after a reboot is not detected; a start-time check would cover it
            self.record_status(case, "failed", error="process gone without exit code")
            return "failed", None, "process gone without exit code"
        except PermissionError:
            pass
        csvs = sorted((case / RESULTS).glob("*.csv"))
        progress = None
        if csvs:
            lines = csvs[0].read_text().splitlines()
            if len(lines) >= 2:
                progress = csv_progress(lines[0], lines[-1], final_time(self.deck(case)))
        return "running", progress, None

    def pull(self, case, patterns, exodus=False):
        """Results are already in <case>/results; copy the log and mesh files PeriLab writes next to the deck."""
        case = Path(case)
        res = case / RESULTS
        res.mkdir(exist_ok=True)
        top = [p.name for p in case.iterdir() if p.is_file() and not p.name.startswith(".")]
        sel = self.select(case, top, patterns, exodus)
        for n in sel:
            shutil.copy2(case / n, res / n)
        return sel

    def log(self, case):
        case = Path(case)
        p = newest_log(case, case / RESULTS) or case / "run.log"
        return p.read_text(errors="replace") if p.is_file() else ""
