from threading import Lock
from uuid import UUID

from app.domain.task import Task


class TaskRepository:
    def __init__(self):
        self._tasks: list[Task] = []
        self._lock = Lock()

    def add(self, task: Task) -> None:
        with self._lock:
            self._tasks.append(task)

    def list_owned(self, owner_id: UUID) -> list[Task]:
        with self._lock:
            return [task for task in self._tasks if task.owner_id == owner_id]

    def _owned_index(self, task_id: UUID, owner_id: UUID) -> int | None:
        for index, task in enumerate(self._tasks):
            if task.id == task_id and task.owner_id == owner_id:
                return index
        return None

    def get_owned(self, task_id: UUID, owner_id: UUID) -> Task | None:
        with self._lock:
            index = self._owned_index(task_id, owner_id)
            if index is None:
                return None
            return self._tasks[index]

    def replace_owned(self, task: Task) -> bool:
        with self._lock:
            index = self._owned_index(task.id, task.owner_id)
            if index is None:
                return False
            self._tasks[index] = task
            return True

    def delete_owned(self, task_id: UUID, owner_id: UUID) -> bool:
        with self._lock:
            index = self._owned_index(task_id, owner_id)
            if index is None:
                return False
            del self._tasks[index]
            return True
