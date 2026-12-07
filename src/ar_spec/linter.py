"""ARc PMC static/semantic linter and cross-chunk variable unifier."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ar_spec.schema import (
    AxiomDef,
    CompletenessScope,
    DatatypeDef,
    RuleDef,
    SpecModel,
    VALID_AXIOM_KINDS,
    VALID_BUILTIN_TYPES,
    VALID_EARS_PATTERNS,
    VALID_ROLES,
    VariableDef,
)
from ar_spec.sexpr import (
    SExprError,
    check_qf_nira_fragment,
    extract_free_symbols,
    normalize_sexpr,
    rename_symbols,
)
from ar_spec.smt_compiler import ModelCompilationException, compile_model


@dataclass(frozen=True)
class LintIssue:
    severity: str  # "error" | "warning" | "info"
    code: str
    item_id: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "severity": self.severity,
            "code": self.code,
            "item_id": self.item_id,
            "message": self.message,
        }


@dataclass
class LintReport:
    feature_name: str
    issues: list[LintIssue] = field(default_factory=list)
    rule_components: list[list[str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_name": self.feature_name,
            "ok": self.ok,
            "error_count": sum(1 for i in self.issues if i.severity == "error"),
            "warning_count": sum(1 for i in self.issues if i.severity == "warning"),
            "issues": [i.to_dict() for i in self.issues],
            "rule_components": self.rule_components,
        }


def lint_spec_model(model: SpecModel, *, check_z3_compile: bool = True) -> LintReport:
    """Run ARc PMC §3.1 structural, fragment, symbol, and Z3 syntax checks."""
    report = LintReport(feature_name=model.feature_name)
    issues = report.issues

    # 1. Datatype checks
    dt_names: set[str] = set()
    enum_owner: dict[str, str] = {}
    for dt in model.datatypes:
        if dt.name in dt_names or dt.name in VALID_BUILTIN_TYPES:
            issues.append(
                LintIssue("error", "duplicate-datatype", dt.name, f"Duplicate or reserved datatype '{dt.name}'")
            )
        dt_names.add(dt.name)
        if not dt.values:
            issues.append(
                LintIssue("error", "empty-datatype", dt.name, f"Datatype '{dt.name}' must define at least one value")
            )
        for val in dt.values:
            if val in enum_owner:
                issues.append(
                    LintIssue(
                        "error",
                        "duplicate-enum-value",
                        dt.name,
                        f"Enum value '{val}' is declared in both '{enum_owner[val]}' and '{dt.name}'",
                    )
                )
            enum_owner[val] = dt.name

    # 2. Variable checks
    var_names: set[str] = set()
    used_datatypes: set[str] = set()
    for var in model.variables:
        if var.name in var_names:
            issues.append(
                LintIssue("error", "duplicate-variable", var.name, f"Duplicate variable '{var.name}'")
            )
        if var.name in enum_owner:
            issues.append(
                LintIssue(
                    "error",
                    "name-collision",
                    var.name,
                    f"Variable '{var.name}' collides with enum value of '{enum_owner[var.name]}'",
                )
            )
        var_names.add(var.name)
        if var.type not in VALID_BUILTIN_TYPES and var.type not in dt_names:
            issues.append(
                LintIssue("error", "unknown-type", var.name, f"Variable '{var.name}' uses undeclared type '{var.type}'")
            )
        elif var.type in dt_names:
            used_datatypes.add(var.type)
        if var.role not in VALID_ROLES:
            issues.append(
                LintIssue(
                    "error",
                    "invalid-role",
                    var.name,
                    f"Variable '{var.name}' has invalid role '{var.role}' (allowed: {sorted(VALID_ROLES)})",
                )
            )
        if not var.description.strip():
            issues.append(
                LintIssue(
                    "warning",
                    "missing-var-description",
                    var.name,
                    f"Variable '{var.name}' lacks an NL description (needed for ARc AV translation and human vetting)",
                )
            )

    for dt in model.datatypes:
        if dt.name not in used_datatypes:
            issues.append(
                LintIssue("warning", "unused-datatype", dt.name, f"Datatype '{dt.name}' is never used by any variable")
            )

    known_symbols = var_names | set(enum_owner.keys())
    referenced_vars: set[str] = set()

    # 3. Axiom checks
    ax_ids: set[str] = set()
    for ax in model.background_axioms:
        if ax.id in ax_ids:
            issues.append(LintIssue("error", "duplicate-axiom-id", ax.id, f"Duplicate axiom ID '{ax.id}'"))
        ax_ids.add(ax.id)
        if ax.kind not in VALID_AXIOM_KINDS:
            issues.append(
                LintIssue("warning", "unknown-axiom-kind", ax.id, f"Axiom '{ax.id}' has non-standard kind '{ax.kind}'")
            )
        for vmsg in check_qf_nira_fragment(ax.expr):
            issues.append(LintIssue("error", "qf-nira-violation", ax.id, vmsg))
        try:
            syms = extract_free_symbols(ax.expr)
            for sym in sorted(syms - known_symbols):
                issues.append(
                    LintIssue("error", "undeclared-symbol", ax.id, f"Undeclared symbol '{sym}' in axiom '{ax.id}'")
                )
            referenced_vars.update(syms & var_names)
        except SExprError:
            pass

    # 4. Rule checks + bipartite graph for disjoint rule-set detection
    rule_ids: set[str] = set()
    seen_normalized: dict[str, str] = {}
    rule_vars: dict[str, set[str]] = {}

    for rule in model.rules:
        if rule.id in rule_ids or rule.id in ax_ids:
            issues.append(LintIssue("error", "duplicate-rule-id", rule.id, f"Duplicate assertion ID '{rule.id}'"))
        rule_ids.add(rule.id)
        if rule.ears_pattern not in VALID_EARS_PATTERNS:
            issues.append(
                LintIssue(
                    "warning",
                    "unknown-ears-pattern",
                    rule.id,
                    f"Rule '{rule.id}' has non-standard ears_pattern '{rule.ears_pattern}'",
                )
            )
        for field_name, expr in (("guard", rule.guard), ("postcondition", rule.postcondition)):
            for vmsg in check_qf_nira_fragment(expr):
                issues.append(LintIssue("error", "qf-nira-violation", rule.id, f"{field_name}: {vmsg}"))
        rvars: set[str] = set()
        try:
            for field_name, expr in (("guard", rule.guard), ("postcondition", rule.postcondition)):
                syms = extract_free_symbols(expr)
                for sym in sorted(syms - known_symbols):
                    issues.append(
                        LintIssue(
                            "error",
                            "undeclared-symbol",
                            rule.id,
                            f"Undeclared symbol '{sym}' in rule '{rule.id}' {field_name}",
                        )
                    )
                rvars.update(syms & var_names)
            referenced_vars.update(rvars)
            norm = normalize_sexpr(rule.implication_expr())
            if norm in seen_normalized:
                issues.append(
                    LintIssue(
                        "warning",
                        "duplicate-rule",
                        rule.id,
                        f"Rule '{rule.id}' is syntactically identical to '{seen_normalized[norm]}'",
                    )
                )
            else:
                seen_normalized[norm] = rule.id
        except SExprError:
            pass
        rule_vars[rule.id] = rvars

    # 5. Completeness scope checks
    scope_ids: set[str] = set()
    for cs in model.completeness_scopes:
        if cs.id in scope_ids:
            issues.append(LintIssue("error", "duplicate-scope-id", cs.id, f"Duplicate scope ID '{cs.id}'"))
        scope_ids.add(cs.id)
        for vmsg in check_qf_nira_fragment(cs.precondition):
            issues.append(LintIssue("error", "qf-nira-violation", cs.id, f"precondition: {vmsg}"))
        try:
            syms = extract_free_symbols(cs.precondition)
            for sym in sorted(syms - known_symbols):
                issues.append(
                    LintIssue(
                        "error",
                        "undeclared-symbol",
                        cs.id,
                        f"Undeclared symbol '{sym}' in scope '{cs.id}' precondition",
                    )
                )
            referenced_vars.update(syms & var_names)
        except SExprError:
            pass
        if not cs.rule_ids:
            issues.append(
                LintIssue("warning", "empty-completeness-scope", cs.id, f"Completeness scope '{cs.id}' has no rule_ids")
            )
        for rid in cs.rule_ids:
            if rid not in rule_ids:
                issues.append(
                    LintIssue(
                        "error",
                        "unknown-scope-rule",
                        cs.id,
                        f"Completeness scope '{cs.id}' references unknown rule '{rid}'",
                    )
                )

    # 6. Unused variables (ARc §3.1)
    for var in model.variables:
        if var.name not in referenced_vars:
            issues.append(
                LintIssue("warning", "unused-variable", var.name, f"Variable '{var.name}' is never referenced in any axiom or rule")
            )

    # 7. Disjoint rule sets (connected components over shared variables, ARc §3.1)
    components = _find_rule_components(rule_vars, model.background_axioms, var_names)
    report.rule_components = components
    if len(components) > 1:
        summary = ", ".join(f"[{', '.join(c)}]" for c in components)
        issues.append(
            LintIssue(
                "warning",
                "disjoint-rule-sets",
                model.feature_name,
                f"Found {len(components)} disjoint rule clusters sharing no variables ({summary}). Check for un-unified synonym variables across chunks.",
            )
        )

    # 8. Z3 compilation / type check
    if check_z3_compile and report.ok:
        try:
            compile_model(model)
        except ModelCompilationException as exc:
            for err in exc.errors:
                issues.append(
                    LintIssue(
                        "error",
                        "z3-compile-error",
                        err.item_id,
                        f"{err.location}.{err.field}: {err.message}",
                    )
                )

    return report


def _find_rule_components(
    rule_vars: dict[str, set[str]],
    axioms: list[AxiomDef],
    var_names: set[str],
) -> list[list[str]]:
    if not rule_vars:
        return []
    var_to_nodes: dict[str, list[str]] = defaultdict(list)
    adj: dict[str, set[str]] = {rid: set() for rid in rule_vars}

    for rid, rvars in rule_vars.items():
        for v in rvars:
            var_to_nodes[v].append(rid)

    # Axioms can bridge variables belonging to the same domain concept.
    ax_links: list[set[str]] = []
    for ax in axioms:
        try:
            syms = extract_free_symbols(ax.expr) & var_names
            if len(syms) > 1:
                ax_links.append(syms)
        except SExprError:
            pass

    for nodes in var_to_nodes.values():
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                adj[nodes[i]].add(nodes[j])
                adj[nodes[j]].add(nodes[i])

    for syms in ax_links:
        connected_rules: set[str] = set()
        for v in syms:
            connected_rules.update(var_to_nodes.get(v, []))
        cr_list = list(connected_rules)
        for i in range(len(cr_list)):
            for j in range(i + 1, len(cr_list)):
                adj[cr_list[i]].add(cr_list[j])
                adj[cr_list[j]].add(cr_list[i])

    visited: set[str] = set()
    components: list[list[str]] = []
    for rid in rule_vars:
        if rid in visited:
            continue
        comp: list[str] = []
        stack = [rid]
        visited.add(rid)
        while stack:
            curr = stack.pop()
            comp.append(curr)
            for nxt in adj[curr]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        components.append(sorted(comp))
    return components


def _tokenize_identifier(text: str) -> set[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    tokens = re.findall(r"[a-zA-Z0-9]+", spaced.lower())
    stop = {"the", "a", "an", "of", "in", "for", "is", "to", "whether", "if", "on", "or", "and"}
    return {t for t in tokens if len(t) > 1 and t not in stop}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def unify_chunks(
    chunks: list[SpecModel],
    *,
    feature_name: str | None = None,
    explicit_aliases: dict[str, str] | None = None,
    synonym_threshold: float = 0.55,
) -> tuple[SpecModel, dict[str, Any]]:
    """Compose chunk policy units into one SpecModel (ARc PMC §3.1 composition).

    - Applies explicit alias renames (`old_var -> canonical_var`).
    - Resolves same-name/different-type variable collisions by deterministic renaming.
    - Deduplicates identical datatypes, variables, axioms, and syntactic-duplicate rules.
    - Flags candidate synonym variable pairs above `synonym_threshold` for human/LLM review.
    """
    if not chunks:
        raise ValueError("unify_chunks requires at least one SpecModel chunk")

    aliases = dict(explicit_aliases or {})
    merged_dts: dict[str, DatatypeDef] = {}
    merged_vars: dict[str, VariableDef] = {}
    merged_axioms: list[AxiomDef] = []
    merged_rules: list[RuleDef] = []
    merged_scopes: list[CompletenessScope] = []

    seen_axiom_exprs: set[str] = set()
    seen_rule_exprs: set[str] = set()
    seen_axiom_ids: set[str] = set()
    seen_rule_ids: set[str] = set()

    renames_applied: list[dict[str, str]] = []
    dropped_duplicates: list[str] = []

    for chunk_idx, chunk in enumerate(chunks):
        local_map: dict[str, str] = {}

        # Merge datatypes
        for dt in chunk.datatypes:
            if dt.name not in merged_dts:
                merged_dts[dt.name] = dt
            else:
                existing = merged_dts[dt.name]
                combined_vals = list(dict.fromkeys(existing.values + dt.values))
                merged_dts[dt.name] = DatatypeDef(
                    name=existing.name,
                    values=combined_vals,
                    description=existing.description or dt.description,
                )

        # Merge variables with collision resolution
        for var in chunk.variables:
            target_name = aliases.get(var.name, var.name)
            if target_name != var.name:
                local_map[var.name] = target_name
                renames_applied.append(
                    {"chunk": str(chunk_idx), "from": var.name, "to": target_name, "reason": "explicit-alias"}
                )

            if target_name in merged_vars:
                existing = merged_vars[target_name]
                if existing.type != var.type:
                    disambig = f"{target_name}_c{chunk_idx}"
                    local_map[var.name] = disambig
                    renames_applied.append(
                        {
                            "chunk": str(chunk_idx),
                            "from": var.name,
                            "to": disambig,
                            "reason": f"type-collision ({existing.type} vs {var.type})",
                        }
                    )
                    merged_vars[disambig] = VariableDef(
                        name=disambig,
                        type=var.type,
                        role=var.role,
                        description=var.description,
                    )
                else:
                    if not existing.description and var.description:
                        merged_vars[target_name] = VariableDef(
                            name=existing.name,
                            type=existing.type,
                            role=existing.role,
                            description=var.description,
                        )
            else:
                merged_vars[target_name] = VariableDef(
                    name=target_name,
                    type=var.type,
                    role=var.role,
                    description=var.description,
                )

        # Merge axioms
        for ax in chunk.background_axioms:
            expr = rename_symbols(ax.expr, local_map) if local_map else ax.expr
            norm = normalize_sexpr(expr)
            if norm in seen_axiom_exprs:
                dropped_duplicates.append(f"axiom:{ax.id}")
                continue
            seen_axiom_exprs.add(norm)
            ax_id = ax.id
            if ax_id in seen_axiom_ids:
                ax_id = f"{ax.id}_c{chunk_idx}"
            seen_axiom_ids.add(ax_id)
            merged_axioms.append(
                AxiomDef(id=ax_id, kind=ax.kind, description=ax.description, expr=expr)
            )

        # Merge rules
        chunk_rule_id_map: dict[str, str] = {}
        for rule in chunk.rules:
            guard = rename_symbols(rule.guard, local_map) if local_map else rule.guard
            post = rename_symbols(rule.postcondition, local_map) if local_map else rule.postcondition
            candidate = RuleDef(
                id=rule.id,
                requirement_ref=rule.requirement_ref,
                ears_pattern=rule.ears_pattern,
                description=rule.description,
                guard=guard,
                postcondition=post,
                scope_group=rule.scope_group,
            )
            norm = normalize_sexpr(candidate.implication_expr())
            if norm in seen_rule_exprs:
                dropped_duplicates.append(f"rule:{rule.id}")
                continue
            seen_rule_exprs.add(norm)
            rid = rule.id
            if rid in seen_rule_ids:
                rid = f"{rule.id}_c{chunk_idx}"
            seen_rule_ids.add(rid)
            chunk_rule_id_map[rule.id] = rid
            merged_rules.append(
                RuleDef(
                    id=rid,
                    requirement_ref=candidate.requirement_ref,
                    ears_pattern=candidate.ears_pattern,
                    description=candidate.description,
                    guard=guard,
                    postcondition=post,
                    scope_group=candidate.scope_group,
                )
            )

        # Merge completeness scopes
        for cs in chunk.completeness_scopes:
            pre = rename_symbols(cs.precondition, local_map) if local_map else cs.precondition
            mapped_ids = [chunk_rule_id_map.get(r, r) for r in cs.rule_ids if chunk_rule_id_map.get(r, r) in seen_rule_ids]
            merged_scopes.append(
                CompletenessScope(
                    id=f"{cs.id}_c{chunk_idx}" if any(s.id == cs.id for s in merged_scopes) else cs.id,
                    description=cs.description,
                    precondition=pre,
                    rule_ids=mapped_ids,
                )
            )

    # Detect candidate synonym pairs among distinct variables of the same type
    var_list = list(merged_vars.values())
    synonym_candidates: list[dict[str, Any]] = []
    for i in range(len(var_list)):
        for j in range(i + 1, len(var_list)):
            va, vb = var_list[i], var_list[j]
            if va.type != vb.type:
                continue
            toks_a = _tokenize_identifier(f"{va.name} {va.description}")
            toks_b = _tokenize_identifier(f"{vb.name} {vb.description}")
            sim = _jaccard(toks_a, toks_b)
            if sim >= synonym_threshold:
                synonym_candidates.append(
                    {
                        "var_a": va.name,
                        "var_b": vb.name,
                        "type": va.type,
                        "similarity": round(sim, 3),
                        "desc_a": va.description,
                        "desc_b": vb.description,
                    }
                )

    composed = SpecModel(
        feature_name=feature_name or chunks[0].feature_name,
        source_spec=chunks[0].source_spec,
        datatypes=list(merged_dts.values()),
        variables=var_list,
        background_axioms=merged_axioms,
        rules=merged_rules,
        completeness_scopes=merged_scopes,
    )
    meta = {
        "chunks_merged": len(chunks),
        "renames_applied": renames_applied,
        "dropped_duplicates": dropped_duplicates,
        "synonym_candidates": synonym_candidates,
    }
    return composed, meta
