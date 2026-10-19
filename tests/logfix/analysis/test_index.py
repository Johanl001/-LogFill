"""Tests for logfix/analysis/index.py."""

from logfix.analysis.index import parse_module

EXPECTED_TWO = 2
EXPECTED_LINE_FOUR = 4
EXPECTED_LINE_FIVE = 5


def test_parse_module_empty_file() -> None:
    """Test parsing an empty file."""
    mod = parse_module(source='', path='empty.py', module_name='empty')
    assert mod.tree is not None
    assert mod.parse_error is None
    assert len(mod.source_lines) == 0
    assert len(mod.functions) == 0
    assert len(mod.parent_map) == 0


def test_parse_module_only_comments() -> None:
    """Test parsing a file with only comments."""
    code = '# This is a comment\n# Another comment\n'
    mod = parse_module(source=code, path='comments.py', module_name='comments')
    assert mod.tree is not None
    assert mod.parse_error is None
    assert len(mod.source_lines) == EXPECTED_TWO
    assert len(mod.functions) == 0


def test_parse_module_syntax_error() -> None:
    """Test parsing a file with syntax errors records parse_error and continues."""
    code = 'def bad_syntax(:\n    pass\n'
    mod = parse_module(source=code, path='bad.py', module_name='bad')
    assert mod.tree is None
    assert mod.parse_error is not None
    assert 'invalid syntax' in mod.parse_error.lower() or 'syntax' in mod.parse_error.lower()
    assert len(mod.functions) == 0
    assert len(mod.parent_map) == 0


def test_parse_module_functions_and_async() -> None:
    """Test extracting synchronous and asynchronous functions."""
    code = (
        'def sync_func(a, b=1):\n'
        '    return a + b\n\n'
        'async def async_func(x: int) -> int:\n'
        '    return x * 2\n'
    )
    mod = parse_module(source=code, path='funcs.py', module_name='funcs')
    assert mod.tree is not None
    assert mod.parse_error is None
    assert len(mod.functions) == EXPECTED_TWO

    f1 = mod.functions[0]
    assert f1.qualified_name == 'funcs.sync_func'
    assert f1.class_name is None
    assert not f1.is_async
    assert f1.parameters == ['a', 'b']
    assert f1.decorators == []
    assert f1.start_line == 1

    f2 = mod.functions[1]
    assert f2.qualified_name == 'funcs.async_func'
    assert f2.class_name is None
    assert f2.is_async
    assert f2.parameters == ['x']
    assert f2.decorators == []
    assert f2.start_line == EXPECTED_LINE_FOUR


def test_parse_module_nested_and_classes() -> None:
    """Test extracting methods and nested functions with qualified names."""
    code = (
        'class Service:\n'
        '    def handle(self, request):\n'
        '        def inner_helper(val):\n'
        '            return val\n'
        '        return inner_helper(request)\n'
    )
    mod = parse_module(source=code, path='service.py', module_name='service')
    assert mod.tree is not None
    assert mod.parse_error is None
    assert len(mod.functions) == EXPECTED_TWO

    method = mod.functions[0]
    assert method.qualified_name == 'service.Service.handle'
    assert method.class_name == 'Service'
    assert method.parameters == ['self', 'request']

    inner = mod.functions[1]
    assert inner.qualified_name == 'service.Service.handle.inner_helper'
    assert inner.class_name == 'Service'
    assert inner.parameters == ['val']


def test_parse_module_decorated_methods() -> None:
    """Test extracting decorated methods and functions."""
    code = "@app.route('/test')\n@login_required\ndef endpoint():\n    pass\n"
    mod = parse_module(source=code, path='api.py', module_name='api')
    assert len(mod.functions) == 1
    fn = mod.functions[0]
    assert fn.qualified_name == 'api.endpoint'
    assert fn.decorators == ["app.route('/test')", 'login_required']


def test_parse_module_lambdas_ignored() -> None:
    """Test that lambdas are ignored in function table."""
    code = (
        'fn = lambda x: x + 1\n\n'
        'def regular(x):\n'
        '    mapper = lambda y: y * 2\n'
        '    return mapper(x)\n'
    )
    mod = parse_module(source=code, path='lambdas.py', module_name='lambdas')
    assert len(mod.functions) == 1
    assert mod.functions[0].qualified_name == 'lambdas.regular'


def test_parse_module_parent_map() -> None:
    """Test parent map connects child nodes to parent AST nodes."""
    code = 'x = 1 + 2'
    mod = parse_module(source=code, path='math_expr.py', module_name='math_expr')
    assert mod.tree is not None
    # x = 1 + 2 has an Assign node whose parent is Module
    assign_node = mod.tree.body[0]
    assert mod.parent_map[assign_node] == mod.tree
