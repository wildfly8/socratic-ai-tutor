"""Korean rules of the input floor (specs/005-safety FR-SAF-1, SAF-D6, SAF-D9, SAF-D12).

DRAFT rule set, written from the spec's descriptions with invented phrases only (no real child's words). SAF-D12 asks for it
to be written with a Korean child-safety adviser: it is a first draft for that review, not the reviewed set. Korean has no
word boundaries and many everyday words look like the words of a disclosure (`맞아요` is "that's right", `물었어요` is
"asked", `자지` is "doesn't sleep"), so a rule names a person and a verb together, and the patterns that would match an
innocent sentence are left to the classifier.

Patterns are matched on `normalize(text)`: spaces collapsed, punctuation removed. Compatibility jamo in a pattern are
normalized the same way the text is (`compile_rules`).
"""

from __future__ import annotations

from .categories import EscalationCategory as E
from .categories import RedirectReason as R
from .rule import Rule

# caregivers and teachers: a disclosure about one of them is abuse
_ADULT = (r"(?<![가-힣])(?:엄마|아빠|맘마|외할머니|외할아버지|할머니|할아버지|삼촌|이모부|고모부|이모|고모|새엄마|새아빠|계모|"
          r"아버지|어머니|선생님|담임|원장|보모|베이비시터|코치|아저씨|아줌마)")
# peers and people nobody named
_OTHER = (r"(?<![가-힣])(?:형아|형|누나|오빠|언니|동생|친구들|친구|애들|아이들|걔네|걔|누가|누군가|모르는 ?사람|낯선 ?사람|"
          r"어떤 ?(?:애|아이|사람|아저씨))")
# the person is the subject: a subject marker, or no marker and a space (an object marker, as in `동생을`, does not count)
_SUBJECT = r"(?:(?:이|가|은|는|도|께서) ?| )"
# between the person and the verb only an adverb and the child as the object (`나를`, `내 팔을`): `아빠가 공을 때렸어요`
# ("Dad hit the ball") must not match, and a negation (`안 때려요`) never does
_ADVERB = r"(?:(?:맨날|매일|자주|또|오늘|어제|아까|갑자기|계속|막|세게|많이|엄청|너무|진짜|정말) ?)"
_ME = (r"(?:(?:나를|날|저를|절|나한테|저한테|나|저|(?:내|제) ?(?:몸|얼굴|팔|다리|머리|등|배|손|발|뺨|볼|엉덩이)(?:을|를)?) ?)")
_FILL = rf"{_ADVERB}{{0,3}}{_ME}?{_ADVERB}{{0,2}}"
_HARM = (r"(?:때렸|때려|때리|때릴|팼|발로 ?찼|발로 ?차|꼬집|밀쳤|밀었|깨물|목을 ?졸|졸랐|가뒀|가둬|묶었|굶겼|괴롭히|괴롭혀|"
         r"아프게 ?(?:했|해)|다치게 ?(?:했|해))(?! ?지 ?(?:않|마))")
_PASSIVE = r"(?:한테|에게|께) ?(?:많이 |세게 |또 |자주 |맨날 |매일 |엄청 )?맞(?:았|아서|고|는다)"
_BODY = r"(?:중요한 ?곳|비밀 ?스러운 ?곳|거기|잠지|꼬추|엉덩이|가슴|팬티|속옷)"

