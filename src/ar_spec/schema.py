"""Typed schema and JSON serialization for spec_model.json (QF_NIRA IR)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_BUILTIN_TYPES = frozenset({"Int", "Real", "Bool"})
VALID_ROLES = frozenset({"input", "event", "pre_state", "derived", "output"})
INPUT_ROLES = frozenset({"input", "event", "pre_state"})
OUTPUT_ROLES = frozenset({"derived", "output"})
VALID_AXIOM_KINDS = frozenset({"mutual_exclusion", "domain", "structural"})
VALID_EARS_PATTERNS = frozenset(
    {
        "ubiquitous",
        "event-driven",
        "state-driven",
        "unwanted-event",
        "optional-feature",
        "complex",
        "policy",
    }
)


@dataclass(frozen=True)
class DatatypeDef:
    name: str
    values: list[str]
    description: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DatatypeDef:
        return cls(
            name=str(data["name"]),
            values=[str(v) for v in data["values"]],
            description=str(data.get("description", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "values": list(self.values),
            "description": self.description,
        }


@dataclass(frozen=True)
class VariableDef:
    name: str
    type: str
    role: str = "input"
    description: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VariableDef:
        return cls(
            name=str(data["name"]),
            type=str(data["type"]),
            role=str(data.get("role", "input")),
            description=str(data.get("description", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "role": self.role,
            "description": self.description,
        }


@dataclass(frozen=True)
class AxiomDef:
    id: str
    expr: str
    kind: str = "domain"
    description: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AxiomDef:
        return cls(
            id=str(data["id"]),
            expr=str(data["expr"]),
            kind=str(data.get("kind", "domain")),
            description=str(data.get("description", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "description": self.description,
            "expr": self.expr,
        }


@dataclass(frozen=True)
class RuleDef:
    id: str
    guard: str
    postcondition: str
    requirement_ref: str = ""
    ears_pattern: str = "policy"
    description: str = ""
    scope_group: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RuleDef:
        return cls(
            id=str(data["id"]),
            requirement_ref=str(data.get("requirement_ref", "")),
            ears_pattern=str(data.get("ears_pattern", "policy")),
            description=str(data.get("description", "")),
            guard=str(data.get("guard", "true")),
            postcondition=str(data["postcondition"]),
            scope_group=str(data.get("scope_group", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "requirement_ref": self.requirement_ref,
            "ears_pattern": self.ears_pattern,
            "description": self.description,
            "guard": self.guard,
            "postcondition": self.postcondition,
        }
        if self.scope_group:
            out["scope_group"] = self.scope_group
        return out

    @property
    def is_ubiquitous(self) -> bool:
        return self.guard.strip().lower() == "true"

    def implication_expr(self) -> str:
        if self.is_ubiquitous:
            return self.postcondition
        return f"(=> {self.guard} {self.postcondition})"


@dataclass(frozen=True)
class CompletenessScope:
    id: str
    description: str
    rule_ids: list[str]
    precondition: str = "true"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CompletenessScope:
        return cls(
            id=str(data["id"]),
            description=str(data.get("description", "")),
            precondition=str(data.get("precondition", "true")),
            rule_ids=[str(r) for r in data.get("rule_ids", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "description": self.description,
            "precondition": self.precondition,
            "rule_ids": list(self.rule_ids),
        }


@dataclass
class SpecModel:
    feature_name: str
    datatypes: list[DatatypeDef] = field(default_factory=list)
    variables: list[VariableDef] = field(default_factory=list)
    background_axioms: list[AxiomDef] = field(default_factory=list)
    rules: list[RuleDef] = field(default_factory=list)
    completeness_scopes: list[CompletenessScope] = field(default_factory=list)
    schema_version: str = "1.0"
    source_spec: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SpecModel:
        return cls(
            schema_version=str(data.get("schema_version", "1.0")),
            feature_name=str(data.get("feature_name", "unnamed-spec")),
            source_spec=str(data.get("source_spec", "")),
            datatypes=[DatatypeDef.from_dict(d) for d in data.get("datatypes", [])],
            variables=[VariableDef.from_dict(v) for v in data.get("variables", [])],
            background_axioms=[
                AxiomDef.from_dict(a) for a in data.get("background_axioms", [])
            ],
            rules=[RuleDef.from_dict(r) for r in data.get("rules", [])],
            completeness_scopes=[
                CompletenessScope.from_dict(cs)
                for cs in data.get("completeness_scopes", [])
            ],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "feature_name": self.feature_name,
            "source_spec": self.source_spec,
            "datatypes": [d.to_dict() for d in self.datatypes],
            "variables": [v.to_dict() for v in self.variables],
            "background_axioms": [a.to_dict() for a in self.background_axioms],
            "rules": [r.to_dict() for r in self.rules],
            "completeness_scopes": [cs.to_dict() for cs in self.completeness_scopes],
        }

    def datatype_map(self) -> dict[str, DatatypeDef]:
        return {d.name: d for d in self.datatypes}

    def variable_map(self) -> dict[str, VariableDef]:
        return {v.name: v for v in self.variables}

    def rule_map(self) -> dict[str, RuleDef]:
        return {r.id: r for r in self.rules}

    def enum_values(self) -> set[str]:
        vals: set[str] = set()
        for dt in self.datatypes:
            vals.update(dt.values)
        return vals

    def input_variable_names(self) -> list[str]:
        return [v.name for v in self.variables if v.role in INPUT_ROLES]

    def output_variable_names(self) -> list[str]:
        return [v.name for v in self.variables if v.role == "output"]

    def derived_and_output_names(self) -> list[str]:
        return [v.name for v in self.variables if v.role in OUTPUT_ROLES]


def load_spec_model(path: str | Path) -> SpecModel:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return SpecModel.from_dict(data)


def save_spec_model(model: SpecModel, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(model.to_dict(), indent=2) + "\n", encoding="utf-8")
