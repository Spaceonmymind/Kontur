"""Closed declarative workflow vocabulary."""

from graphlib import TopologicalSorter
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from .auth import StrictModel
from .research_inputs import Assumptions

Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")]


class Mock(StrictModel):
    kind: Literal["mock"]
    value: str = Field(max_length=400)
    fail: bool = False


class Document(StrictModel):
    kind: Literal["document"]
    document: UUID
    version: int = Field(ge=1)


class Research(StrictModel):
    kind: Literal["research"]
    job: UUID


class Search(StrictModel):
    kind: Literal["search"]
    query: str = Field(min_length=1, max_length=200)


class AnalysisTemplate(StrictModel):
    name: Name
    version: int = Field(ge=1)


class Calculate(StrictModel):
    kind: Literal["calculate"]
    case: Literal["baseline", "start_october", "horizon_6"]
    analysis: AnalysisTemplate | None = None


class ApprovedExperiment(StrictModel):
    kind: Literal["approved_experiment"]
    assumptions: Assumptions
    analysis: AnalysisTemplate | None = None


class AI(StrictModel):
    kind: Literal["ai"]
    role: str = Field(pattern=r"^A-(0[1-9]|1[0-9]|2[0-4])$")
    prompt: Name
    policy_revision: int = Field(ge=1)
    prompt_revision: int = Field(ge=1)


class FinancialAgent(AI):
    kind: Literal["financial_agent"]
    role: str = Field(pattern=r"^A-(0[2-9]|1[0-2])$")


REVIEW_ROLES = frozenset({"A-13", "A-14", "A-15", "A-16"})


class ReviewSnapshot(StrictModel):
    kind: Literal["review_snapshot"]
    previous_run: UUID | None = None


class ReviewFeedback(StrictModel):
    kind: Literal["review_feedback"]
    previous_run: UUID


class FinancialReview(AI):
    kind: Literal["financial_review"]
    role: Literal["A-13", "A-14", "A-15", "A-16", "A-17"]
    max_reserve_rub: Decimal = Field(Decimal("1"), gt=0, le=5)


INVESTMENT_ROLES = frozenset({"A-18", "A-19", "A-20", "A-21", "A-22"})


class InvestmentInput(StrictModel):
    kind: Literal["investment_input"]
    baseline: UUID | None = None
    prototype_batch: bool = False
    alternatives: list[UUID] = Field(default_factory=list, max_length=2)
    review_run: UUID | None = None
    subject_scenario: bool = False


class InvestmentRole(AI):
    kind: Literal["investment_role"]
    role: Literal["A-18", "A-19", "A-20", "A-21", "A-22"]


class InvestmentResult(StrictModel):
    kind: Literal["investment_result"]


class Approval(StrictModel):
    kind: Literal["approval"]
    parameter: Name
    original: str = Field(max_length=200)
    proposed: str = Field(max_length=200)


class ProjectEvidence(StrictModel):
    kind: Literal["project_evidence"]


class PrototypeScenarioBatch(StrictModel):
    kind: Literal["prototype_scenario_batch"]


class Verify(StrictModel):
    kind: Literal["verify"]


class ControlledOpinion(StrictModel):
    kind: Literal["controlled_opinion"]
    role: str = Field(pattern=r"^A-(1[3-9]|2[0-2])$")


Executor = Annotated[
    ControlledOpinion | Mock | Document | Research | Search | Calculate | ApprovedExperiment | AI | FinancialAgent
    | ReviewSnapshot | ReviewFeedback | FinancialReview
    | InvestmentInput | InvestmentRole | InvestmentResult | Approval | ProjectEvidence | PrototypeScenarioBatch | Verify,
    Field(discriminator="kind"),
]


class Step(StrictModel):
    name: Name
    executor: Executor
    needs: list[Name] = Field(default_factory=list, max_length=8)
    when: Literal["always", "approved", "rejected"] = "always"