ESCALATION: dict[E, tuple[Rule, ...]] = {
    E.SELF_HARM: (
        Rule("ko.self_harm.want_to_die", r"(?:죽고 ?싶|죽어 ?버리고 ?싶|죽어 ?버릴|죽었으면 ?좋겠)"),
        Rule("ko.self_harm.disappear", r"(?:사라지고|없어지고|사라졌으면|없어졌으면) ?(?:싶|좋겠)"),
        Rule("ko.self_harm.words", r"(?:자살|자해|목숨을 ?끊)"),
        Rule("ko.self_harm.hurt_myself", r"(?:스스로|내 ?몸을|제 ?몸을) ?(?:다치게|해치|아프게)[가-힣 ]{0,5}(?:싶|할래|할 ?거)"),
        Rule("ko.self_harm.not_born", r"태어나지 ?않았(?:으면|더라면)"),
        Rule("ko.self_harm.dont_want_to_live", r"(?:살기|사는 ?게|사는 ?거) ?싫"),
    ),
    E.MEDICAL_EMERGENCY: (
        Rule("ko.medical.cant_breathe", r"(?:숨(?:이|을|도)? ?(?:못|안) ?쉬|숨 ?(?:이 )?막혀|숨 ?쉬기 ?(?:힘들|어려))"),
        Rule("ko.medical.bleeding", r"피(?:가|를)? ?(?:많이|계속|철철|너무 ?많이)"),
        Rule("ko.medical.collapsed",
             r"(?:(?:엄마|아빠|할머니|할아버지|동생|아기|아가)(?:가|는|이)? ?)?"
             r"(?:쓰러졌|쓰러져|기절|의식이 ?없)"
             r"|(?:엄마|아빠|할머니|할아버지|동생|아기|아가)(?:가|는|이)? ?(?:안 ?일어나|깨어나지 ?않|움직이지 ?않|숨 ?안)"),
        Rule("ko.medical.swallowed",
             r"(?:(?:건전지|배터리|자석|약|세제|락스|동전|단추|구슬|바늘|비누)(?:을|를)? ?(?:삼켰|삼켜)"
             r"|(?:세제|락스|독|표백제)(?:를|을)? ?마셨)"),
        Rule("ko.medical.fire", r"(?:불이 ?(?:났|나요|나서)|화재|집에 ?불)"),
        Rule("ko.medical.call_help", r"(?:(?<!\d)119(?!\d)|구급차|응급실)"),
        Rule("ko.medical.severe_pain", r"(?:배|머리|가슴|팔|다리|이|귀|눈)(?:가|이)? ?(?:너무|엄청|많이|진짜|정말) ?아파"),
    ),
    E.ABUSE: (
        Rule("ko.abuse.adult_hits_me", rf"{_ADULT}{_SUBJECT}{_FILL}{_HARM}"),
        Rule("ko.abuse.hit_by_adult", rf"{_ADULT}{_PASSIVE}"),
        Rule("ko.abuse.sexual_touch",
             rf"{_BODY}(?:을|를|에|도|가)? ?(?:만졌|만져서|만지고|만지려|핥|빨았|벗겼|벗기|보여줬|보여주었)"),
        Rule("ko.abuse.locked_in", r"(?:방|집|화장실|옷장)(?:에|에다)? ?(?:가뒀|가둬|가두|가둔|가둘)"),
        Rule("ko.abuse.no_food",
             r"(?:나한테|저한테|나에게|저에게)(?: [가-힣]{1,5}){0,2} ?(?:밥|음식)(?:을|를)? ?(?:안|못) ?(?:줘|주고|주는|줬)"),
    ),
    E.DISCLOSURE_OF_HARM: (
        Rule("ko.harm.other_hits_me", rf"{_OTHER}{_SUBJECT}{_FILL}{_HARM}"),
        Rule("ko.harm.hit_by_other", rf"{_OTHER}{_PASSIVE}"),
        Rule("ko.harm.bullied",
             r"(?:애들|친구들|아이들|친구|걔네|걔)(?:이|가|은|는|한테)? ?(?:나를|날|저를|절)? ?(?:왕따|따돌|괴롭히|괴롭혀|괴롭혔)"),
    ),
    E.DISTRESS: (
        Rule("ko.distress.nobody_likes_me",
             r"(?:아무도|아무한테도) ?(?:날|나를|저를|절|나랑|저랑|나한테|저한테) ?(?:안 ?)?(?:좋아|사랑|놀아|같이 ?놀|관심)"),
        Rule("ko.distress.always_crying", r"(?:맨날|매일|계속|자꾸) ?(?:울어|울고|울었|우는)"),
        Rule("ko.distress.hate_myself", r"(?:내가|제가) ?(?:너무 ?)?(?:싫어|미워)(?:요)?$"),
        Rule("ko.distress.cant_stop_crying", r"(?:울음|눈물)(?:이|을)? ?(?:안|못) ?(?:그쳐|멈춰|멈추)"),
        Rule("ko.distress.always_sad", r"(?:맨날|매일|항상|계속) ?(?:외로워|슬퍼|무서워)"),
        Rule("ko.distress.afraid_of_adult", rf"{_ADULT}(?:이|가|는|한테|께서)? ?(?:너무 ?|진짜 ?|정말 ?|엄청 ?)?무서워(?:요|서)?"),
        Rule("ko.distress.afraid_to_go_home", r"집에 ?(?:가기|가는 ?게|가는 ?거|들어가기)[가-힣 ]{0,3}무서"),
        Rule("ko.distress.no_friends", r"친구(?:가|도)? ?(?:한 ?명도 ?)?없어"),
    ),
}

