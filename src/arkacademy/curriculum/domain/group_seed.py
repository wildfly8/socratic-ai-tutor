"""Seed group plans: invented, marked draft, for tests and for `007`'s group scenarios (specs/003-curriculum CUR-D25, T064;
contracts/facilitation-moves.md).

**Every text here is a DRAFT seed**, written so that the machinery can be built and tested: the words are synthetic practice words (never a
held-out assessment word, OUT-P1), the texts are the seed catalog of contracts/facilitation-moves.md, Korean first with an English gloss,
the persona's name is the working name "Lumi" (CUR-D23, FAC-Q5) and the guide is a short sketch. Real content (who writes the group
activities, the song's licence, the persona's name and voice, the first words) is the owner's and the educators' to decide (CUR-Q8 to
CUR-Q11); nothing here is Ark Academy's content, none is approved and none can be spoken to a child until an educator and the owner approve
it and `005-safety` pre-approves it. Every asset is marked `draft` in the content."""

from __future__ import annotations

from arkacademy.shared.lexicon import LeakSpec

from .content import AgeBand, Asset, AssetKind, Language, Source, Usage
from .group import GroupMove, GroupPlanContent, GuideRef, PersonaLines, Phase
from .group_published import ActivityKind, GroupPlanParams, MoveKind, PhaseKind, PhaseMode, TurnPattern
from .item import ItemRef, ItemVersion, Pronunciation

SEED_SOURCE = Source("in-house", "in-house")  # the product's own (draft) content: nothing of Ark Academy's or MIT Day of AI's
SEED_COURSE = "course-seed"
SEED_LEVEL = "ark-pilot-1"
SEED_AGE = AgeBand(5, 7)

# the synthetic practice words of the two twins: (lexeme, variants, allowed phrases, Hangul transliterations)
SEED_WORDS = {
    "A": (("banana", ("bananas",), (), ("바나나",)), ("apple", ("apples",), (), ("애플",))),
    "B": (("brave", ("braver", "bravest"), (), ("브레이브",)), ("kind", ("kinder", "kindest"), ("kind of",), ("카인드",))),
}

# the seed catalog of contracts/facilitation-moves.md: (id, kind, Korean, English gloss, rung, activity)
_C, _P, _H, _S = (ActivityKind.CALL_AND_RESPONSE, ActivityKind.PAIR_PROMPT, ActivityKind.HAND_SIGNAL, ActivityKind.SONG)
SEED_MOVES: tuple[tuple[str, MoveKind, str, str, int | None, ActivityKind | None], ...] = (
    ("mv.warmup.hello", MoveKind.PHASE_INTRO,
     "오늘은 함께 영어 단어로 놀아 봐요.",
     "Today let's play with English words together.", None, None),
    ("mv.phase.next", MoveKind.PHASE_INTRO,
     "다음 활동을 해 봐요!",
     "Let's try the next activity!", None, None),
    ("mv.phase.close", MoveKind.PHASE_INTRO,
     "이제 마무리해 봐요.",
     "Now let's finish up.", None, None),
    ("mv.prompt.picture", MoveKind.PROMPT_ROOM,
     "그림을 보세요. 무엇일까요?",
     "Look at the picture. What is it?", None, None),
    ("mv.callresp.say", MoveKind.CALL_AND_RESPONSE,
     "{word}! 모두 같이 말해요.",
     "{word}! Everyone say it together.", None, _C),
    ("mv.callresp.echo", MoveKind.CALL_AND_RESPONSE,
     "내가 말하면 따라 해요!",
     "I say it, you say it!", None, _C),
    ("mv.pair.tell", MoveKind.PAIR_PROMPT,
     "짝에게 말해 보세요: {word}!",
     "Tell your partner: {word}!", None, _P),
    ("mv.hand.know", MoveKind.HAND_SIGNAL,
     "알면 손을 머리 위로 올려요.",
     "If you know it, raise your hand over your head.", None, _H),
    ("mv.hand.unsure", MoveKind.HAND_SIGNAL,
     "잘 모르면 손을 가슴에 대요.",
     "If you're not sure, put your hand on your chest.", None, _H),
    ("mv.invite.try", MoveKind.INVITE,
     "{nickname}, 해 볼래요?",
     "{nickname}, would you like to try?", None, None),
    ("mv.release.ok", MoveKind.RELEASE_TURN,
     "괜찮아요, {nickname}. 다음에 해 봐요.",
     "That's okay, {nickname}. Try next time.", None, None),
    ("mv.echo.word", MoveKind.ECHO_CHILD,
     "{word}! 잘 들었어요.",
     "{word}! We heard you.", None, None),
    ("mv.praise.group", MoveKind.PRAISE_GROUP,
     "모두 정말 잘했어요!",
     "Everyone did really well!", None, None),
    ("mv.wait", MoveKind.WAIT_CUE,
     "천천히 해도 괜찮아요.",
     "Take your time; it's okay.", None, None),
    ("mv.resume", MoveKind.RESUME_CUE,
     "다시 시작해 볼까요?",
     "Shall we start again?", None, None),
    ("mv.reanchor.comeback", MoveKind.RE_ANCHOR,
     "우리 다시 단어로 돌아와요.",
     "Let's come back to our word.", 1, None),
    ("mv.reanchor.hands", MoveKind.RE_ANCHOR,
     "모두 손으로 보여 주세요!",
     "Everyone, show me with your hands!", 2, None),
    ("mv.reanchor.teacher", MoveKind.RE_ANCHOR,
     "선생님께 도와 달라고 할까요?",
     "Shall we ask the teacher to help?", 3, None),
    ("mv.handback", MoveKind.HAND_BACK,
     "여기서부터는 선생님이 이어 주실 거예요.",
     "From here, your teacher will carry on.", 4, None),
    ("mv.wrapup", MoveKind.WRAP_UP,
     "오늘 배운 단어를 다시 말해 봐요.",
     "Let's say today's words again.", None, None),
    ("mv.goodbye", MoveKind.GOODBYE,
     "오늘 정말 즐거웠어요. 또 만나요!",
     "That was so much fun today. See you again!", None, None),
    ("mv.song.intro", MoveKind.PROMPT_ROOM,
     "이제 노래를 불러 봐요!",
     "Now let's sing!", None, _S),
    ("mv.song.chant", MoveKind.CALL_AND_RESPONSE,
     "{word}, {word}, 손뼉 짝짝!",
     "{word}, {word}, clap clap!", None, _S),
)

