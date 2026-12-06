"""The database roles of the service, and what a role must not be (specs/009-platform PLT-D16, PLT-D17; PLT-P2 S2, A3).

Roles belong to the cluster, not to a context's schema, so a context's migration neither creates nor changes one: the platform's
**bootstrap** creates the roles listed here, once, idempotently, at the start of every migrator run, and a context's migration only
grants on its own tables to roles that exist (`domain.migrations.role_statements` refuses a migration that does more). A new role is a
reviewed addition to `ROLES`, in the same change as the code that needs it.

Every role is created `NOLOGIN` and without `SUPERUSER`, `CREATEDB`, `CREATEROLE`, `REPLICATION` and `BYPASSRLS`: a login account of the
deployment (`PLT-Q1`, T040) is made a member of the role it needs, outside any migration. Row-level security does not bind a superuser or
a role with `BYPASSRLS`, whatever the tables say, so a role that has either, or that can create roles that do, defeats isolation:
`role_problems` names it and the bootstrap refuses to go on.

The *cross-learner* roles are the few that read or delete rows of every learner because their job is to (the purge of a deleted learner's
data, the notifier of guardians, the reviewer of safety incidents): the lint lets only them have a policy that is not tied to a learner
(`domain.rls`), and only to read or delete.

Pure: the standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

__all__ = ["CROSS_LEARNER", "ROLES", "RoleFacts", "RoleSpec", "create_role_sql", "role_problems"]

_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")


@dataclass(frozen=True)
class RoleSpec:
    name: str
    purpose: str
    cross_learner: bool = False  # may have a policy that is not tied to one learner, for reading or deleting

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise ValueError("a role is a lower-case word")


ROLES: Mapping[str, RoleSpec] = MappingProxyType({
    spec.name: spec
    for spec in (
        RoleSpec("socratic_ai_tutor_app", "the application: every statement of a request runs under one learner's or one guardian's scope"),
        RoleSpec("socratic_ai_tutor_purge", "deletes a deleted learner's rows from every schema (004 FAM-D10)", cross_learner=True),
        RoleSpec(
            "socratic_ai_tutor_notifier", "sends the guardians' safety notices, reading all incidents (005 SAF-P1)", cross_learner=True
        ),
        RoleSpec("socratic_ai_tutor_reviewer", "the person who reviews safety incidents (005 SAF-I3)", cross_learner=True),
    )
})

CROSS_LEARNER: frozenset[str] = frozenset(name for name, spec in ROLES.items() if spec.cross_learner)


@dataclass(frozen=True)
class RoleFacts:
    """What the catalog says about a role (`pg_roles`)."""

    name: str
    superuser: bool = False
    bypass_rls: bool = False
    create_role: bool = False
    create_db: bool = False
    replication: bool = False


def create_role_sql(name: str) -> str:
    """The statement that creates one of the platform's roles. Only a role of the registry can be created: the name is put into SQL."""
    if name not in ROLES:
        raise ValueError("only a role of the registry is created")
    return f"CREATE ROLE {name} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"


def role_problems(facts: Iterable[RoleFacts], required: Mapping[str, RoleSpec] = ROLES) -> tuple[str, ...]:
    """What is wrong with the roles that exist, as sorted codes: a required role that is missing, or one that can bypass row-level
    security, create roles or databases, or replicate."""
    present = {fact.name: fact for fact in facts}
    problems: list[str] = []
    for name in required:
        fact = present.get(name)
        if fact is None:
            problems.append(f"missing:{name}")
            continue
        for attribute, on in (("superuser", fact.superuser), ("bypassrls", fact.bypass_rls), ("createrole", fact.create_role),
                              ("createdb", fact.create_db), ("replication", fact.replication)):
            if on:
                problems.append(f"{attribute}:{name}")
    return tuple(sorted(problems))
