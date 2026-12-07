from uuid import UUID, uuid4

from app.domain.task import Task
from app.errors import NotFound
from app.repositories.task_repository import TaskRepository


class TaskService:
    def __init__(self, repository: TaskRepository):
        self.repository = repository

    def create(self, owner_id: UUID, title: str, completed: bool) -> Task:
        task = Task(id=uuid4(), owner_id=owner_id, title=title, completed=completed)
        self.repository.add(task)
        return task

    def list_owned(self, owner_id: UUID) -> list[Task]:
        return self.repository.list_owned(owner_id)

    def get(self, owner_id: UUID, task_id: UUID) -> Task:
        task = self.repository.get_owned(task_id, owner_id)
        if task is None:
            raise NotFound("Task does not exist.")
        return task

    def replace(self, owner_id: UUID, task_id: UUID, title: str, completed: bool) -> Task:
        task = Task(id=task_id, owner_id=owner_id, title=title, completed=completed)
        if not self.repository.replace_owned(task):
            raise NotFound("Task does not exist.")
        return task

    def delete(self, owner_id: UUID, task_id: UUID) -> None:
        if not self.repository.delete_owned(task_id, owner_id):
            raise NotFound("Task does not exist.")
