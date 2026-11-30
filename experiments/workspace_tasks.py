# SPDX-License-Identifier: Apache-2.0
"""Owner-provisioned authorization for one bounded task per objective revision."""
from dataclasses import dataclass
from hashlib import sha256

from experiments.durable_objective_registry import _valid_wall
from experiments.registry_rpc import OPAQUE_ID, _integer, _matches
from experiments.workspace_document import CAPABILITY, MAX_CONTENT, DocumentCreate
from loopbridge.authority import fail

VERSION = 'workspace-task/1'
POLICY_PREFIX = 'task_policy:'
BINDING = {'objective_id', 'accepted_revision', 'executor_id'}


@dataclass(frozen=True)
class Delegation:
    environment_id: str
    executor_id: str
    executor_principal: str
    objective_issuer: str
    grant_issuer: str
    resource_id: str
    expires_at: float
    approval: str = 'automatic'
    supervision: str = 'autonomous'
    supervisors: tuple[str, ...] = ()
    observers: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.supervisors) is not tuple or type(self.observers) is not tuple:
            raise ValueError('invalid_task_delegation')
        identities = (self.environment_id, self.executor_id, self.executor_principal,
                      self.objective_issuer, self.grant_issuer, self.resource_id,
                      *self.supervisors, *self.observers)
        if (not all(_matches(OPAQUE_ID, value) for value in identities)
                or self.executor_principal in (self.grant_issuer, self.objective_issuer, *self.supervisors)
                or not _valid_wall(self.expires_at) or self.approval not in ('automatic', 'manual')
                or self.supervision not in ('autonomous', 'supervised')):
            raise ValueError('invalid_task_delegation')

    @property
    def provenance(self):
        return POLICY_PREFIX + self.environment_id


class TaskAuthority:
    """Runs in the trusted workspace broker with its identity mutex held."""
    def __init__(self, delegation):
        self.delegation = delegation
        self.active = True
        self.issued = {}

    def validate(self, effects):
        policy = self.delegation
        with effects.access.identity_snapshot() as (_, enrolled):
            if (policy.resource_id not in effects.adapter.resources
                    or not all(map(enrolled, (policy.executor_principal, policy.grant_issuer,
                                              policy.objective_issuer, *policy.supervisors, *policy.observers)))):
                raise ValueError('invalid_task_delegation')

    def require(self, tx, enrolled, actor, params):
        policy = self.delegation
        target = tx.target(params['objective_id'])
        if (not self.active or actor != policy.executor_principal or not enrolled(policy.grant_issuer)
                or not enrolled(policy.objective_issuer) or params['executor_id'] != policy.executor_id
                or target is None or target.principal != actor or target.executor_id != policy.executor_id
                or target.executor_state != 'available' or target.objective_state != 'accepted'
                or target.objective_revision != params['accepted_revision']):
            fail('denied')
        issuer, objective = tx.objective_details(params['objective_id'])
        if issuer != policy.objective_issuer:
            fail('denied')
        tx.deadline = min(tx.deadline, policy.expires_at, target.deadline)
        if tx.sample() >= tx.deadline:
            fail('authorization_expired', -32060)
        return policy, objective

    def authorize(self, tx, enrolled, actor, scope, params):
        policy, objective = self.require(tx, enrolled, actor, params)
        if (params['environment_id'] != policy.environment_id or scope.resource_id != policy.resource_id
                or scope.capability != CAPABILITY or params['digest'] != scope.digest):
            fail('denied')
        literal = document_directive(objective)
        if literal is None:
            fail('unsupported_objective', -32066)
        if not literal.strip():
            fail('clarification_required', -32065)
        if params['content'] != literal:
            fail('denied')
        if policy.approval == 'manual':
            fail('operator_review_required', -32064)
        return policy

    @staticmethod
    def entries(policy, scope):
        yield policy.grant_issuer, 'authorize', scope
        for permission in ('perform', 'status', 'audit'):
            yield policy.executor_principal, permission, scope
        if policy.supervision == 'autonomous':
            yield policy.executor_principal, 'continue', scope
        for supervisor in policy.supervisors:
            for permission in ('step', 'continue', 'pause', 'cancel', 'status', 'audit'):
                yield supervisor, permission, scope
        for observer in policy.observers:
            yield observer, 'status', scope
            yield observer, 'audit', scope

    def revoke(self, effects):
        with effects.access.identity_snapshot():
            self.active = False
            for key, grant in self.issued.items():
                if key[1] not in ('status', 'audit') and effects._grants.get(key) == grant:
                    del effects._grants[key]
            self.issued.clear()


