# Candidate: binding host values into a program (naming undecided — NOT "$1")

**Status:** Logged, not under investigation. One source of pressure, and it is
not problem evidence. `[reasoned]`

**Why is this being considered?**
The embed API (`rune.compile`, 2026-12-31) binds the program's one input by
name, like a SQL parameter. SQL also has placeholders inside the query
(`WHERE id = $1`). The Rune equivalent would let a host value replace an
identifier such as the start node in `EXPLORE graph FROM start`.

**Problems requiring it:** None from the atlas. The pressure comes from
embedding ergonomics (one shortest-path program reused for many start
nodes), not from a DSA problem.

**Why it is not built:** In `EXPLORE graph FROM start`, `start` is a node
name. Letting a Python value replace it changes what existing programs mean
(a graph with a node literally called `start`). That is a semantics change,
which by `CLAUDE.md` needs repeated, independent, verified pressure first.

**Alternative syntaxes considered:** none, on purpose: capability before
syntax.

**Future work:** If embedded use keeps asking for it, test whether the
current grammar already covers it (compile one program per start node is
cheap and cached), then whether it can be a compile-side rewrite, before any
new form.
