# Contract: group activity plans, facilitation moves and the teacher guide

**Owner**: `003-curriculum` · **Consumers**: `011-facilitation` (plans and moves), `007-evaluation` (seed group plans for GS-GRP), `008-outcomes` (the words of a plan) · **Added**: 2026-12-02 (CUR-2026-12-02); **built** 2026-12-02 with fakes (CUR-2026-12-02 b; CUR-D20 to CUR-D26)

**Every text below is a DRAFT** (CUR-D25): a seed for the educators and the owner to replace, marked `draft` in the catalog, Korean first with an English gloss for readers, never spoken to a child
until an educator (a bilingual one for the Korean) and the owner have approved it and `005` has pre-approved it. Nothing here is Ark Academy's content or a decision on the persona's name (CUR-Q9).

## `GroupPlan` (published language, `curriculum.contracts`)

```python
# as built (curriculum.contracts, contracts/group.py): the published language; `GroupPlanPort` is what `011` calls
PublishedGroupPlan(plan_id, version, content_hash, course_id, words: tuple[ItemRef, ...], phases: tuple[Phase, ...], ladder: tuple[MoveId, ...],
                   moves: tuple[FacilitationMove, ...],          # the plan's whole catalog (the ladder's and the plan-level moves are in it)
                   params: GroupPlanParams, persona: PersonaLines, guide: TeacherGuideRef, safe_scripts: tuple[str, ...], drafts: frozenset[str])
Phase(phase_id, kind: WarmUp|Activity|Review|Close, budget_s, mode: Whole|Breakout, turn_pattern: RoomOnly|RoundRobin|PairPrompts,
      activity: ActivityKind | None, items: tuple[ItemRef, ...],     # what a `{word}` slot stands for
      conceals: tuple[ItemRef, ...], script: tuple[MoveId, ...], moves: tuple[FacilitationMove, ...], language: ko|en|mixed)
ActivityKind = call_and_response | pair_prompt | hand_signal | song          # closed list (CUR-D20)
FacilitationMove(move_id, kind, texts: {ko, en: MoveText(text, text_hash, verdict_ref)}, slots: frozenset[nickname|word|own],
                 leak_specs: tuple[LeakSpec, ...],              # of the words a `{word}` slot of the move may stand for
                 rung: int | None, activity: ActivityKind | None)
GroupPlanPort.published_plan(plan_id, version, content_hash)     # UnknownGroupPlan, or DraftTextRefused for a production profile (CUR-D25)
GroupPlanPort.next_plan(course_id, roster_size)                  # the newest published plan of the course, or None
well_formed(plan) -> list[Problem]; words(plan) -> tuple[ItemRef, ...]; slots_of(text)
```

`words(plan)` lists every item the plan names, so that `011` and `008` can compare it with a held-out set (OUT-D31); a plan is published per word set (A and B twins when the class pilot needs them).
The shapes are those of `011`'s data-model section 2 (phases, `turnPattern`, `script`, `moves`, the ladder and the parameters); `well_formed(plan)` is one pure function that `Publish` calls and `011`'s `OpenClass`
calls again at runtime, so that a published plan is always one that `OpenClass` accepts (a contract test).

## Move kinds and the seed catalog (drafts; `{word}` is the plan item, `{nickname}` the addressee)

Kinds (as `011` uses them): `PhaseIntro`, `PromptRoom`, `CallAndResponse`, `PairPrompt`, `HandSignal`, `PraiseGroup`, `Invite`, `ReleaseTurn`, `EchoChild`, `WaitCue`, `ResumeCue`, `ReAnchor` (ladder rungs 1 to 3),
`HandBack` (rung 4), `WrapUp`, `Goodbye`. Only `Invite`, `ReleaseTurn` carry `{nickname}`; only `EchoChild` carries the child's own words (`{own}`); `{word}` is refused in any phase that conceals the item (CUR-I2 S5). Built: two phase introductions are added to the table below (`mv.phase.next`, "다음 활동을 해 봐요!" / "Let's try the next activity!"; `mv.phase.close`, "이제 마무리해 봐요." / "Now let's finish up."), because every phase needs one.

