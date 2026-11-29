"""PeriLab HTTP server backend (the server PeriHub uses as external solver)."""

import os
from contextlib import ExitStack
from pathlib import Path

import requests

from .. import case as _case
from .base import ACTIVE, RESULTS, Backend, timestamp


class Api(Backend):
    poll_interval = 30

    def __init__(self, cfg, project=None):
        super().__init__(cfg, project)
        self.url = cfg["url"].rstrip("/")

    def _get(self, path, **kw):
        r = requests.get(self.url + path, timeout=kw.pop("timeout", 60), **kw)
        r.raise_for_status()
        return r

    def submit(self, case, dry_run=False):
        p = self.job_params(case)
        data = {"args": "-s --dry_run" if dry_run else "-s", "num_procs": str(p["ranks"]),
                "num_threads": str(p["threads"]), "user_id": self.cfg.get("user", "perilab-runner")}
        with ExitStack() as stack:
            files = [("input_file" if i == 0 else "extra_files", (f.name, stack.enter_context(open(f, "rb"))))
                     for i, f in enumerate(_case.upload_files(case))]
            r = requests.post(self.url + "/jobs", files=files, data=data, timeout=600)
        r.raise_for_status()
        d = r.json()
        job = d.get("id") or d.get("job_id")
        if not job:
            raise RuntimeError(f"no job id in server response: {d}")
        self.record_submit(case, job, ranks=p["ranks"])
        return str(job)

    def state(self, case):
        case = Path(case)
        s = _case.read_state(case)
        info = self._get(f"/jobs/{s['job_id']}").json()
        status = info.get("status")
        if status == "interrupted":  # server restart: resubmit, keep the old results aside
            n, limit = s.get("retries", 0), self.cfg.get("retries", 3)
            if n >= limit:
                self.record_status(case, "failed", error=f"interrupted, {limit} retries exhausted")
                return "failed", None, f"interrupted, {limit} retries exhausted"
            if (case / RESULTS).is_dir():
                os.replace(case / RESULTS, case / f"{RESULTS}_interrupted_{s['job_id']}")
            self.submit(case)
            _case.update_state(case, retries=n + 1)
            return "queued", None, f"resubmitted after interruption ({n + 1}/{limit})"
        if status in ACTIVE:
            if status != s.get("status"):
                self.record_status(case, status, started=timestamp(info.get("started_at")))
            return status, info.get("progress"), None
        final = "completed" if status == "completed" else "failed"
        detail = info.get("error") or (None if final == "completed" else f"server status {status!r}")
        self.record_status(case, final, timestamp(info.get("started_at")), timestamp(info.get("finished_at")), detail)
        return final, 1.0 if final == "completed" else None, detail

    def _download(self, job, name, dst):
        with requests.get(f"{self.url}/jobs/{job}/files/{name}", stream=True, timeout=600) as r:
            if r.status_code == 404:
                return False
            r.raise_for_status()
            part = dst.with_name(dst.name + ".part")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        os.replace(part, dst)
        return True

    def pull(self, case, patterns, exodus=False):
        case = Path(case)
        job = _case.read_state(case)["job_id"]
        res = case / RESULTS
        res.mkdir(exist_ok=True)
        (res / "perilab.log").write_text(self.log(case))
        listing = self._get(f"/jobs/{job}/files").json()
        if isinstance(listing, dict):  # {"files": [...]} or similar
            listing = next((v for v in listing.values() if isinstance(v, list)), [])
        names = [f if isinstance(f, str) else (f.get("name") or f.get("path")) for f in listing]
        got = [n for n in self.select(case, [n for n in names if n], patterns, exodus)
               if self._download(job, n, res / n.rsplit("/", 1)[-1])]
        return ["perilab.log", *got]

    def log(self, case):
        return self._get(f"/jobs/{_case.read_state(case)['job_id']}/log").text

    def capacity(self, active_ranks=()):
        h = self._get("/health").json()
        free = h.get("max_concurrent_jobs", float("inf")) - h.get("active_jobs", 0)
        free = min(free, self.cfg.get("max_parallel", float("inf")) - len(active_ranks))
        limits = [v for v in (self.cfg.get("max_parallel_ranks"), h.get("max_parallel_ranks")) if v is not None]
        limit = min(limits, default=None)
        used = max(sum(active_ranks), h.get("active_ranks", 0))  # the server also counts other users' jobs
        return max(0, free), (None if limit is None else max(0, limit - used))

    def version(self):
        try:
            h = self._get("/health").json()
        except requests.RequestException:
            return None
        return h.get("perilab_commit") or h.get("perilab_version")
