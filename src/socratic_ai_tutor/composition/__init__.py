"""The composition root (specs/009-platform T053, T094; plan.md "How a process starts"): what each process mounts, which relay
consumer it registers for every topic a context publishes, which jobs the scheduler serves, and the code that does it.

It belongs to no context: it is the one place that may know several of them, and it only wires (no rule of any context lives here).
`table` is the data (and the recorded decisions of what is not wired yet); `handlers` are the adapters from an outbox row to a context's
consumer; `wiring` registers them on the platform's relay and scheduler and checks a profile."""
