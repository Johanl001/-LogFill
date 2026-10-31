# Architecture Decision Log

Each entry records a significant architectural decision, the context, the alternatives considered, and the reason for the choice. Add entries when a decision is made that affects multiple modules or sets a precedent.

Format:
```
## YYYY-MM-DD: Short title

**Context:** What situation triggered this decision?

**Decision:** What was chosen.

**Alternatives:** What else was considered and why it was rejected.

**Consequences:** Implications for future work.
```

## 2026-10-31: Libcst path-based tree rebuild for the patcher

**Context:** `logfix/patching/apply.py` must insert log statements into a libcst CST without breaking metadata. `MetadataWrapper` deep-copies the tree on construction, so `PositionProvider` keys belong to the wrapper's copy (`wrapper.module`), not the originally parsed module. A `CSTTransformer` or direct mutation of the original tree fails: rebuilt/mutated nodes no longer match metadata keys, and the location lookup silently falls back to appending at end of file.

**Decision:** Traverse the wrapper's copy tree to locate the target statement, recording a chain of `(parent_node, field_name, child_index)` links from root to container. Rebuild bottom-to-top: insert into the container's field, then rewrap each ancestor via `with_changes`. Tuple fields splice `kids[index] = new_node`; single-node IndentedBlock fields (e.g. `FunctionDef.body`, reached via `child_index == -1`) are replaced wholesale with `node.with_changes(**{field: new_node})` — splicing into an IndentedBlock's `.body` nests one IndentedBlock inside another and doubles indentation. When the container is the module root, boilerplate and statement insertion are combined into one module-body rebuild; the statement insertion is applied first so boilerplate lands first when both target the same index.

**Alternatives:** `CSTTransformer` (rejected: metadata keys broken by deep-copy), mutating the originally parsed tree (rejected: PositionProvider key mismatch), libcst codemod wrappers (rejected: unnecessary abstraction for single-file patching).

**Consequences:** All patcher tree navigation must use `wrapper.module`, never the originally parsed module. IndentedBlock fields are wholesale replacements, never tuple splices.