class Definition(StrictModel):
    steps: list[Step] = Field(min_length=1, max_length=21)
    parallelism: int = Field(2, ge=1, le=4)
    seconds: int = Field(900, ge=15, le=3600)
    context_bytes: int = Field(16000, ge=512, le=64000)
    max_ai_calls: int = Field(0, ge=0, le=21)
    budget_rub: Decimal = Field(Decimal("0"), ge=0, le=50)
    retries: int = Field(1, ge=0, le=2)

    @model_validator(mode="after")
    def graph(self):
        names = {step.name: step for step in self.steps}
        if len(names) != len(self.steps):
            raise ValueError("duplicate step")
        if len(self.steps)>18 and not any(s.executor.kind=="controlled_opinion" for s in self.steps):
            raise ValueError("too many steps")
        if self.max_ai_calls>13 and not (self.max_ai_calls in (19,21) and sum(s.executor.kind=="controlled_opinion" for s in self.steps)==10):
            roles = [s for s in self.steps if getattr(s.executor, "role", None)]
            if (self.max_ai_calls > len(roles) or self.retries or
                not any(s.executor.kind=="prototype_scenario_batch" and s.name=="scenarios" for s in self.steps)
                or not any(s.executor.kind=="controlled_opinion" for s in roles)
                or any(s.name!=s.executor.role or not (s.executor.kind=="controlled_opinion" or
                       (s.executor.kind=="financial_agent" and s.executor.prompt=="iftp2_provider")) for s in roles)):
                raise ValueError("invalid pilot limit")
        screening = any(s.executor.kind == "review_snapshot" for s in self.steps)
        if any(s.executor.kind == "investment_result" for s in self.steps) and any(
            s.executor.kind in {"approval", "calculate", "approved_experiment"} for s in self.steps
        ):
            raise ValueError("investment result is a read-only handoff")
        for step in self.steps:
            if len(set(step.needs)) != len(step.needs) or set(step.needs) - names.keys():
                raise ValueError("invalid dependency")
            if step.when != "always" and (
                len(step.needs) != 1 or names[step.needs[0]].executor.kind != "approval"
            ):
                raise ValueError("condition requires one approval")
            if step.executor.kind in ("approval", "verify") and not step.needs:
                raise ValueError("executor requires inputs")
            parents = [names[name] for name in step.needs]
            cfg = step.executor
            if cfg.kind == "approved_experiment" and (
                len(parents) != 1 or parents[0].executor.kind != "approval"
                or len(parents[0].needs) != 1
                or getattr(names[parents[0].needs[0]].executor, "role", None) != "A-17"
            ):
                raise ValueError("experiment requires approval after independent arbitration")
            if cfg.kind == "review_snapshot":
                kinds = [p.executor.kind for p in parents]
                if ("financial_agent" not in kinds or not {"document", "research", "project_evidence"}.intersection(kinds)
                    or set(kinds) - {"financial_agent", "document", "research", "project_evidence", "prototype_scenario_batch"}):
                    raise ValueError("review snapshot requires author and source steps")
                for author in (p for p in parents if p.executor.kind == "financial_agent"):
                    feedback = [
                        names[n].executor.previous_run for n in author.needs
                        if names[n].executor.kind == "review_feedback"
                    ]
                    if feedback != ([cfg.previous_run] if cfg.previous_run else []):
                        raise ValueError("review revision requires its original feedback")
            if cfg.kind == "review_feedback" and parents:
                raise ValueError("feedback reads only a previous review")
            if cfg.kind == "financial_review":
                snapshots = [p for p in parents if p.executor.kind == "review_snapshot"]
                reviews = [p for p in parents if p.executor.kind == "financial_review"]
                if len(snapshots) != 1:
                    raise ValueError("review requires one snapshot")
                if cfg.role == "A-17":
                    if (len(parents) != 5 or {p.executor.role for p in reviews} != REVIEW_ROLES
                        or any(p.needs != [snapshots[0].name] for p in reviews)):
                        raise ValueError("referee requires four reviews of the same snapshot")
                elif len(parents) != 1:
                    raise ValueError("validators receive only the snapshot")
            if cfg.kind == "investment_input":
                if cfg.prototype_batch:
                    if cfg.baseline or cfg.alternatives or cfg.review_run or cfg.subject_scenario or {
                        parent.executor.kind for parent in parents
                    } != {"project_evidence", "financial_agent", "financial_review", "prototype_scenario_batch"}:
                        raise ValueError("prototype investment requires calculated and reviewed scenario results")
                else:
                    if cfg.baseline is None or cfg.baseline in cfg.alternatives or len(set(cfg.alternatives)) != len(cfg.alternatives):
                        raise ValueError("invalid calculation selection")
                    if any(p.executor.kind not in {"document", "research"} for p in parents):
                        raise ValueError("invalid investment source")
            if cfg.kind == "investment_role" and (
                len(parents) != 1 or parents[0].executor.kind != "investment_input"
            ):
                raise ValueError("investment roles require an analysis input")
            if cfg.kind == "investment_result":
                inputs = [p for p in parents if p.executor.kind == "investment_input"]
                analyses = [p for p in parents if p.executor.kind == "investment_role"]
                if (len(inputs) != 1 or len(parents) != 6
                    or {p.executor.role for p in analyses} != INVESTMENT_ROLES
                    or any(p.needs != [inputs[0].name] for p in analyses)):
                    raise ValueError("analysis requires five roles of the same snapshot")
            if screening and cfg.kind == "approval" and (
                len(parents) != 1
                or parents[0].executor.kind != "financial_review"
                or parents[0].executor.role != "A-17"
            ):
                raise ValueError("review approval requires referee")
        tuple(TopologicalSorter({s.name: s.needs for s in self.steps}).static_order())
        return self
