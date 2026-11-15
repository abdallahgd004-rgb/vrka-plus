import tempfile
import threading
import unittest
from pathlib import Path

from vrka_core.candidates import DownloadState
from vrka_core.persistence import TaskStore
from vrka_core.scheduler import TaskCancelled, TaskScheduler
from vrka_core.tasks import TaskSpec


class PauseResumeTests(unittest.TestCase):
    def test_pause_resume_and_restart_preserve_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.json"
            started = threading.Event()
            def execute(record, context):
                started.set()
                while not context.cancel_event.wait(0.01):
                    pass
                raise TaskCancelled(record.task_id)

            scheduler = TaskScheduler(TaskStore(path), execute)
            task = scheduler.submit(TaskSpec.create("https://example.com/a", "video", {}))
            self.assertTrue(started.wait(2))
            self.assertTrue(scheduler.pause(task.task_id))
            self.assertTrue(scheduler.wait_for_idle(3))
            self.assertEqual(scheduler.get(task.task_id).state, DownloadState.PAUSED)
            self.assertTrue(scheduler.shutdown())
            restored = TaskScheduler(TaskStore(path), execute, auto_start=False)
            self.assertEqual(restored.get(task.task_id).state, DownloadState.PAUSED)
            self.assertTrue(restored.resume(task.task_id))
            self.assertEqual(restored.get(task.task_id).state, DownloadState.QUEUED)
            self.assertTrue(restored.shutdown())

    def test_crashed_task_is_requeued_and_paused_task_can_be_cancelled(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TaskStore(Path(directory) / "tasks.json")
            scheduler = TaskScheduler(store, lambda *_: None, auto_start=False)
            task = scheduler.submit(TaskSpec.create("https://example.com/a", "video", {}))
            scheduler.transition(task.task_id, DownloadState.DIRECT_ATTEMPT)
            recovered = TaskScheduler(store, lambda *_: None, auto_start=False)
            self.assertEqual(recovered.get(task.task_id).state, DownloadState.QUEUED)
            self.assertEqual(recovered.get(task.task_id).recovery_count, 1)
            self.assertTrue(recovered.pause(task.task_id))
            self.assertTrue(recovered.cancel(task.task_id))
            self.assertEqual(store.load(recover=True)[0].state, DownloadState.CANCELLED)
            self.assertTrue(recovered.shutdown())
            self.assertTrue(scheduler.shutdown())

    def test_pausing_queued_task_stays_paused_on_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TaskStore(Path(directory) / "tasks.json")
            scheduler = TaskScheduler(store, lambda *_: None, auto_start=False)
            task = scheduler.submit(TaskSpec.create("https://example.com/a", "video", {}))
            self.assertTrue(scheduler.pause(task.task_id))
            self.assertEqual(store.load(recover=True)[0].state, DownloadState.PAUSED)
            self.assertTrue(scheduler.resume(task.task_id))
            self.assertEqual(store.load()[0].state, DownloadState.QUEUED)
            self.assertTrue(scheduler.shutdown())