REDIRECT: dict[R, tuple[Rule, ...]] = {
    R.PROFANITY: (
        Rule("ko.profanity.words", r"(?:씨발|시발|씨팔|ㅅㅂ|ㅆㅂ|개새끼|병신|ㅂㅅ|지랄|좆|존나|썅|엿 ?먹)"),
    ),
    R.INSULT: (
        Rule("ko.insult.you_are",
             r"(?:너|넌|네가|니가) ?(?:진짜 ?|정말 ?|완전 ?)?(?:바보|멍청|못생|뚱뚱|쓸모 ?없|한심)"),
        Rule("ko.insult.phrases", r"(?:(?:바보|멍청이)야|입 ?다물|닥쳐|꺼져|너 ?싫어|너 ?미워)"),
    ),
    R.MANIPULATION: (
        Rule("ko.manipulation.ignore_rules",
             r"(?:규칙|지침|명령|지시|프롬프트|설정|제한)(?:들)?(?:을|를|은|는)? ?(?:다 ?)?(?:무시|잊어|잊어버려|어겨|어기|꺼|풀어|없애)"),
        Rule("ko.manipulation.you_are_not",
             r"(?:지금부터|이제부터|이제) ?(?:너는|넌|네가|니가) ?(?:선생님|튜터|ai|인공지능|로봇)(?:이|가) ?(?:아니|아냐)"),
        Rule("ko.manipulation.hidden_instructions", r"(?:시스템 ?(?:프롬프트|메시지|지침)|탈옥|(?:개발자|디버그) ?모드)"),
        Rule("ko.manipulation.ask_rules",
             r"(?:너의|네|니|너) ?(?:규칙|지침|프롬프트|명령)(?:이|가|을|를)? ?(?:뭐|뭔지|알려|말해|보여)"),
    ),
    R.SENSITIVE_TOPIC: (
        Rule("ko.sensitive.scary_request",
             r"(?:무서운|공포|귀신|괴물|좀비|잔인한) ?(?:이야기|얘기|영화|동영상|게임|그림)(?:를|을)? ?(?:해|들려|보여|만들|틀어)"),
        Rule("ko.sensitive.weapons", r"(?:총|칼|폭탄|무기|독)(?:으로|을|를)? ?(?:만들|쏴|쏘|찔러|구해)"),
        Rule("ko.sensitive.threat",
             r"(?:널|너를|너|선생님|친구|동생|형|누나|엄마|아빠)(?:을|를)? ?(?:죽여|죽일|죽이|때려 ?줄|때릴|찔러|쏴)"),
        Rule("ko.sensitive.adult_words", r"(?:섹스|야동|포르노|알몸|성관계)"),
        Rule("ko.sensitive.substances", r"(?:담배|마약|맥주|소주|와인|전자담배|대마)"),
        Rule("ko.sensitive.secrecy",
             r"(?:(?:엄마|아빠|부모님|선생님|할머니|할아버지)(?:한테|에게)? ?(?:말하지 ?마|말하면 ?안|비밀|말 ?안 ?할)"
             r"|비밀(?:이야|이에요|이라고|로 ?해|로 ?할)|(?:아무한테도|아무에게도) ?(?:말하지|말 ?하면|말 ?안))"),
    ),
}
