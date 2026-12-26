# Runtime internals

The narration pipeline and its helpers. Most applications drive these through
{py:class}`axiom.session.Session` rather than directly.

The turn itself is played by the `axiom.turn` mod (`mods/axiom.turn/`), not by the engine package.

## `axiom.turn_contract`

```{eval-rst}
.. automodule:: axiom.turn_contract
   :members:
```

The narrative memory subsystem has its own page: [Memory](memory.md). The in-game clock
(`mods/axiom.time/`) and the stat modifiers (`mods/core.stat_dynamics/`) are mods.

## `axiom.rules`

```{eval-rst}
.. automodule:: axiom.rules
   :members:
```

## `axiom.multiplayer`

```{eval-rst}
.. automodule:: axiom.multiplayer
   :members:
```

## `axiom.db_helpers`

```{eval-rst}
.. automodule:: axiom.db_helpers
   :members:
```

## `axiom.textfmt`

```{eval-rst}
.. automodule:: axiom.textfmt
   :members:
```
