"""The approved corrective actions, and a choice between them without a model."""

import tomllib
from collections.abc import Sequence
from functools import lru_cache
from importlib.resources import files

from pydantic import BaseModel

from rootcause.anomaly.analysis import Anomaly
from rootcause.investigation.findings import ActionChoice


class RunbookAction(BaseModel):
    id: str
    title: str
    signals: list[str]  # metrics whose change makes the action worth considering
    action: str
    risk: str
    verification: str
    rollback: str
    prevention: str


@lru_cache
def approved_actions() -> dict[str, RunbookAction]:
    text = (files("rootcause.investigation") / "runbooks.toml").read_text("utf-8")
    actions = [RunbookAction.model_validate(entry) for entry in tomllib.loads(text)["action"]]
    return {action.id: action for action in actions}


def choose_actions(service: str, anomalies: Sequence[Anomaly]) -> list[ActionChoice]:
    """The most specific action for the strongest change, then the general rollback."""
    own = [anomaly for anomaly in anomalies if anomaly.service == service]
    if not own:
        return []
    metric = max(own, key=lambda anomaly: anomaly.score).metric
    fitting = [action.id for action in approved_actions().values() if metric in action.signals]
    fitting.sort(key=lambda name: len(approved_actions()[name].signals))
    reason = f"The strongest change of {service} is in its {metric}."
    # `dict.fromkeys` removes the second one if both are the same.
    chosen = dict.fromkeys(fitting[:1] + fitting[-1:])
    return [ActionChoice(action_id=name, service=service, reason=reason) for name in chosen]
