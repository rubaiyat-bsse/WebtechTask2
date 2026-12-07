from uuid import UUID

from fastapi import APIRouter, Response

from app.dependencies import CurrentUser, TaskServiceDependency
from app.schemas import ERROR_RESPONSES, Problem
from app.task_schemas import TaskCreate, TaskRead, TaskUpdate

router = APIRouter(
    prefix="/tasks",
    tags=["Tasks"],
    responses={
        401: {
            "description": "Missing or invalid access token",
            "headers": {"WWW-Authenticate": {"schema": {"type": "string"}}},
            "content": {"application/problem+json": {"schema": Problem.model_json_schema()}},
        },
        **{status: ERROR_RESPONSES[status] for status in (422, 500)},
    },
)


@router.post("", response_model=TaskRead, status_code=201)
def create_task(payload: TaskCreate, response: Response, user: CurrentUser, service: TaskServiceDependency):
    task = service.create(user.id, payload.title, payload.completed)
    response.headers["Location"] = f"/tasks/{task.id}"
    return task


@router.get("", response_model=list[TaskRead])
def list_tasks(user: CurrentUser, service: TaskServiceDependency):
    return service.list_owned(user.id)


@router.get("/{task_id}", response_model=TaskRead, responses={404: ERROR_RESPONSES[404]})
def get_task(task_id: UUID, user: CurrentUser, service: TaskServiceDependency):
    return service.get(user.id, task_id)


@router.put("/{task_id}", response_model=TaskRead, responses={404: ERROR_RESPONSES[404]})
def update_task(task_id: UUID, payload: TaskUpdate, user: CurrentUser, service: TaskServiceDependency):
    return service.replace(user.id, task_id, payload.title, payload.completed)


@router.delete("/{task_id}", status_code=204, responses={404: ERROR_RESPONSES[404]})
def delete_task(task_id: UUID, user: CurrentUser, service: TaskServiceDependency):
    service.delete(user.id, task_id)
    return Response(status_code=204)
