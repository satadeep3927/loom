from typing import Generic, List

from ..core.handle import WorkflowHandle
from ..database import Database
from ..schemas.database import WorkflowInput
from ..schemas.workflow import InputT, StateT, Step


class CompiledWorkflow(Generic[InputT, StateT]):
    name: str
    description: str
    version: str
    module: str
    steps: List[Step]
    agent: str

    def __init__(
        self,
        name: str,
        description: str,
        version: str,
        module: str,
        steps: List[Step],
        agent: str = "",
    ):
        self.name = name
        self.description = description
        self.version = version
        self.module = module
        self.steps = steps
        self.agent = agent

    async def start(self, input: InputT, owner: str | None = None):
        workflow: WorkflowInput = {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "status": "RUNNING",
            "module": self.module,
            "steps": self.steps,
            "owner": owner or "",
            "agent": self.agent,
            "total_steps": len(self.steps),
        }
        async with Database[InputT, StateT]() as db:
            workflow_id = await db.create_workflow(workflow, input)
        return WorkflowHandle[InputT, StateT](workflow_id)
