"""The Celery worker registers every task module, so beat's jobs and `.delay()` calls
find their task. Checked in a fresh interpreter, as `celery -A app.worker worker` starts."""

import subprocess
import sys
from pathlib import Path

from app.worker import celery_app

API_DIR = Path(__file__).resolve().parents[2]

SCRIPT = """
from app.worker import celery_app
celery_app.loader.import_default_modules()
print(" ".join(sorted(t for t in celery_app.tasks if t.startswith("app."))))
"""


def test_worker_registers_every_task_module_and_beat_job() -> None:
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=API_DIR,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.split()
    registered = set(out)
    task_modules = {
        f"app.tasks.{p.stem}"
        for p in (API_DIR / "app" / "tasks").glob("*.py")
        if ".task(" in p.read_text(encoding="utf-8")
        or "@celery_app.task" in p.read_text(encoding="utf-8")
    }
    assert task_modules <= set(celery_app.conf.include)
    beat_tasks = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert beat_tasks <= registered, beat_tasks - registered
    for module in task_modules:
        assert any(name.startswith(module + ".") for name in registered), module
