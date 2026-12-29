"""How one place can reach another through the recorded infrastructure.

- facts: what is recorded, read once and kept until it changes.
- policy: how far a record can be trusted, and for how long.
- explore: which moves the records allow, as a graph that starts at one place.
- search: the best paths through that graph.
- explain: a path in words, with the evidence for every step.
- engine: the questions the API asks.

The model, and what it does not claim, is described in docs/routing.md.
"""
