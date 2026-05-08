from typing import TypedDict


class ProgressEntry(TypedDict):
    workflow_id: str
    workflow_name: str
    agent: str
    message: str
    current_step: int
    total_steps: int
    status: str


class ProgressResponse(TypedDict):
    owner: str
    workflows: list[ProgressEntry]