def validate_binding(params):
    if (not _matches(OPAQUE_ID, params['objective_id']) or not _matches(OPAQUE_ID, params['executor_id'])
            or not _integer(params['accepted_revision'], 2**53 - 1)):
        fail('invalid_params', -32602)


def catalogue(policy):
    return dict(version=VERSION, environment_id=policy.environment_id, approval=policy.approval,
                supervision=policy.supervision,
                capabilities=[dict(operation=CAPABILITY, resource_id=policy.resource_id,
                                   max_utf8_bytes=MAX_CONTENT)])


def document_directive(objective):
    """Return the exact bytes-as-text criterion for the reference task form."""
    prefix, _, content = objective.partition(':')
    if prefix.strip().casefold() != 'create a document containing':
        return None
    return content.removeprefix(' ')


def content_digest(content):
    return sha256(DocumentCreate.validate_request(content)).hexdigest()


def project(attempt, latest, admission, prepared_revision, dispatched_revision,
            observed_revision, confirmed_revision, *, objective, authority_failure=None):
    """Compare the verified effect to the independent criterion in the accepted objective."""
    scope = attempt.scope
    state, effect = latest.state, latest.effect
    confirmed = (state in ('completed', 'reconciled') and effect == 'confirmed'
                 and confirmed_revision == latest.revision
                 and dispatched_revision is not None and observed_revision is not None
                 and dispatched_revision < observed_revision < confirmed_revision)
    if confirmed:
        literal = document_directive(objective)
        matches = (literal is not None and bool(literal.strip())
                   and sha256(literal.encode('utf-8')).hexdigest() == scope.digest)
        outcome = 'completed' if matches else 'operator_review_required'
    elif state == 'cancelled':
        outcome = 'cancelled'
    elif state == 'expired' or authority_failure == 'expired':
        outcome = 'expired'
    elif state == 'revoked' or authority_failure == 'revoked':
        outcome = 'authorization_denied'
    elif state in ('failed', 'interrupted'):
        outcome = 'failed'
    elif state in ('uncertain', 'completed', 'reconciled'):
        outcome = 'uncertain'
    elif latest.supervision == 'paused':
        outcome = 'paused'
    else:
        outcome = 'in_progress'
    return dict(
        version=VERSION, task_id=scope.objective_id, objective_id=scope.objective_id,
        accepted_revision=scope.accepted_revision, executor_id=scope.executor_id,
        environment_id=admission.reason.removeprefix(POLICY_PREFIX), attempt_id=scope.attempt_id,
        capability=scope.capability, resource_id=scope.resource_id, digest=scope.digest,
        authorization=dict(decision='automatic', policy=admission.reason, issuer=attempt.authorizer,
                           performer=attempt.performer, request_id=attempt.request_id,
                           expires_unix_ms=int(attempt.deadline * 1000)),
        progress=dict(state=state, supervision=latest.supervision, revision=latest.revision,
                      prepared_revision=prepared_revision, dispatched_revision=dispatched_revision),
        effect=dict(state=effect, operation_id=attempt.operation_id,
                    observed_revision=observed_revision, confirmed_revision=confirmed_revision),
        outcome=outcome,
    )