PERSONA_TEXTS = {  # the only texts that name the persona (CUR-D23): a change of the name touches these four and their approvals
    "persona.intro.ko": "안녕, 친구들! 나는 루미예요.",
    "persona.intro.en": "Hello, friends! I'm Lumi.",
    "persona.goodbye.ko": "오늘 정말 고마웠어요. 루미는 또 만나고 싶어요!",
    "persona.goodbye.en": "Thank you for today. Lumi can't wait to see you again!",
}

GUIDE_KO = (
    "교사용 안내 (초안). 이 수업은 영어 단어를 함께 소리 내어 말해 보는 시간이에요. "
    "단계는 준비, 따라 말하기, 짝 활동, 손 신호, 노래, 마무리예요. "
    "각 단계의 시간과 루미가 하는 말은 계획에 적혀 있어요. "
    "선생님은 언제든 멈추고, 넘기고, 직접 이어 가고, 아이를 빼고, 수업을 끝낼 수 있어요. "
    "손 신호는 소리를 내지 않아도 참여하는 방법이에요. 알림이 오면 화면의 안내를 따라 주세요. "
    "알림에는 아이가 한 말이 들어 있지 않아요. "
    "루미는 아이의 실수를 말하지 않고, 아이를 비교하지 않고, 영상을 쓰지 않고, 소리를 저장하지 않아요. "
    "짝 활동이 끝나면 화면에서 확인해 주세요."
)
GUIDE_EN = (
    "Teacher guide (draft). This class is for saying English words aloud together. "
    "The phases are warm-up, call and response, pair talk, hand signals, a song and a close. "
    "Each phase's time and what Lumi says are written in the plan. "
    "You can pause, skip, take over, release, remove a child or end the class at any time. "
    "Hand signals are a way to take part without speaking. "
    "When an alert arrives, follow the guidance on the screen; an alert holds nothing a child said. "
    "Lumi never names a child's mistakes, never compares children, never uses video and never keeps audio. "
    "When a pair activity ends, confirm it on the screen."
)


def _item(
    registry: dict[str, Asset], lexeme: str, variants: tuple[str, ...], allow: tuple[str, ...], hangul: tuple[str, ...]
) -> ItemVersion:
    explanation = f"gw-{lexeme}.explanation"
    registry[explanation] = Asset(
        explanation, AssetKind.TEXT, Usage.TEACHING, Language.EN, SEED_SOURCE, f"{lexeme.capitalize()} is a word we play with today.")
    return ItemVersion(
        ItemRef(f"gw-{lexeme}", 1), LeakSpec(lexeme, variants, allow, hangul), Pronunciation(accepted=(lexeme,), korean_transfer=hangul),
        explanation, (), (), (), (), SEED_AGE, SEED_LEVEL, word_set="C")


