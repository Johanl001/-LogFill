"""Libcst-based patcher for inserting log statements into Python source.

Inserts statements only — never deletes or modifies existing statements.
Formatting and comments are preserved via libcst's concrete syntax tree.

Public entry point is :func:`validate_and_apply`, which runs every
deterministic validator before writing. Raw patching
(:func:`_apply_suggestion`) is private and must not be called directly by
CLI or library consumers.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass

import libcst as cst
from libcst import metadata
from libcst.helpers import get_full_name_for_node, get_node_fields

from logfix.analysis.conventions import RepoConventions
from logfix.analysis.index import parse_module
from logfix.patching.models import PatchRecord
from logfix.validation.models import (
    Suggestion,
    ValidationContext,
    ValidationResult,
)
from logfix.validation.pipeline import validate_suggestion

_CONTAINER_FIELDS = ('body', 'orelse', 'finalbody')

_UNWRAPPABLE_STMT_MSG = 'Cannot wrap statement as a simple statement'

_DIFF_HUNK_RE = re.compile(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@')


def _get_line_indent(source_lines: list[str], line: int) -> str:
    """Return the indentation whitespace for the given 1-based line number."""
    if not (1 <= line <= len(source_lines)):
        return ''
    line_text = source_lines[line - 1]
    stripped = line_text.lstrip(' \t')
    return line_text[: len(line_text) - len(stripped)]


_Link = tuple[cst.CSTNode, str, int]  # (parent_node, field_name, child_index)


@dataclass(frozen=True)
class _StatementLocation:
    """Result of locating the statement at a target line.

    `chain` describes how to reach `container` from `root`: following the
    (node, field_name, child_index) links from the root arrives at container.
    """

    root: cst.Module
    chain: tuple[_Link, ...]
    container: cst.CSTNode
    field: str
    index: int
    stmt: cst.CSTNode | None


def _find_statement_container(module: cst.Module, target_line: int) -> _StatementLocation:
    """Find the innermost statement containing target_line.

    Uses libcst metadata (PositionProvider) for accurate line ranges. All
    returned nodes belong to the metadata wrapper's copy of the tree.
    """
    # MetadataWrapper deep-copies the tree, so metadata keys belong to the
    # wrapper's copy; traverse that copy so position lookups succeed.
    wrapper = metadata.MetadataWrapper(module)
    positions = wrapper.resolve(metadata.PositionProvider)
    root = wrapper.module
    if not isinstance(root, cst.Module):
        return _StatementLocation(module, (), module, 'body', len(module.body), None)

    best: tuple[int, tuple[_Link, ...], cst.CSTNode, str, int, cst.CSTNode] | None = None

    def consider(
        node: cst.CSTNode,
        container: cst.CSTNode,
        field: str,
        index: int,
        chain: tuple[_Link, ...],
    ) -> None:
        nonlocal best
        rng = positions.get(node)
        if rng is None:
            return
        if not isinstance(node, (cst.SimpleStatementLine, cst.BaseCompoundStatement)):
            return
        start = rng.start.line
        end = rng.end.line
        if not (start <= target_line <= end):
            return
        span = end - start
        if best is None or span < best[0]:
            best = (span, chain, container, field, index, node)

    def walk(node: cst.CSTNode, chain: tuple[_Link, ...]) -> None:
        for field in get_node_fields(node):
            value = getattr(node, field.name)
            if isinstance(value, (list, tuple)):
                for idx, child in enumerate(value):
                    if isinstance(child, cst.CSTNode):
                        consider(child, node, field.name, idx, chain)
                        walk(child, chain + ((node, field.name, idx),))
            elif isinstance(value, cst.CSTNode):
                walk(value, chain + ((node, field.name, -1),))

    consider(root, root, 'body', 0, ())
    walk(root, ())

    if best is None:
        return _StatementLocation(root, (), root, 'body', len(root.body), None)
    return _StatementLocation(root, best[1], best[2], best[3], best[4], best[5])


def _has_logger(
    module: cst.Module, logger_name: str = 'logger', library: str = 'logging'
) -> bool:
    """Return True if the module defines a logger variable at module scope.

    Only top-level assignments count: a logger assigned inside a function body
    is not a module-level logger and must not suppress boilerplate insertion.
    The assigned value is checked against the configured logger library so a
    coincidentally-named local variable does not masquerade as a logger.
    """

    class _LoggerFinder(cst.CSTVisitor):
        def __init__(self) -> None:
            self.found = False

        def visit_FunctionDef(self, node: cst.FunctionDef) -> bool | None:  # noqa: PLR6301, ARG002
            # libcst visitor override: do not descend into function bodies.
            return False

        def visit_Assign(self, node: cst.Assign) -> bool | None:
            for target in node.targets:
                if (
                    isinstance(target.target, cst.Name)
                    and target.target.value == logger_name
                    and _looks_like_logger_assignment(node.value, library)
                ):
                    self.found = True
            return None

    finder = _LoggerFinder()
    module.visit(finder)
    return finder.found


def _looks_like_logger_assignment(value: cst.CSTNode, library: str) -> bool:
    """Return True if `value` looks like a logger instantiation for `library`."""
    if library == 'loguru':
        # loguru binds `logger` via `from loguru import logger` or `logger = logger`.
        return isinstance(value, (cst.Call, cst.Name))
    if not isinstance(value, cst.Call):
        return False
    func = value.func
    if not isinstance(func, cst.Attribute):
        return False
    attr = func.attr.value if isinstance(func.attr, cst.Name) else str(func.attr)
    if library == 'logging':
        return attr == 'getLogger'
    if library == 'structlog':
        return attr == 'get_logger'
    return False


def _make_log_call(
    level: str, message_template: str, variables: list[str], logger_name: str = 'logger'
) -> cst.Call:
    """Build a libcst Call node for logger.<level>(template, *vars)."""
    func = cst.Attribute(
        value=cst.Name(value=logger_name),
        attr=cst.Name(value=level),
    )
    args: list[cst.Arg] = [cst.Arg(value=cst.parse_expression(f'"{message_template}"'))]
    for var in variables:
        args.append(cst.Arg(value=cst.parse_expression(var)))
    return cst.Call(func=func, args=args)


def _make_log_expr(
    level: str, message_template: str, variables: list[str], logger_name: str = 'logger'
) -> cst.Expr:
    """Build an Expr statement wrapping a logging call."""
    call = _make_log_call(level, message_template, variables, logger_name=logger_name)
    return cst.Expr(value=call)


def _wrap_as_simple_statement(stmt: cst.CSTNode) -> cst.SimpleStatementLine:
    """Wrap a statement into a SimpleStatementLine."""
    if isinstance(stmt, cst.SimpleStatementLine):
        return stmt
    if isinstance(stmt, cst.BaseSmallStatement):
        return cst.SimpleStatementLine(body=[stmt])
    raise ValueError(_UNWRAPPABLE_STMT_MSG)


def _insert_into_statements(
    statements: Sequence[cst.CSTNode],
    index: int,
    new_stmt: cst.CSTNode,
    position: str,
) -> tuple[cst.CSTNode, ...]:
    """Insert new_stmt into a statement tuple at index ('before'|'after')."""
    insert_at = index if position == 'before' else index + 1
    insert_at = max(0, min(insert_at, len(statements)))
    new_statements = list(statements)
    new_statements.insert(insert_at, new_stmt)
    return tuple(new_statements)


def _insert_into_body(
    body: tuple[cst.CSTNode, ...] | cst.IndentedBlock,
    index: int,
    new_stmt: cst.CSTNode,
    position: str,
) -> tuple[cst.CSTNode, ...] | cst.IndentedBlock:
    """Insert new_stmt into a body field, unwrapping IndentedBlock when needed."""
    if isinstance(body, cst.IndentedBlock):
        return body.with_changes(body=_insert_into_statements(body.body, index, new_stmt, position))
    return _insert_into_statements(body, index, new_stmt, position)


def _logger_boilerplate(
    conventions: RepoConventions | None,
) -> list[cst.SimpleStatementLine]:
    """Build import logging + logger = logging.getLogger(__name__) statements."""
    lib = conventions.library if conventions else 'logging'
    logger_var = conventions.logger_variable if conventions else 'logger'

    if lib == 'logging':
        import_stmt = cst.parse_statement('import logging')
        assign_stmt = cst.parse_statement(f'{logger_var} = logging.getLogger(__name__)')
    elif lib == 'structlog':
        import_stmt = cst.parse_statement('import structlog')
        assign_stmt = cst.parse_statement(f'{logger_var} = structlog.get_logger()')
    elif lib == 'loguru':
        # `from loguru import logger` already binds `logger` in the module
        # namespace, so no separate assignment is needed.
        import_stmt = cst.parse_statement('from loguru import logger')
        assign_stmt = None
    else:
        import_stmt = cst.parse_statement('import logging')
        assign_stmt = cst.parse_statement(f'{logger_var} = logging.getLogger(__name__)')

    statements = [_wrap_as_simple_statement(import_stmt)]
    if assign_stmt is not None:
        statements.append(_wrap_as_simple_statement(assign_stmt))
    return statements


def _find_insertion_point_for_boilerplate(module: cst.Module) -> int:
    """Find the index after which to insert logger boilerplate.

    Inserts after the module docstring, any `from __future__` imports,
    and existing imports.
    """
    body = module.body
    insert_at = 0
    for idx, stmt in enumerate(body):
        if isinstance(stmt, cst.ImportFrom):
            name = get_full_name_for_node(stmt.module) if stmt.module is not None else ''
            if name == '__future__':
                insert_at = idx + 1
                continue
        if isinstance(stmt, (cst.Import, cst.ImportFrom)):
            insert_at = idx + 1
            continue
        # Docstring: SimpleStatementLine wrapping Expr(BaseString)
        if (
            isinstance(stmt, cst.SimpleStatementLine)
            and len(stmt.body) == 1
            and isinstance(stmt.body[0], cst.Expr)
            and isinstance(stmt.body[0].value, cst.BaseString)
        ):
            insert_at = idx + 1
            continue
        break
    return insert_at


def _rebuild_with_insertion(
    location: _StatementLocation,
    new_stmt: cst.CSTNode,
    position: str,
    boilerplate: list[cst.SimpleStatementLine],
    bp_index: int,
) -> cst.Module:
    """Rebuild the tree inserting new_stmt into container's field at index.

    Insertions are applied bottom-to-top along `location.chain` so that rebuilt
    child nodes are propagated back up to the root. Logger boilerplate is
    inserted into the module body at bp_index.
    """
    # Rebuild the container's own field with the new statement inserted.
    new_value = _insert_into_body(
        getattr(location.container, location.field), location.index, new_stmt, position
    )
    new_node: cst.CSTNode = location.container.with_changes(**{location.field: new_value})

    if location.container is location.root:
        # Container is the module root: `new_node.body` already holds the
        # statement at the correct before/after position; fold the boilerplate
        # into the same rebuild at its original slot so indices stay valid,
        # and there is no chain link to re-apply. Inserting the boilerplate
        # first means it lands before the statement when both target the same
        # slot.
        assert isinstance(new_node, cst.Module)
        body = list(new_node.body)
        if boilerplate:
            body[bp_index:bp_index] = list(boilerplate)
        return new_node.with_changes(body=tuple(body))

    # Wrap the rebuilt subtree back up to the root, link by link.
    for node, field_name, child_index in reversed(location.chain):
        if child_index < 0:
            # Single-node field (an IndentedBlock such as FunctionDef.body):
            # replace the field wholesale with the rebuilt subtree. Splicing
            # into .body here would nest one IndentedBlock inside another
            # and double the indentation.
            new_node = node.with_changes(**{field_name: new_node})
            continue
        field_value = getattr(node, field_name)
        kids = list(field_value)
        insert_index = child_index
        if node is location.root and boilerplate:
            # Insert boilerplate into the module body before replacing the
            # child link; descending-order application keeps indices valid.
            kids[bp_index:bp_index] = list(boilerplate)
            if bp_index <= child_index:
                insert_index = child_index + len(boilerplate)
        kids[insert_index] = new_node
        new_node = node.with_changes(**{field_name: tuple(kids)})

    assert isinstance(new_node, cst.Module)
    return new_node


@dataclass(frozen=True)
class ApplyResult:
    """Result of ``validate_and_apply``.

    `accepted` is True only when every validator passes. When rejected,
    `rejection_reasons` lists why and no file is written.
    """

    accepted: bool
    patched_source: str | None = None
    record: PatchRecord | None = None
    rejection_reasons: list[str] | None = None
    validation_result: ValidationResult | None = None


def _apply_suggestion(  # noqa: PLR0913
    source: str,
    suggestion: Suggestion,
    anchor_line: int,
    position: str = 'before',
    conventions: RepoConventions | None = None,
) -> tuple[str, PatchRecord]:
    """Apply a single suggestion to source, returning (patched_source, PatchRecord).

    Private implementation detail — use :func:`validate_and_apply` instead,
    which runs every validator before writing.

    Inserts a log statement at anchor_line (before or after the statement
    on that line), adding logger boilerplate if the module has no logger.
    """
    module = cst.parse_module(source)

    record = PatchRecord(
        suggestion_id=suggestion.candidate_id,
        file_path='<patched>',
    )

    # All nodes below belong to the metadata wrapper's copy of the tree.
    location = _find_statement_container(module, anchor_line)

    # Check which logger variable the repo uses so the inserted call matches it.
    logger_name = conventions.logger_variable if conventions else 'logger'
    library = conventions.library.value if conventions else 'logging'

    # Build the log statement
    log_expr = _make_log_expr(
        suggestion.level,
        suggestion.message_template,
        suggestion.variables,
        logger_name=logger_name,
    )

    # Check if logger exists; add boilerplate if not
    boilerplate: list[cst.SimpleStatementLine] = []
    if not _has_logger(module, logger_name, library=library):
        boilerplate = _logger_boilerplate(conventions)

    bp_index = _find_insertion_point_for_boilerplate(location.root) if boilerplate else 0

    if location.stmt is None:
        # Fallback: no statement at anchor_line — append to module body
        insert_ops: list[tuple[int, list[cst.SimpleStatementLine]]] = []
        if boilerplate:
            insert_ops.append((bp_index, list(boilerplate)))
        insert_ops.append((location.index, [_wrap_as_simple_statement(log_expr)]))
        body = list(location.root.body)
        for ins_index, nodes in sorted(insert_ops, key=lambda op: op[0], reverse=True):
            body[ins_index:ins_index] = nodes
        updated = location.root.with_changes(body=body)
    else:
        new_stmt = _wrap_as_simple_statement(log_expr)
        updated = _rebuild_with_insertion(
            location=location,
            new_stmt=new_stmt,
            position=position,
            boilerplate=boilerplate,
            bp_index=bp_index,
        )

    patched_source = updated.code

    # Compute diff
    diff_lines = list(
        difflib.unified_diff(
            source.splitlines(),
            patched_source.splitlines(),
            fromfile='original',
            tofile='patched',
        )
    )
    # difflib may emit copied lines without a terminator; normalize so every
    # line ends with '\n' (keeps the diff parseable line-by-line).
    record.diff = ''.join(line if line.endswith('\n') else line + '\n' for line in diff_lines)
    record.lines_added = _added_line_numbers(record.diff)

    record.applied = True
    return patched_source, record


def _added_line_numbers(diff: str) -> list[int]:
    """Extract patched-file line numbers of lines added in a unified diff."""
    added: list[int] = []
    new_line: int | None = None
    for line in diff.splitlines():
        match = _DIFF_HUNK_RE.match(line)
        if match:
            new_line = int(match.group(1))
            continue
        if new_line is None:
            continue
        if line.startswith('+'):
            added.append(new_line)
            new_line += 1
        elif line.startswith(('-', '\\')):
            continue
        else:
            new_line += 1
    return added


def validate_and_apply(  # noqa: PLR0913
    source: str,
    suggestion: Suggestion,
    anchor_line: int,
    pattern: str,
    *,
    position: str = 'before',
    conventions: RepoConventions | None = None,
    ctx: ValidationContext | None = None,
) -> ApplyResult:
    """Enforced API: patch only when every validator passes.

    Generates the candidate patch, runs all deterministic checks on the
    original and patched source, and rejects before writing. Both CLI and
    library callers must use this instead of calling ``_apply_suggestion``
    directly.

    Returns an :class:`ApplyResult` with ``accepted=True`` and the patched
    source when all checks pass, or ``accepted=False`` with rejection
    reasons otherwise.
    """
    context = ctx or ValidationContext(conventions=conventions)

    # Parse original source for validation context (must parse before patching).
    # Most checks (scope, duplicates, noise) need the ORIGINAL module so that
    # anchor_line refers to the correct line numbers before boilerplate shifts them.
    try:
        original_module = parse_module(source=source, path='<source>')
    except Exception as e:
        return ApplyResult(
            accepted=False,
            rejection_reasons=[f'Failed to parse original source: {e}'],
        )

    # Generate the candidate patch.
    try:
        patched_source, record = _apply_suggestion(
            source,
            suggestion,
            anchor_line=anchor_line,
            position=position,
            conventions=conventions,
        )
    except Exception as e:
        return ApplyResult(
            accepted=False,
            rejection_reasons=[f'Patch generation failed: {e}'],
        )

    # Build full validation context with original + patched source.
    # Patched source is used by parses and ast_invariant checks only.
    context.original_source = source
    context.patched_source = patched_source
    context.conventions = conventions or context.conventions

    # Run every deterministic validator against the original module (line numbers
    # match the original source) with patched source available via context.
    validation = validate_suggestion(
        suggestion,
        original_module,
        anchor_line=anchor_line,
        pattern=pattern,
        ctx=context,
    )

    if not validation.accepted:
        failed = [c for c in validation.checks if not c.passed]
        reasons = '; '.join(c.reason or c.check for c in failed)
        return ApplyResult(
            accepted=False,
            patched_source=patched_source,
            record=record,
            rejection_reasons=[reasons or 'validation failed'],
            validation_result=validation,
        )

    return ApplyResult(
        accepted=True,
        patched_source=patched_source,
        record=record,
        validation_result=validation,
    )


def apply_suggestions(
    source: str,
    suggestions: list[tuple[Suggestion, int, str, RepoConventions | None, str]],
) -> tuple[str, list[PatchRecord]]:
    """Apply multiple suggestions to a single source file.

    Each suggestion is validated against the *original* source module (so
    scope/duplicates/noise checks see the file before any patches) and then
    applied to the progressively patched source. Rejected suggestions are
    skipped (not applied) but still recorded with ``applied=False``.

    Each tuple is ``(suggestion, anchor_line, position, conventions, pattern)``.
    Suggestions are applied bottom-to-top (highest anchor_line first) so that
    line numbers remain valid across insertions.
    """
    records: list[PatchRecord] = []
    current_source = source

    # Parse the original module once so all validations see the unpatched
    # file. Using current_source here would let previously applied patches
    # leak into later validations (e.g. a log added for def b would look like
    # a duplicate when validating def a).
    original_module = parse_module(source=source, path='<source>')

    line_offset = 0
    sorted_suggestions = sorted(suggestions, key=lambda t: t[1], reverse=True)

    for suggestion, anchor_line, position, conventions, pattern in sorted_suggestions:
        current_anchor = anchor_line + line_offset

        # Generate the candidate patch against the current (progressively
        # patched) source so insertions land at the right line.
        try:
            patched_source, record = _apply_suggestion(
                current_source, suggestion, current_anchor, position, conventions
            )
        except Exception as e:
            records.append(
                PatchRecord(
                    suggestion_id=suggestion.candidate_id,
                    file_path='<rejected>',
                    applied=False,
                    rejection_reason=f'Patch generation failed: {e}',
                )
            )
            continue

        # Validate against the original module with the candidate patched
        # source available for parses and ast_invariant checks.
        ctx = ValidationContext(
            original_source=source,
            patched_source=patched_source,
            conventions=conventions,
            file_suggestion_count=0,
        )
        validation = validate_suggestion(
            suggestion,
            original_module,
            anchor_line=anchor_line,
            pattern=pattern,
            ctx=ctx,
        )

        if validation.accepted:
            current_source = patched_source
            records.append(record)
            # Added lines at or above the current anchor shift all lower anchors;
            # the log statement itself sits at/above current_anchor, so count all
            # added lines up to and including current_anchor.
            line_offset += sum(
                1 for added_line in record.lines_added if added_line <= current_anchor
            )
        else:
            failed = [c for c in validation.checks if not c.passed]
            records.append(
                PatchRecord(
                    suggestion_id=suggestion.candidate_id,
                    file_path='<rejected>',
                    applied=False,
                    rejection_reason=(
                        (failed[0].reason or failed[0].check) if failed else 'validation failed'
                    ),
                )
            )

    return current_source, records
