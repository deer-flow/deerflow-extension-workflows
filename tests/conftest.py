"""In-process Gateway runtime fixtures adapted from DeerFlow test_extension_agent_runs.py."""

from unittest.mock import AsyncMock

import pytest
import pytest_asyncio


@pytest.fixture
def gateway_host(monkeypatch):
    from fastapi import FastAPI, Request

    from app.gateway.auth.models import User
    from app.gateway.authz import AuthContext
    from app.gateway.extension_agent_runs import GatewayAgentRunsHost

    user = User(email="alice@example.com")
    app = FastAPI()
    load_user = AsyncMock(return_value=user)
    control = GatewayAgentRunsHost(app, load_user=load_user)
    request = Request({"type": "http", "app": app, "headers": [], "state": {}})
    request.state.user = user
    request.state.auth_source = "session"
    request.state.auth = AuthContext(user, ["threads:write", "threads:read", "runs:create", "runs:read", "runs:cancel"])
    monkeypatch.setattr("app.gateway.extension_agent_runs.resolve_route_permissions", AsyncMock(return_value=list(request.state.auth.permissions)))
    return control, request, load_user

@pytest_asyncio.fixture
async def gateway_runtime(gateway_host, monkeypatch, tmp_path):
    import asyncio

    from deerflow_extension_api.agent_runs import AGENT_RUNS_CONTEXT_KEY
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import MessagesState, StateGraph
    from langgraph.runtime import Runtime
    from langgraph.store.memory import InMemoryStore
    from langgraph.types import interrupt

    from deerflow.config.app_config import AppConfig, reset_app_config, set_app_config
    from deerflow.persistence.thread_meta.memory import MemoryThreadMetaStore
    from deerflow.runtime import RunManager
    from deerflow.runtime.events.store.memory import MemoryRunEventStore
    from deerflow.runtime.runs.store.memory import MemoryRunStore
    from deerflow.runtime.stream_bridge.memory import MemoryStreamBridge

    control, request, _ = gateway_host
    state = request.app.state
    state.agent_runs_host = control
    state.checkpointer = InMemorySaver()
    state.store = InMemoryStore()
    state.thread_store = MemoryThreadMetaStore(state.store)
    state.run_store = MemoryRunStore()
    state.run_manager = RunManager(store=state.run_store)
    state.run_event_store = MemoryRunEventStore()
    state.stream_bridge = MemoryStreamBridge()
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    set_app_config(AppConfig.model_validate({"sandbox": {"use": "deerflow.sandbox.local:LocalSandboxProvider"}}))
    entered = asyncio.Event()
    handles = []

    async def answer(state: MessagesState, runtime: Runtime):
        handles.append(runtime.context.get(AGENT_RUNS_CONTEXT_KEY))
        prompt = state["messages"][-1].content
        if prompt == "wait":
            entered.set()
            await getattr(request.app.state, "release_worker", asyncio.Event()).wait()
        if present := getattr(request.app.state, "present_worker_report", None):
            await present(prompt, runtime)
        if prompt == "approve":
            prompt = interrupt({"question": "Continue?"})
        return {"messages": [AIMessage(content=f"answer:{prompt}")]}

    def factory(*, config):
        if (settings := getattr(state, "observed_worker_settings", None)) is not None and "run_id" in config["context"]:
            context = config["context"]
            settings.append((config["recursion_limit"], context.get("thinking_enabled"), context.get("is_plan_mode")))
        builder = StateGraph(MessagesState)
        builder.add_node("answer", answer)
        builder.set_entry_point("answer")
        builder.set_finish_point("answer")
        from deerflow_extension_api import AgentAssemblyDescriptor

        from deerflow.agents.lead_agent.agent import LeadAgentAssembly

        descriptor = AgentAssemblyDescriptor(
            namespace="fixture",
            agent_name="lead-agent",
            requested_model=None,
            effective_model="fixture-model",
            model_parameters={"temperature": 0},
            thinking_enabled=False,
            reasoning_effort=None,
            base_prompt_hash="fixture-prompt",
            tools=(),
            middlewares=(),
            deferred_tool_names=(),
            enabled_skills=(),
            effective_policies={"skill_catalog_hash": "fixture-skills"},
        )
        return LeadAgentAssembly(graph=builder.compile(), descriptor=descriptor, effective_model="fixture-model")

    monkeypatch.setattr("app.gateway.services.resolve_agent_factory", lambda _: factory)
    try:
        yield control.bind(request), state, request, entered, handles
    finally:
        control.close()
        await state.run_manager.shutdown()
        reset_app_config()
