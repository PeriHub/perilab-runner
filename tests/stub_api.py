"""Local stub of the PeriLab HTTP server: each submitted job walks through a scripted list of statuses."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FILES = [{"name": "results/out.csv"}, "model_2026.log", "box.txt", "results/out.e", "console.txt", "job.json"]


class Stub:
    def __init__(self, scripts, commit="abc1234"):
        self.scripts = list(scripts)  # one status list per submission, in order
        self.jobs, self.logs, self.posts, self.commit = {}, {}, [], commit
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, code=200):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                job = f"j{len(stub.posts)}"
                stub.posts.append(body)
                script = stub.scripts.pop(0)  # [statuses] or ([statuses], log text)
                statuses, log = script if isinstance(script, tuple) else (script, None)
                stub.jobs[job] = list(statuses)
                stub.logs[job] = log or f"PeriLab version: 3.0.0\nlog of {job}\n"
                self.send({"id": job})

            def do_GET(self):
                parts = self.path.strip("/").split("/", 3)
                if parts == ["health"]:
                    active = sum(1 for s in stub.jobs.values() if s[0] in ("queued", "running"))
                    return self.send({"max_concurrent_jobs": 4, "active_jobs": active,
                                      "perilab_commit": stub.commit, "perilab_version": "3.0.0"})
                job = parts[1] if len(parts) > 1 else None
                if job not in stub.jobs:
                    return self.send({"error": "no such job"}, 404)
                if len(parts) == 2:
                    seq = stub.jobs[job]
                    status = seq.pop(0) if len(seq) > 1 else seq[0]
                    return self.send({"status": status, "started_at": 100.0, "finished_at": 160.0})
                if parts[2] == "log":
                    return self.send(stub.logs[job].encode())
                if len(parts) == 3:
                    return self.send({"files": FILES})
                names = [f if isinstance(f, str) else f["name"] for f in FILES]
                if parts[3] in names:
                    if parts[3].endswith(".log"):
                        return self.send(stub.logs[job].encode())
                    if parts[3].endswith(".csv"):
                        return self.send(f"Time,F\n0.1,1.0\n# {job}\n".encode())
                    return self.send(f"{job}:{parts[3]}".encode())
                return self.send({"error": "no such file"}, 404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
