"""Qt bridges between the (thread-based) process core and the GUI."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal

from openfoam_gui.core.runner import JobOptions, ProcessJob, ProcessResult


class JobBridge(QObject):
    """Runs a callable in a worker QThread and reports via ``finished``."""

    finished = Signal(str, object)  # job_id, result (exception instance on failure)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._threads: dict[str, QThread] = {}

    def run(self, job_id: str, fn, *args, **kwargs) -> None:
        class Worker(QThread):
            def __init__(self):
                super().__init__()
                self.result = None  # type: object

            def run(self):  # noqa: D102 - QThread API
                try:
                    self.result = fn(*args, **kwargs)
                except Exception as exc:  # surfaced to the UI, never crashes it
                    self.result = exc

        worker = Worker()
        worker.finished.connect(lambda: self._deliver(job_id, worker))
        self._threads[job_id] = worker
        worker.start()

    def _deliver(self, job_id: str, worker) -> None:
        self._threads.pop(job_id, None)
        result = getattr(worker, "result", None)
        self.finished.emit(job_id, result)
        worker.deleteLater()


class StreamingJob(QObject):
    """Wraps a ProcessJob, re-emitting its callbacks as Qt signals."""

    line = Signal(str, str, str)  # job_id, line, stream
    finished = Signal(str, object)  # job_id, ProcessResult

    def __init__(self, job_id: str, description: str, parent=None):
        super().__init__(parent)
        self.job_id = job_id
        self.description = description
        self.process: ProcessJob | None = None

    def start(self, argv: list[str], options: JobOptions) -> ProcessJob:
        def on_line(line: str, stream: str) -> None:
            self.line.emit(self.job_id, line, stream)

        def on_finished(result: ProcessResult) -> None:
            self.finished.emit(self.job_id, result)

        self.process = ProcessJob(argv, options, on_line=on_line, on_finished=on_finished)
        self.process.start()
        return self.process

    def cancel(self) -> None:
        if self.process is not None:
            self.process.cancel()
