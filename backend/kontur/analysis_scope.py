"""Server-owned selection. Data closure precedes projection of scheduling edges."""

from typing import Literal

from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy import text

from .auth import StrictModel

S = "sources"
C = "scenarios"
BLOCKS = {
    "business": ("Бизнес и аудитория", "03"),
    "market": ("Исследование рынка", "05"),
    "plan": ("План реализации", "06"),
    "team": ("Команда и ФОТ", "08"),
    "capex": ("Капитальные затраты", "07"),
    "opex": ("Операционные расходы", "09"),
    "sales": ("Монетизация", "10"),
    "tax": ("Налоги", "11"),
    "funding": ("Финансирование", "12"),
    "model": ("Финансовое моделирование", C),
    "review": ("Экспертная проверка", "13", "14", "15", "16", "17"),
    "investment": ("Инвестиционные показатели", "18", "20"),
    "risks": ("Риски", "19"),
    "sensitivity": ("Анализ чувствительности", "21"),
    "advice": ("Рекомендации", "22"),
}
PRESETS = {
    "express": ["business", "market", "plan", "sales"],
    "planning": ["model"],
    "investment": list(BLOCKS),
}


class Intent(StrictModel):
    mode: Literal["express", "planning", "investment", "selective"] = "investment"
    blocks: list[str] = Field(default_factory=list, max_length=15)

    @model_validator(mode="after")
    def valid(self):
        if (
            (self.mode == "selective") != bool(self.blocks)
            or len(set(self.blocks)) != len(self.blocks)
            or set(self.blocks) - BLOCKS.keys()
        ):
            raise ValueError("Invalid analysis scope")
        return self


def initial(conn, project):
    value = conn.execute(
        text("SELECT intent FROM analysis_preferences WHERE project_id=:p"), {"p": project}
    ).scalar()
    return Intent.model_validate(value or {})


def plan(intent):
    from .agent_replay import provider_graph

    graph = provider_graph()
    chosen = set(PRESETS.get(intent.mode, intent.blocks))
    edges = {s.name: set(s.needs) for s in graph.steps}
    edges[C].update(("A-03", "A-05"))
    for name in ("A-07", "A-08", "A-09", "A-10", "A-11", "A-12"):
        edges[name].discard("A-05")
        if name != "A-10":
            edges[name].discard("A-03")
    edges["A-10"] -= {"A-08", "A-09"}
    for i in range(18, 23):
        edges[f"A-{i}"].discard("A-17")
    why = {}
    for key, (_, *targets) in BLOCKS.items():
        if key not in chosen:
            continue
        pending = [C if t == C else "A-" + t for t in targets]
        seen = set()
        while pending:
            k = pending.pop()
            if k not in seen:
                seen.add(k)
                why.setdefault(k, []).append(key)
                pending.extend(edges[k])
    nodes = [s.name for s in graph.steps if s.name in why]
    included = {
        k: why[t]
        for k, (_, first, *_) in BLOCKS.items()
        if (t := C if first == C else "A-" + first) in why
    }
    return dict(
        schema=1,
        labels={k: v[0] for k, v in BLOCKS.items()},
        mode=intent.mode,
        selected=[k for k in BLOCKS if k in chosen],
        included=included,
        nodes=nodes,
        roles=[k for k in nodes if k.startswith("A-")],
    )


def restrict(graph, selection):
    active = set(selection["nodes"])
    graph.steps = [s for s in graph.steps if s.name in active]
    for step in graph.steps:
        step.needs = [k for k in step.needs if k in active]
    return graph


def extension(conn, project, version, actor, settings, row, intent):
    """Only frozen, compatible, complete inputs may cross a workflow boundary."""
    from . import agent_replay as ar, iftp_provider
    from .workflow_state import steps, graph
    from .finance_adapter import digest
    from .workflow_executors import Blocked
    from .project_analysis import capture
    from .projects import project as find

    selection = plan(intent)
    old = steps(conn, row["id"])
    snap = row["snap"]
    if (
        not snap.get("analysis_plan")
        or snap["analysis_plan"].get("schema") != selection["schema"]
        or row["state"] != "SUCCEEDED"
        or not snap.get("provider_path")
        or row["controlled"] != settings.browser_mock_ai
        or snap.get("method") != ar.a.ECONOMIC_VERSION
        or snap.get("financial_prompt") != iftp_provider.PROMPT_VERSION
        or str(version) != snap["calculation_version"]
        or iftp_provider.held_roles(conn, row, old) != set()
        or not set(old) < set(selection["nodes"])
        or any(
            v["state"] != "SUCCEEDED" or (v["result"] or {}).get("technical_error")
            for v in old.values()
        )
    ):
        raise HTTPException(409, "Нужен завершённый анализ этой версии и дополнительные разделы.")
    current = capture(conn, find(conn, project, actor), actor, version, settings)
    if any(
        current.get(k) != snap.get(k)
        for k in ("description", "project_revision", "documents", "answers", "drafts", "industry")
    ):
        raise HTTPException(
            409, "Входные данные изменились. Проверьте версию и сохранённые результаты."
        )
    if C in old:
        try:
            ar.checked_inputs(conn, old[C]["result"]["scenarios"], project, snap, row["id"])
        except Blocked:
            raise HTTPException(409, "Не удалось подтвердить финансовые снимки.") from None
    prior = graph(conn, row)
    prior_plan = snap["analysis_plan"]
    if set(prior_plan["nodes"]) != old.keys() or any(
        not set(s.needs) <= old.keys() for s in prior.steps
    ):
        raise HTTPException(409)
    reuse = set(old)
    if "A-05" in selection["roles"] and "A-05" not in old:
        reuse.discard(S)
    stale = set(snap.get("analysis_plan", {}).get("stale", []))
    if "A-17" in selection["roles"] and "A-17" not in old:
        stale.update(k for k in old if "A-18" <= k <= "A-22")
    reuse -= stale
    new = [k for k in selection["roles"] if k not in reuse]
    selection.update(
        parent=str(row["id"]),
        reuse=sorted(reuse),
        new=new,
        stale=sorted(stale),
        new_nodes=[k for k in selection["nodes"] if k not in reuse],
    )
    selection["signature"] = digest(
        dict(
            plan=selection,
            version=str(version),
            inputs=snap["iftp2"],
            horizon=snap["horizon"],
            method=snap["method"],
            prompt=snap["financial_prompt"],
            terms={k: iftp_provider.role_policy(k) for k in new},
            research=current["research"],
            clarifications=snap.get("responses_by_role"),
            receipts={k: digest(v["result"]) for k, v in old.items()},
        )
    )
    return selection
