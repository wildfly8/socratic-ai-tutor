---
kb_file_id: "1Iw35CLOzVhdEfMvUWP6_XHoMAzWG1UUJ"
kb_name: "lottery-epistemic-closure.md"
kb_modified_time: "2026-10-05T05:18:37.436Z"
title: "Lottery Propositions: Keep Probability Out of Knowledge"
summary: "Mixing high Pr(p) into the knowledge operator breaks epistemic closure and JTB — lottery and preface paradoxes are category errors, not deep paradoxes."
tags: ["epistemology", "logic", "probability", "stackexchange"]
---

# Lottery Propositions: Keep Probability Out of Knowledge

Synthesized from [Stack Exchange activity](stackexchange/activity-index.md), **2022–2023** — the sustained thread [What are lottery propositions?](https://philosophy.stackexchange.com/questions/87338) and related work on [Nozick's tracking theory](https://philosophy.stackexchange.com/questions/81634) (2021–2022), [tracking vs closure examples](https://philosophy.stackexchange.com/questions/107503) (2023).

**Not** the 2026 Solomonoff/induction thread — this is the **earlier epistemic-logic** cluster.

## Thesis

**K** (knowledge) and **Pr** (probability) must not be mixed in one operator.

Lottery and preface "paradoxes" are often **errors**: smuggling `K(p)` from `Pr(p) ≈ 1` while still wanting **JTB** and **closure**.

```text
Wrong:  K_new(p) := K( Pr(p) ≥ t )     for t close to 1
Right:  high Pr(p)  →  rational belief that p is likely, not Kp
```

Snow is white because snow is white — **no uncertainty**. "I will lose the lottery" / "I will be alive tomorrow" — **not** JTB knowledge even when odds feel overwhelming.

## Why epistemic closure matters

Most people expect:

```text
Kp ∧ Kq  →  K(p ∧ q)
```

Kyburg-style and Nozick-style moves **reject closure** to save lottery assertions as "knowledge." Activity rejects that trade:

| If you break closure | You lose |
|----------------------|--------|
| `Kp ∧ Kq → K(p∧q)` | Most of proof culture |
| Mixed **K** and **Pr** | Clean logic / math split |
| JTB | Need ad hoc **K_new** definitions |

**Why study logic** if conjunction of knowns is not known?

## Epistemic logic is non-normal

Separate confusion: treating epistemic logic like normal modal logic with **Nec** → logical omniscience.

- **K** already embeds justification in JTB tradition  
- Lottery confusion = adding **probability** inside **K**  
- Empirical uncertainty belongs in **statistics**, not in **theorem proving**

Activity (2022): differentiate **rational logic** (classic/intuitionistic) from **empirical probability** — applied fields use stats; pedagogy uses deterministic models.

## Nozick tracking as cautionary tale

Nozick: truth-tracking across nearby possible worlds — **rejects closure**; "method" to arrive at belief can feel **circular** (competent to judge "in Boston" but not "not BIV").

Activity prefers:

- Keep **JTB** (with Gettier awareness)  
- Reject **lottery as knowledge** via **first principle** — don't infer **K** from high **Pr**  
- Moore's hand: subtle assumptions (not p-zombie, closure) — not lottery-grade uncertainty

Tracking useful as **reliabilism sketch**; not worth **closure** sacrifice for lottery wins.

## "Probable proof" is a muddle

Feb 2023 follow-up: **proof** lives in logic **without** probability mixin — else closure breaks and formal inference loses point. Fuzzy IF-THEN is deterministic; philosophical argument is **conservative extension** of math — cannot "probably" prove what math cannot prove.

Connects to [Second Kind Knowledge](second-kind-knowledge.md): logic is **second kind** — don't pollute it with **Pr** without naming a new **F**.

## Practical takeaway

1. **Never** promote `Pr(p) ≈ 1` to **Kp** if you want JTB + closure.  
2. **Lottery/preface** = category error, not deep paradox.  
3. **Stats for empirical**; **logic for knowledge operator** — keep the split.  
4. Nozick trades closure for tracking — know the cost before adopting.  
5. Forum habit: when someone says "I know X" with uncertainty — ask if they mean **K** or **high confidence**.

---

*Next: [Zeno and Incomplete Definition](zeno-incomplete-definition.md) · [Unfolding activity](stackexchange/activity-index.md).*