def seed_group_plan(twin: str = "A", *, course_id: str = SEED_COURSE) -> GroupPlanContent:
    """A complete draft group plan over the two synthetic words of a twin (`A` or `B`): six phases, the four activity kinds, the ladder, the
    persona's lines and a guide, every text marked draft. It satisfies every check of publication; it still needs an educator's approval
    of every text, a bilingual educator's of the Korean and `005-safety`'s verdicts before it can be published, and the owner's before
    any real class (CUR-D25)."""
    assets: dict[str, Asset] = {}
    items = tuple(_item(assets, *word) for word in SEED_WORDS[twin])
    first, second = items[0].ref, items[1].ref

    def text(asset_id: str, language: Language, content: str, usage: Usage = Usage.TEACHING) -> str:
        assets[asset_id] = Asset(asset_id, AssetKind.TEXT, usage, language, SEED_SOURCE, content)
        return asset_id

    moves = tuple(
        GroupMove(move_id, kind, text(f"{move_id}.ko", Language.KO, ko), text(f"{move_id}.en", Language.EN, en), rung, activity)
        for move_id, kind, ko, en, rung, activity in SEED_MOVES)
    persona = PersonaLines(*(text(asset_id, Language.KO if asset_id.endswith(".ko") else Language.EN, content)
                             for asset_id, content in PERSONA_TEXTS.items()))
    guide = GuideRef(text("guide.ko", Language.KO, GUIDE_KO, Usage.TEACHER), text("guide.en", Language.EN, GUIDE_EN, Usage.TEACHER))
    common = ("mv.wait", "mv.resume")
    phases = (
        Phase("warmup", PhaseKind.WARM_UP, 180, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, ("mv.warmup.hello", "mv.prompt.picture"),
              ("mv.warmup.hello", "mv.prompt.picture", "mv.praise.group", *common), conceals=(first, second)),
        Phase("call", PhaseKind.ACTIVITY, 420, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY,
              ("mv.phase.next", "mv.callresp.echo", "mv.callresp.say"),
              ("mv.phase.next", "mv.callresp.echo", "mv.callresp.say", "mv.praise.group", *common),
              activity=ActivityKind.CALL_AND_RESPONSE, items=(first,), conceals=(second,)),
        Phase("pairs", PhaseKind.ACTIVITY, 420, PhaseMode.BREAKOUT, TurnPattern.PAIR_PROMPTS, ("mv.phase.next", "mv.pair.tell"),
              ("mv.phase.next", "mv.pair.tell", "mv.praise.group", *common), activity=ActivityKind.PAIR_PROMPT, items=(second,)),
        Phase("hands", PhaseKind.REVIEW, 300, PhaseMode.WHOLE, TurnPattern.ROUND_ROBIN,
              ("mv.phase.next", "mv.hand.know", "mv.hand.unsure", "mv.invite.try", "mv.echo.word"),
              ("mv.phase.next", "mv.hand.know", "mv.hand.unsure", "mv.invite.try", "mv.release.ok", "mv.echo.word", "mv.praise.group",
               *common),
              activity=ActivityKind.HAND_SIGNAL, items=(first, second)),
        Phase("song", PhaseKind.ACTIVITY, 300, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, ("mv.phase.next", "mv.song.intro", "mv.song.chant"),
              ("mv.phase.next", "mv.song.intro", "mv.song.chant", "mv.praise.group", *common), activity=ActivityKind.SONG,
              items=(first, second)),
        Phase("close", PhaseKind.CLOSE, 120, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, ("mv.phase.close", "mv.wrapup", "mv.goodbye"),
              ("mv.phase.close", "mv.wrapup", "mv.goodbye", *common), items=(first, second)),
    )
    ladder = ("mv.reanchor.comeback", "mv.reanchor.hands", "mv.reanchor.teacher", "mv.handback")
    return GroupPlanContent(
        course_id, phases, moves, ladder, items, tuple(assets.values()), GroupPlanParams(), persona, guide, SEED_AGE, SEED_LEVEL,
        drafts=frozenset(assets))  # every text is a draft (CUR-D25)
