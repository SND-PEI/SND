"""Initial API/Worker status contract, pending review against deploy().

These enums define allowed values only, not transitions or execution logic.
The deployment implementation is not yet available in the published branches.
"""
from enum import Enum


class JobStatus(str, Enum):
    """Lifecycle of an asynchronous operation, independently of its result type."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobStepStatus(str, Enum):
    """Lifecycle of one execution step; kept separate for Worker evolution."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DeploymentPhase(str, Enum):
    """Phases of one deploy, in order, as the worker reports them: on_step(phase, step status).
    "resources" is for the resource manager (the worker never sends it); the frontend picks the text."""

    VALIDATE = "validate"
    RESOURCES = "resources"
    VMS = "vms"
    CORE = "core"
    GNB = "gnb"
    UES = "ues"
    CHECKS = "checks"


class DeploymentStatus(str, Enum):
    """Lifecycle of the deployed network, including VM cleanup on stop."""

    PENDING = "pending"
    DEPLOYING = "deploying"
    RUNNING = "running"
    FAILED = "failed"
    STOPPING = "stopping"
    STOPPED = "stopped"


class FixProposalStatus(str, Enum):
    """User decision on a correction;
    Approval does not mean the correction has been applied successfully.
    """

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
