"""Tests for AI-native progress tracking."""

import uuid

import pytest

import loom
from loom.decorators.workflow import step, workflow
from loom.progress import get_progress
from loom.schemas.progress import ProgressEntry, ProgressResponse


def _uid():
    return uuid.uuid4().hex[:8]


class ProgressInput(dict):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        for k, v in kwargs.items():
            setattr(self, k, v)


class ProgressState(dict):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        for k, v in kwargs.items():
            setattr(self, k, v)


# --- Decorator Tests ---


def test_workflow_decorator_stores_agent():
    @workflow(name="TestWF", agent="Robin")
    class TestWF(loom.Workflow[ProgressInput, ProgressState]):
        @step(name="s1")
        async def s1(self, ctx):
            pass

    assert TestWF._workflow_agent == "Robin"


def test_workflow_decorator_agent_defaults_empty():
    @workflow(name="TestWF")
    class TestWF(loom.Workflow[ProgressInput, ProgressState]):
        @step(name="s1")
        async def s1(self, ctx):
            pass

    assert TestWF._workflow_agent == ""


def test_step_description_is_stored():
    @step(name="s1", description="doing something")
    async def s1(self, ctx):
        pass

    assert s1._step_description == "doing something"


def test_step_description_defaults_empty():
    @step(name="s1")
    async def s1(self, ctx):
        pass

    assert s1._step_description == ""


# --- Database / Migration Tests ---


@pytest.mark.asyncio
async def test_create_workflow_stores_owner(test_db):
    @workflow(name="OwnerTest", agent="Robin")
    class OwnerWF(loom.Workflow[ProgressInput, ProgressState]):
        @step(name="s1")
        async def s1(self, ctx):
            pass

    compiled = OwnerWF.compile()
    workflow_id = await test_db.create_workflow(
        {
            "name": compiled.name,
            "description": compiled.description,
            "version": compiled.version,
            "status": "RUNNING",
            "module": compiled.module,
            "steps": compiled.steps,
            "owner": f"owner_{_uid()}",
            "agent": compiled.agent,
            "total_steps": len(compiled.steps),
        },
        {"test": "input"},
    )

    info = await test_db.get_workflow_info(workflow_id)
    assert info["agent"] == "Robin"
    assert info["total_steps"] == 1
    assert "owner" in info


@pytest.mark.asyncio
async def test_create_workflow_without_owner(test_db):
    @workflow(name="NoOwner")
    class NoOwnerWF(loom.Workflow[ProgressInput, ProgressState]):
        @step(name="s1")
        async def s1(self, ctx):
            pass

    compiled = NoOwnerWF.compile()
    workflow_id = await test_db.create_workflow(
        {
            "name": compiled.name,
            "description": compiled.description,
            "version": compiled.version,
            "status": "RUNNING",
            "module": compiled.module,
            "steps": compiled.steps,
            "owner": "",
            "agent": compiled.agent,
            "total_steps": len(compiled.steps),
        },
        {"test": "input"},
    )

    info = await test_db.get_workflow_info(workflow_id)
    assert info["owner"] == ""


# --- get_progress Tests ---


@pytest.mark.asyncio
async def test_get_progress_empty_owner(test_db):
    result = await test_db.get_progress(f"nonexistent_{_uid()}")
    assert result == []


