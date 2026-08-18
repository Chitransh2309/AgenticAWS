"""The credential-agnostic seam (plan §11.2). Tool functions never see a
boto3.Session or raw credentials — only this factory. Each app (web/CLI)
builds a ToolContext from whatever credential source it owns (Redis-cached
AssumeRole creds for web, local AWS profile for CLI) and hands it in opaquely.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from botocore.client import BaseClient
from pydantic import BaseModel


@dataclass
class ToolContext:
    client: Callable[[str], BaseClient]
    account_id: str | None
    region: str
    # Backs fs_tools.py (plan §11.4) -- a ProjectFileSource, or None if no
    # project is attached to this session. Deliberately typed loosely (not
    # imported from tools.project_source) so AWS-only tool modules never
    # need to know that abstraction exists.
    project_source: Any = None


@dataclass
class ToolResult:
    success: bool
    output: dict[str, Any] | None = None
    error: str | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[["ToolContext", BaseModel], ToolResult]
    requires_approval: bool
    # False = hardened-destructive tier (plan §15): never session-allowlisted,
    # always re-prompts regardless of "always allow" state. Most tools are a
    # plain bool, but the generalized public-exposure rule (plan §11.4.2,
    # §15) -- "any tool call that exposes a resource to the public internet
    # is hardened tier" -- depends on the actual call's arguments (e.g.
    # ec2_authorize_security_group_ingress is only hardened when
    # cidr=="0.0.0.0/0"), so a callable evaluated against the parsed
    # input_model is also accepted; agent/loop.py resolves it per proposal.
    always_approvable: bool | Callable[[BaseModel], bool] = field(default=True)
