"""Application layer of the progress context: use cases and ports; no vendor client, no framework.

How the service is put together (the composition root is `009-platform`'s, T036 of specs/002-learner-progress/tasks.md):

    gate = FamilyGate(family_gate, family_db.begin)           # `004`'s `LearnerGate`, read by the family storage (adapters/family.py)
    store = PgProgressStore(connect, gate, connect_audit=...)  # or InMemoryProgressStore(gate) in tests and development
    consumer = EvidenceConsumer(store, ConfiguredZone())      # registered with the outbox relay for tutoring.evidence and
                                                              # tutoring.lifecycle; `ProgressPurgeTarget(consumer)` goes into the
                                                              # deletion manifest of `family.application.purge.PurgeService`; the
                                                              # zone port is `004`'s once it publishes the learner's zone (LRN-Q4)
    queries = ProgressQueries(store, clock)                   # the `ProgressPort` that 001-tutoring's session assembly reads
    reports = ReportService(store, concept_labels)            # the weekly job (`render`) and the learner's and guardian's screens
                                                              # (`view`, `text`); `concept_labels` is `003-curriculum`'s `ConceptLabels`

Every port is asynchronous; the domain it drives is pure and synchronous.
"""
