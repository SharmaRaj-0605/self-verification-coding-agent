from pathlib import Path
from celery import Celery
from veriforge_shared.config import settings
from veriforge_shared.store import Store
from .graph import VeriforgeAgent

celery = Celery("veriforge", broker=settings.redis_url, backend=settings.redis_url)


@celery.task(name="veriforge.run_task")
def run_task(task_id: str):
    store = Store(); store.load(); task = store.tasks[task_id]; project = store.projects[task.project_id]
    return VeriforgeAgent(store).run(task, Path(project.path)).public()
