# Lessons Learned

Mistakes, gotchas, and surprising behaviors discovered during development. Read before touching the relevant area again.

Format:
```
## YYYY-MM-DD: Short description

**Area:** module or component

**What happened:** The bug, quirk, or misunderstanding.

**Fix/Workaround:** What was done or what to watch for.
```

## 2026-10-31: libcst IndentedBlock indentation doubling in the patcher

**Area:** `logfix/patching/apply.py` (`_rebuild_with_insertion`)

**What happened:** The chain rebuild step treated every link uniformly: `kids = list(field_value.body)` and `kids[child_index] = new_node`. For links where the statement's container IS an IndentedBlock (reached via `child_index == -1`), this stuffed a whole rebuilt IndentedBlock inside another IndentedBlock's `.body`, doubling indentation (4 → 8 → 12 spaces) on nested statements like `def outer():\n    def inner(x):\n        pass`.

**Fix/Workaround:** Links with `child_index < 0` (single IndentedBlock fields such as `FunctionDef.body`/`orelse`/`finalbody`) replace the field wholesale: `node.with_changes(**{field_name: new_node})`. Only tuple-field links (`index >= 0`) splice into `kids[index]`.

## 2026-10-31: MetadataWrapper deep-copies the tree

**Area:** `logfix/patching/apply.py` (`_find_statement_container`)

**What happened:** Traversing the originally parsed module for location lookup produced `None` from `PositionProvider` lookups, because keys belong to the wrapper's deep-copied tree. The patcher silently fell back to appending at end of file.

**Fix/Workaround:** Always locate statements and rebuild from `wrapper.module`; never mix nodes from the original module with the wrapper's copy.

## 2026-10-31: difflib emits lines without terminators on this Python build

**Area:** `logfix/patching/apply.py` (`apply_suggestion` diff computation)

**What happened:** `difflib.unified_diff(..., keepends=True, lineterm='')` produced copied/header lines without `'\n'` on this Python 3.10 build, smashing the diff output.

**Fix/Workaround:** Call `splitlines()` on both sources (no keepends/lineterm), then normalize every emitted line to end with `'\n'` before joining.

## 2026-12-07: match/case capture patterns are ast.MatchAs, not ast.Name

**Area:** `logfix/validation/scope.py` (`_extract_target_names`, `_analyze_match`)

**What happened:** `_extract_target_names` only handled `ast.Name` assignment targets, so `case x:` capture patterns (`ast.MatchAs` with `name='x'`) bound nothing. Capture variables were wrongly rejected by the scope validator inside case bodies.

**Fix/Workaround:** Add an `ast.MatchAs` branch that adds `node.name` when non-None (`case _:` binds nothing). Regression tests added in tests/logfix/validation/test_scope.py.

## 2026-10-31: Patcher draft test expectations were wrong

**Area:** `tests/logfix/patching/test_apply.py`

**What happened:** Draft `lines_added` expectations ([1, 2, 6] for a 5-line file; [4] when `anchor_line=3` is `def foo(x):` with `position='before'`) and the match test searching for `"x: %s"` (default template is `"Entry: %s"`) with `anchor_line=2` (`case 1:`, where `position='before'` produces invalid Python — `case` must lead a match block) did not match correct behavior.

**Fix/Workaround:** Corrected expectations to `[1, 2, 5]`; moved `existing_logger` anchor to line 4 (`pass`); moved `match_statement` anchor to line 3 (`pass` inside the case block).