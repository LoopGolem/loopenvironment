# SPDX-License-Identifier: Apache-2.0
"""Versioned execution records shared by effect profiles and operator clients."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import re

VERSION = 'task-contract/1'
REPORT_OUTCOMES = ('completed', 'clarification_required', 'failed', 'uncertain', 'cancelled',
                   'limit_reached')


def valid_digest(value):
    return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


@dataclass(frozen=True)
class Binding:
    objective_id: str
    accepted_revision: int
    environment_id: str
    executor_id: str
    executor_principal: str


@dataclass(frozen=True)
class OperatorReport:
    outcome: str
    reason: str = ''
    proposed_digest: str | None = None

    @classmethod
    def parse(cls, value):
        if type(value) is not dict or not {'outcome'} <= value.keys() <= {
                'outcome', 'reason', 'proposed_digest'}:
            raise ValueError('invalid_assessment')
        report = cls(**value)
        if (report.outcome not in REPORT_OUTCOMES
                or type(report.reason) is not str or len(report.reason) > 160
                or (report.reason and not report.reason.isprintable())
                or ('proposed_digest' in value and not valid_digest(report.proposed_digest))):
            raise ValueError('invalid_assessment')
        return report


def digest_criterion(subject, expected, *, origin, principal, evidence):
    """Evaluate only evidence supplied by a trusted profile for this binding."""
    matched = evidence is not None and evidence['subject'] == subject
    return dict(kind='artifact_sha256', subject=subject, expected_sha256=expected,
                origin=origin, principal=principal,
                status=('satisfied' if evidence['sha256'] == expected else 'not_satisfied')
                if matched else 'unverified',
                verification=evidence if matched else None)


def record(binding, *, delegation, execution, effects=(), criteria=(), report=None, evidence=()):
    return dict(version=VERSION, binding=asdict(binding), delegation=delegation, execution=execution,
                independently_verified_effects=list(effects), criteria=list(criteria),
                objective_assessment=None if report is None else dict(
                    outcome=report.outcome, reason=report.reason, kind='operator_reported',
                    principal=binding.executor_principal),
                evidence=list(evidence))


def artifact_line_criterion(subject, expected, *, principal, evidence, text):
    """Check one literal line from an independently read enrolled artifact."""
    matched = (evidence is not None and evidence['subject'] == subject and text is not None
               and sha256(text.encode()).hexdigest() == evidence['sha256'])
    return dict(kind='artifact_text_line', subject=subject, expected_line=expected, origin='owner',
                principal=principal,
                status=('satisfied' if expected in text.splitlines() else 'not_satisfied')
                if matched else 'unverified', verification=evidence if matched else None)
