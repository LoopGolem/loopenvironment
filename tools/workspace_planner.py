# SPDX-License-Identifier: Apache-2.0
"""Provider-neutral planning and validation for the bounded workspace task."""
from dataclasses import dataclass
from threading import Event
from time import monotonic
from typing import Protocol

from experiments.registry_rpc import OPAQUE_ID, _matches
from experiments.workspace_document import CAPABILITY
from experiments.workspace_tasks import content_digest
from loopbridge.protocol import Fault


class PlanningStopped(Exception):
    def __init__(self, outcome, reason):
        self.outcome, self.reason = outcome, reason


@dataclass(frozen=True)
class PlanningContext:
    deadline: float
    cancelled: Event

    def remaining(self):
        if self.cancelled.is_set():
            raise PlanningStopped('cancelled', 'cancelled_before_dispatch')
        budget = self.deadline - monotonic()
        if budget <= 0:
            raise PlanningStopped('expired', 'task_deadline')
        return budget


class Planner(Protocol):
    def plan(self, objective: str, capabilities: tuple[dict, ...], context: PlanningContext) -> dict:
        """Produce a candidate JSON object. The executor validates it independently."""


def literal_content(objective):
    prefix, _, content = objective.partition(':')
    if prefix.strip().casefold() == 'create a document containing':
        return content.removeprefix(' ')


class DeterministicPlanner:
    def assess(self, objective, contract):
        content = literal_content(objective)
        effects = contract['independently_verified_effects']
        if content and any(effect['sha256'] == content_digest(content) for effect in effects):
            return {'outcome': 'completed'}

    def plan(self, objective, capabilities, context):
        context.remaining()
        content = literal_content(objective)
        if content is None:
            return {'outcome': 'unsupported_objective'}
        if not content.strip():
            return {'outcome': 'clarification_required'}
        document = next((item for item in capabilities if item['operation'] == CAPABILITY), None)
        if document is None:
            return {'outcome': 'unsupported_objective'}
        return dict(operation=CAPABILITY, resource_id=document['resource_id'],
                    payload={'content': content})


def validated_plan(candidate, capabilities):
    if type(candidate) is dict and candidate.keys() == {'outcome'}:
        outcome = candidate['outcome']
        if outcome in ('unsupported_objective', 'clarification_required'):
            raise PlanningStopped(outcome, 'planner_decision')
    if (type(candidate) is not dict or candidate.keys() != {'operation', 'resource_id', 'payload'}
            or type(candidate['operation']) is not str or not _matches(OPAQUE_ID, candidate['resource_id'])
            or type(candidate['payload']) is not dict or candidate['payload'].keys() != {'content'}):
        raise PlanningStopped('failed', 'invalid_planner_output')
    operation, resource, content = candidate['operation'], candidate['resource_id'], candidate['payload']['content']
    if operation != CAPABILITY:
        raise PlanningStopped('unsupported_objective', 'unknown_operation')
    if not any((operation, resource) == (item['operation'], item['resource_id']) for item in capabilities):
        raise PlanningStopped('authorization_denied', 'target_outside_catalogue')
    try:
        digest = content_digest(content)
    except Fault:
        raise PlanningStopped('failed', 'invalid_planner_payload') from None
    return dict(capability=operation, resource_id=resource, content=content, digest=digest)
