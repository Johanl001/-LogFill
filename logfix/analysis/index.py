"""AST parsing and module indexing for Python source files."""

import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class FunctionInfo:
    """Metadata about a function or method in a module."""

    qualified_name: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    class_name: str | None
    is_async: bool
    decorators: list[str]
    start_line: int
    end_line: int
    parameters: list[str]


@dataclass
class ParsedModule:
    """Represents a parsed Python module with metadata and function index."""

    path: str
    tree: ast.Module | None
    source_lines: list[str]
    parent_map: dict[ast.AST, ast.AST] = field(default_factory=dict)
    functions: list[FunctionInfo] = field(default_factory=list)
    parse_error: str | None = None


def _format_decorator(node: ast.expr) -> str:
    """Format an AST decorator expression as a string."""
    try:
        return ast.unparse(node).strip()
    except Exception:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return f'{_format_decorator(node.value)}.{node.attr}'
        return ''


def _extract_parameters(args: ast.arguments) -> list[str]:
    """Extract parameter names in order from an ast.arguments node."""
    params: list[str] = []
    for arg in args.posonlyargs:
        params.append(arg.arg)
    for arg in args.args:
        params.append(arg.arg)
    for arg in args.kwonlyargs:
        params.append(arg.arg)
    if args.vararg is not None:
        params.append(f'*{args.vararg.arg}')
    if args.kwarg is not None:
        params.append(f'**{args.kwarg.arg}')
    return params


def _build_parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    """Build a map from each child AST node to its parent."""
    parent_map: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent
    return parent_map


def _collect_functions(
    tree: ast.Module,
    module_prefix: str,
) -> list[FunctionInfo]:
    """Collect function table with nested qualified names."""
    functions: list[FunctionInfo] = []

    def visit_block(
        statements: list[ast.stmt],
        current_prefix: str,
        current_class: str | None,
    ) -> None:
        for stmt in statements:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_name = stmt.name
                qname = f'{current_prefix}.{fn_name}' if current_prefix else fn_name
                is_async = isinstance(stmt, ast.AsyncFunctionDef)
                decorators = [_format_decorator(d) for d in stmt.decorator_list]
                # Filter out positional args only parameters or raw param names
                raw_params = [
                    arg.arg
                    for arg in (stmt.args.posonlyargs + stmt.args.args + stmt.args.kwonlyargs)
                ]
                start_line = stmt.lineno
                end_line = getattr(stmt, 'end_lineno', stmt.lineno)

                info = FunctionInfo(
                    qualified_name=qname,
                    node=stmt,
                    class_name=current_class,
                    is_async=is_async,
                    decorators=decorators,
                    start_line=start_line,
                    end_line=end_line,
                    parameters=raw_params,
                )
                functions.append(info)
                # Recursively visit nested functions/classes inside function body
                visit_block(stmt.body, qname, current_class)

            elif isinstance(stmt, ast.ClassDef):
                cls_name = stmt.name
                new_prefix = f'{current_prefix}.{cls_name}' if current_prefix else cls_name
                # Inside class body, statements belong to this class
                for item in stmt.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        method_name = item.name
                        method_qname = f'{new_prefix}.{method_name}'
                        is_async = isinstance(item, ast.AsyncFunctionDef)
                        decorators = [_format_decorator(d) for d in item.decorator_list]
                        raw_params = [
                            arg.arg
                            for arg in (
                                item.args.posonlyargs + item.args.args + item.args.kwonlyargs
                            )
                        ]
                        start_line = item.lineno
                        end_line = getattr(item, 'end_lineno', item.lineno)

                        info = FunctionInfo(
                            qualified_name=method_qname,
                            node=item,
                            class_name=cls_name,
                            is_async=is_async,
                            decorators=decorators,
                            start_line=start_line,
                            end_line=end_line,
                            parameters=raw_params,
                        )
                        functions.append(info)
                        # Nested functions inside methods
                        visit_block(item.body, method_qname, cls_name)
                    elif isinstance(item, ast.ClassDef):
                        # Nested class
                        visit_block([item], new_prefix, item.name)

    visit_block(tree.body, module_prefix, None)
    return functions


def parse_module(
    source: str,
    path: str = '',
    module_name: str | None = None,
) -> ParsedModule:
    """Parse a Python source string into a ParsedModule with function index.

    Args:
        source: Python source code as text
        path: Path or filename of the module
        module_name: Dot-separated module name (inferred from path if omitted)

    Returns:
        ParsedModule instance
    """
    source_lines = source.splitlines()

    if module_name is None:
        if path:
            module_name = Path(path).stem
        else:
            module_name = ''

    try:
        tree = ast.parse(source, filename=path or '<string>')
    except SyntaxError as err:
        return ParsedModule(
            path=path,
            tree=None,
            source_lines=source_lines,
            parent_map={},
            functions=[],
            parse_error=f'{err.__class__.__name__}: {err}',
        )

    parent_map = _build_parent_map(tree)
    functions = _collect_functions(tree, module_name)

    return ParsedModule(
        path=path,
        tree=tree,
        source_lines=source_lines,
        parent_map=parent_map,
        functions=functions,
        parse_error=None,
    )