@pytest.mark.asyncio
async def test_get_progress_with_active_workflows(test_db):
    owner = f"multi_{_uid()}"
    workflow_ids = []

    for i in range(2):
        workflow_id = test_db._create_id()
        workflow_ids.append(workflow_id)
        await test_db.execute(
            """
            INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                workflow_id,
                f"TestWF_{i}",
                "",
                "1.0.0",
                "RUNNING",
                "test_module",
                '{"test": true}',
                owner,
                "Robin",
                3,
            ),
        )
        await test_db.execute(
            """
            INSERT INTO events (workflow_id, type, payload)
            VALUES (?, 'STEP_START', ?)
            """,
            (workflow_id, f'{{"step_name": "step_{i}", "step_description": "doing step {i}"}}'),
        )

    result = await test_db.get_progress(owner)
    assert len(result) == 2
    result_ids = {r["workflow_id"] for r in result}
    assert result_ids == set(workflow_ids)
    for entry in result:
        assert entry["agent"] == "Robin"
        assert "Robin is" in entry["message"]
        assert entry["current_step"] == 1
        assert entry["total_steps"] == 3
        assert entry["status"] == "RUNNING"


@pytest.mark.asyncio
async def test_get_progress_filters_by_owner(test_db):
    owner_a = f"owner_a_{_uid()}"
    owner_b = f"owner_b_{_uid()}"
    wf_a = f"wf_a_{_uid()}"
    wf_b = f"wf_b_{_uid()}"

    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf_a, "WF_A", "", "1.0.0", "RUNNING", "m1", '{}', owner_a, "Robin", 1),
    )
    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf_b, "WF_B", "", "1.0.0", "RUNNING", "m2", '{}', owner_b, "Atlas", 1),
    )

    a_result = await test_db.get_progress(owner_a)
    b_result = await test_db.get_progress(owner_b)

    assert len(a_result) == 1
    assert a_result[0]["workflow_id"] == wf_a
    assert a_result[0]["agent"] == "Robin"
    assert len(b_result) == 1
    assert b_result[0]["workflow_id"] == wf_b
    assert b_result[0]["agent"] == "Atlas"


@pytest.mark.asyncio
async def test_get_progress_excludes_completed(test_db):
    owner = f"exclude_{_uid()}"
    wf_running = f"wf_r_{_uid()}"
    wf_done = f"wf_d_{_uid()}"

    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf_running, "WF_R", "", "1.0.0", "RUNNING", "m1", '{}', owner, "Robin", 1),
    )
    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf_done, "WF_D", "", "1.0.0", "COMPLETED", "m2", '{}', owner, "Robin", 1),
    )

    result = await test_db.get_progress(owner)
    assert len(result) == 1
    assert result[0]["workflow_id"] == wf_running


@pytest.mark.asyncio
async def test_get_progress_message_no_agent(test_db):
    owner = f"no_agent_{_uid()}"
    wf = f"wf_na_{_uid()}"

    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf, "WF", "", "1.0.0", "RUNNING", "m1", '{}', owner, "", 3),
    )
    await test_db.execute(
        """
        INSERT INTO events (workflow_id, type, payload)
        VALUES (?, 'STEP_START', ?)
        """,
        (wf, '{"step_name": "s1", "step_description": "processing data"}'),
    )

    result = await test_db.get_progress(owner)
    assert len(result) == 1
    assert result[0]["workflow_id"] == wf
    assert result[0]["message"] == "processing data"


@pytest.mark.asyncio
async def test_get_progress_message_no_description(test_db):
    owner = f"no_desc_{_uid()}"
    wf = f"wf_nd_{_uid()}"

    await test_db.execute(
        """
        INSERT INTO workflows (id, name, description, version, status, module, input, owner, agent, total_steps)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (wf, "WF", "", "1.0.0", "RUNNING", "m1", '{}', owner, "Robin", 3),
    )

    result = await test_db.get_progress(owner)
    assert len(result) == 1
    assert result[0]["workflow_id"] == wf
    assert result[0]["message"] == "Starting..."


# --- Public API Tests ---


@pytest.mark.asyncio
async def test_get_progress_public_api():
    result = await get_progress(owner=f"nonexistent_{_uid()}")
    assert result["owner"].startswith("nonexistent_")
    assert result["workflows"] == []
    assert isinstance(result, dict)


# --- Integration Test ---


@pytest.mark.asyncio
async def test_full_progress_flow(test_db):
    """End-to-end: define workflow, start it, query progress."""
    @workflow(name="IntegrationWF", agent="Robin")
    class IntegrationWF(loom.Workflow[ProgressInput, ProgressState]):
        @step(name="step_one", description="initializing the process")
        async def step_one(self, ctx):
            pass

        @step(name="step_two", description="finalizing results")
        async def step_two(self, ctx):
            pass

    compiled = IntegrationWF.compile()
    assert compiled.agent == "Robin"
    assert len(compiled.steps) == 2

    owner = f"integ_{_uid()}"
    workflow_id = await test_db.create_workflow(
        {
            "name": compiled.name,
            "description": compiled.description,
            "version": compiled.version,
            "status": "RUNNING",
            "module": compiled.module,
            "steps": compiled.steps,
            "owner": owner,
            "agent": compiled.agent,
            "total_steps": len(compiled.steps),
        },
        {"test": "input"},
    )

    await test_db.execute(
        """
        INSERT INTO events (workflow_id, type, payload)
        VALUES (?, 'STEP_START', ?)
        """,
        (
            workflow_id,
            '{"step_name": "step_one", "step_description": "initializing the process", "step_fn": "step_one"}',
        ),
    )

    result = await test_db.get_progress(owner)
    assert len(result) == 1
    entry = result[0]
    assert entry["workflow_id"] == workflow_id
    assert entry["workflow_name"] == "IntegrationWF"
    assert entry["agent"] == "Robin"
    assert entry["message"] == "Robin is initializing the process"
    assert entry["current_step"] == 1
    assert entry["total_steps"] == 2
    assert entry["status"] == "RUNNING"
