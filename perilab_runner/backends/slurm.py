"""Slurm cluster backend over ssh (key-based, BatchMode)."""

import re
import shlex
import subprocess
from pathlib import Path

from .. import case as _case
from .base import RESULTS, Backend, csv_progress, final_time, run_code, timestamp

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "slurm_job.sh"
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "LogLevel=ERROR"]
MARK = "__perilab_runner__"  # everything before it on stdout is login noise (banners, motd)
STATES = {"PENDING": "queued", "CONFIGURING": "queued", "REQUEUED": "queued", "RUNNING": "running",
          "COMPLETING": "running", "COMPLETED": "completed"}  # everything else: failed


def remote_path(p):
    """Workdir relative to the remote home: scp/sftp do not expand $HOME, ssh starts in the home directory."""
    p = p.replace("${HOME}", "$HOME")
    return "." if p in ("$HOME", "~") else re.sub(r"^(\$HOME|~)/", "", p)


class Slurm(Backend):
    poll_interval = 120

    def _ssh(self, cmd, input=None):
        r = subprocess.run(["ssh", *SSH_OPTS, self.cfg["host"], f"echo {MARK}; {cmd}"], input=input,
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"ssh {self.name}: exit {r.returncode}: {r.stderr.strip()[-500:]}")
        return r.stdout.split(MARK + "\n", 1)[-1]

    def _scp(self, *args):
        r = subprocess.run(["scp", "-q", *SSH_OPTS, *map(str, args)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"scp {self.name}: exit {r.returncode}: {r.stderr.strip()[-500:]}")

    def remote_dir(self, case):
        case = Path(case)
        project = Path(self.project["root"]).name if self.project.get("root") else "default"
        return f"{remote_path(self.cfg.get('workdir', '$HOME'))}/{project}/{case.parent.name}/{case.name}"

    def render(self, case, params, dry_run=False):
        c = self.cfg
        sbatch = [f"#SBATCH {o}" for o in (
            *([f"--account={c['account']}"] if c.get("account") else []),
            *([f"--partition={c['partition']}"] if c.get("partition") else []),
            *([f"--time={params['time_limit']}"] if params.get("time_limit") else []),
            *c.get("sbatch_options", []))]
        modules = c.get("modules", [])
        values = {
            "name": Path(case).name[:64], "ranks": params["ranks"], "threads": params["threads"],
            "sbatch": "\n".join(sbatch),
            "modules": ("module --force purge 2>/dev/null || module purge\nmodule load " + " ".join(modules))
            if modules else "",
            "env": "\n".join(f'export {k}="{v}"' for k, v in c.get("env", {}).items()),
            "julia": c.get("julia", "julia"), "julia_project": c["julia_project"], "code": run_code(dry_run),
        }
        text = TEMPLATE.read_text()
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", str(v))
        return text

    def submit(self, case, dry_run=False):
        d, p = self.remote_dir(case), self.job_params(case)
        q = shlex.quote(d)
        self._ssh(f"mkdir -p {q} && cat > {q}/job.sh", input=self.render(case, p, dry_run))
        self._scp(*_case.upload_files(case), f"{self.cfg['host']}:{d}/")
        job = self._ssh(f"cd {q} && sbatch --parsable job.sh").strip().splitlines()[-1].split(";")[0]
        self.record_submit(case, job, remote_dir=d, ranks=p["ranks"])
        return job

    def state(self, case):
        s = _case.read_state(case)
        q = shlex.quote(s["remote_dir"])
        job = shlex.quote(s["job_id"])
        out = self._ssh(f"sacct -j {job} -n -X -P -o State,Start,End; echo ---; "
                        f"f=$(ls {q}/{RESULTS}/*.csv 2>/dev/null | head -1); "
                        f'[ -n "$f" ] && head -1 "$f" && tail -1 "$f"; echo ---; '
                        f"squeue -h -j {job} -o %R 2>/dev/null; true")
        acct, _, rest = out.partition("---\n")
        csv_part, _, reason = rest.rpartition("---\n")
        reason = reason.strip().strip("()")  # pending reason, e.g. "Priority" or "ReqNodeNotAvail, Reserved ..."
        rows = [r.split("|") for r in acct.strip().splitlines() if r.strip()]
        if not rows:  # sacct lags right after submission
            return s.get("status", "queued"), None, None
        raw, start, end = (rows[0] + ["", ""])[:3]
        raw = raw.split()[0] if raw.strip() else "PENDING"
        status = STATES.get(raw, "failed")
        lines = csv_part.splitlines()
        progress = csv_progress(lines[0], lines[-1], final_time(self.deck(case))) if len(lines) >= 2 else None
        if status == "completed":
            progress = 1.0
        detail = f"slurm state {raw}" if status == "failed" else (
            reason if status == "queued" and reason and reason != "None" else None)
        self.record_status(case, status, timestamp(start), timestamp(end), detail)
        return status, progress, detail

    def pull(self, case, patterns, exodus=False):
        case = Path(case)
        d = _case.read_state(case)["remote_dir"]
        found = [n[2:] for n in self._ssh(f"cd {shlex.quote(d)} && find . -maxdepth 2 -type f").splitlines()
                 if n.startswith("./")]
        # next to the deck (log, importer mesh) or in results/ (SPEC §11)
        sel = self.select(case, [n for n in found if "/" not in n or n.startswith(RESULTS + "/")], patterns, exodus)
        res = case / RESULTS
        res.mkdir(exist_ok=True)
        if sel:
            self._scp(*(f"{self.cfg['host']}:{d}/{n}" for n in sel), f"{res}/")
        return [n.rsplit("/", 1)[-1] for n in sel]

    def capacity(self, active_ranks=()):
        """Free job slots = max_parallel - own jobs in squeue (unlimited without max_parallel)."""
        # ponytail: no queue-wait estimate (sbatch --test-only); add when auto should avoid busy partitions
        limit = self.cfg.get("max_parallel")
        if limit is None:
            return None, None
        own = len(self._ssh('squeue -h -u "$USER" -o %i').split())
        return max(0, limit - own), None

    def remote_analyze(self, case, argv):
        """Run `perilab-run analyze <argv> . --json` next to the results; returns the parsed JSON rows."""
        import json

        python = self.cfg.get("remote_python")
        if not python:
            raise RuntimeError(f"backend {self.name}: set remote_python (a Python with perilab-runner[analysis])")
        d = _case.read_state(case)["remote_dir"]
        out = self._ssh(f"cd {shlex.quote(d)} && {python} -m perilab_runner.cli analyze "
                        + " ".join(map(shlex.quote, argv)) + " . --json 2>&1; true")  # exit 1 = failed row, JSON
        lines = out.splitlines()
        start = next((i for i, ln in enumerate(lines) if ln == "["), None)  # json.dumps(indent=1) opens a list
        if start is None:
            raise RuntimeError(f"no result from {python} on {self.name}: {out.strip()[-300:]}")
        return json.loads("\n".join(lines[start:]))

    def sizes(self, dirs):
        """{remote dir: size in bytes} (missing dirs left out)."""
        if not dirs:
            return {}
        out = self._ssh("du -sk -- " + " ".join(map(shlex.quote, dirs)) + " 2>/dev/null; true")
        return {d: int(k) * 1024 for k, d in (ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)}

    def remove(self, dirs):
        bad = [d for d in dirs if d.strip("/").count("/") < 2 or ".." in d.split("/")]
        if bad:  # remote_dir is always <workdir>/<project>/<study>/<case>
            raise RuntimeError(f"refusing to delete suspicious remote paths: {bad}")
        self._ssh("rm -rf -- " + " ".join(map(shlex.quote, dirs)))

    def log(self, case):
        q = shlex.quote(_case.read_state(case)["remote_dir"])
        stem = Path(_case.DECK).stem
        return self._ssh(f"cd {q} && f=$(ls -t {stem}_*.log {RESULTS}/{stem}_*.log 2>/dev/null | head -1); "
                         f'cat "${{f:-run.log}}" 2>/dev/null; true')