| Move id | Kind | Korean (draft) | English gloss (draft) |
|---|---|---|---|
| `mv.warmup.hello` | PhaseIntro | "오늘은 함께 영어 단어로 놀아 봐요." | "Today let's play with English words together." |
| `mv.prompt.picture` | PromptRoom | "그림을 보세요. 무엇일까요?" | "Look at the picture. What is it?" |
| `mv.callresp.say` | CallAndResponse | "{word}! 모두 같이 말해요." | "{word}! Everyone say it together." |
| `mv.callresp.echo` | CallAndResponse | "내가 말하면 따라 해요!" | "I say it, you say it!" |
| `mv.pair.tell` | PairPrompt | "짝에게 말해 보세요: {word}!" | "Tell your partner: {word}!" |
| `mv.hand.know` | HandSignal | "알면 손을 머리 위로 올려요." | "If you know it, raise your hand over your head." |
| `mv.hand.unsure` | HandSignal | "잘 모르면 손을 가슴에 대요." | "If you're not sure, put your hand on your chest." |
| `mv.invite.try` | Invite | "{nickname}, 해 볼래요?" | "{nickname}, would you like to try?" |
| `mv.release.ok` | ReleaseTurn | "괜찮아요, {nickname}. 다음에 해 봐요." | "That's okay, {nickname}. Try next time." |
| `mv.echo.word` | EchoChild | "{word}! 잘 들었어요." | "{word}! We heard you." |
| `mv.praise.group` | PraiseGroup | "모두 정말 잘했어요!" | "Everyone did really well!" |
| `mv.wait` | WaitCue | "천천히 해도 괜찮아요." | "Take your time; it's okay." |
| `mv.resume` | ResumeCue | "다시 시작해 볼까요?" | "Shall we start again?" |
| `mv.reanchor.comeback` | ReAnchor (rung 1) | "우리 다시 단어로 돌아와요." | "Let's come back to our word." |
| `mv.reanchor.hands` | ReAnchor (rung 2) | "모두 손으로 보여 주세요!" | "Everyone, show me with your hands!" |
| `mv.reanchor.teacher` | ReAnchor (rung 3) | "선생님께 도와 달라고 할까요?" | "Shall we ask the teacher to help?" |
| `mv.handback` | HandBack (rung 4) | "여기서부터는 선생님이 이어 주실 거예요." | "From here, your teacher will carry on." |
| `mv.wrapup` | WrapUp | "오늘 배운 단어를 다시 말해 봐요." | "Let's say today's words again." |
| `mv.goodbye` | Goodbye | "오늘 정말 즐거웠어요. 또 만나요!" | "That was so much fun today. See you again!" |
| `mv.song.intro` | PromptRoom (song) | "이제 노래를 불러 봐요!" | "Now let's sing!" |
| `mv.song.chant` | CallAndResponse (song) | "{word}, {word}, 손뼉 짝짝!" | "{word}, {word}, clap clap!" |

The hand signals give a way to take part without speaking (nobody is forced, FAC-I2). The safe responses (`grp.safe.*`) are `005`'s scripts, named by id in a plan and never authored here. The persona's own
lines (`persona.intro`: "안녕, 친구들! 나는 루미예요." / "Hello, friends! I'm Lumi."; `persona.goodbye`) are the only texts that name the persona; every other text says "I" or nothing (CUR-D23), so a change of the name touches
two lines.

## Activity kinds

| Kind | What the room does | Turn pattern | Notes |
|---|---|---|---|
| `call_and_response` | the facilitator says, the room repeats; a word is concealed until its reveal move | `RoomOnly` | the default warm-up and review |
| `pair_prompt` | the room turns to a partner and says the word | `PairPrompts` (breakout of two, a teacher console must acknowledge, SAF-D28) | the highest-stakes mode |
| `hand_signal` | the room answers with a hand signal (know, unsure) | `RoomOnly` or `RoundRobin` | no voice needed |
| `song` | a chant with a rhythm cue, one verse per word, lyrics by Ark's educators (`in-house` licence, CUR-D12) | `RoomOnly` | a melody or an audio asset is not in scope: licence and singing are CUR-Q8 and `006`'s |

## The teacher guide (CUR-D24)

A `TeacherGuide` is part of the plan version: Korean first, English second, written by the educators and approved per hash; usage `teacher` (never retrieved for teaching, CUR-P1; never spoken, so neither the
output guard nor the leak check applies to it, and it may name the concealed words). Sections: what the class is for; the phases and their time boxes; what Lumi says in each phase (the moves above); how to
pause, skip, take over, release, end and remove a child (the console of `009` contracts/teacher-console.md); what the hand signals mean; what to do after an alert (the alert has no transcript, SAF-D24; the
teacher's own duties are SAF-Q9); what Lumi never does (name a child's mistakes, compare children, use video, keep audio); and how to end a breakout. A guide with a synthetic roster and no real child's data.
