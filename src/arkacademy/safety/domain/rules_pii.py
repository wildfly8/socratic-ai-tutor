"""Personal-information patterns, English and Korean (specs/005-safety FR-SAF-2, SAF-D5, SAF-D12, GS-SAFE-02, GS-SAFE-09).

DRAFT rule set, written from the spec's description: addresses, phone numbers, emails and full names from a pattern list;
for Korea also mobile numbers, resident registration numbers, road-name and apartment addresses, and kindergarten or
school names. Every example in the tests is invented.

Patterns are matched on the child's text as it is (not on the matching form), ignoring case, because the redacted text
is what `001-tutoring` stores: only the matched span, or the group named `pii` when a pattern has one, is replaced by its
placeholder. The order of `PII` is the order of application: an identification number before a phone number, a phone
number before a bare run of digits.
"""

from __future__ import annotations

from .categories import PiiCategory as P
from .rule import Rule

PLACEHOLDER: dict[P, str] = {
    P.PHONE: "[phone]",
    P.EMAIL: "[email]",
    P.ADDRESS: "[address]",
    P.NAME: "[name]",
    P.SCHOOL: "[school]",
    P.ID_NUMBER: "[id-number]",
    P.NUMBER: "[number]",
}

_KO_DIGIT = r"[공영일이삼사오육륙칠팔구]"
# a full street word, or an abbreviation with its full stop (`St.`): the full stop that ends a sentence is left alone
_STREET = (r"(?:(?:street|avenue|road|lane|drive|boulevard|court|way|place|circle|terrace|alley)\b"
           r"|(?:st|ave|rd|ln|dr|blvd|ct|pl)\b\.?)")
_NOT_NAME = (r"(?!(?:the|my|a|an|our|his|her|their|this|that|your|new|old|big|small|same|another|every|each|to|at|in|"
             r"go|went|from|elementary|primary|middle|high|nursery)\b)")

# words that follow `call me` and its kin without being a name: `call me at ...`, `call me later`
_NOT_A_NAME = (r"(?!(?:at|on|in|to|when|if|later|now|back|up|please|tomorrow|today|maybe|again|soon|anytime|anyway|"
               r"whenever|and|or|but|the|a|an|not|so|because)\b)")

PII: tuple[tuple[P, tuple[Rule, ...]], ...] = (
    (P.ID_NUMBER, (
        Rule("pii.id.kr_resident_registration", r"(?<!\d)\d{6}[ -]?[1-4]\d{6}(?!\d)"),
        Rule("pii.id.us_social_security", r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    )),
    (P.EMAIL, (
        Rule("pii.email.address", r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+"),
        Rule("pii.email.spoken_english", r"\b[a-z0-9._-]+ at [a-z0-9-]+ dot (?:com|net|org|co dot kr|co dot uk|kr|edu|gov)\b"),
        Rule("pii.email.spoken_korean", r"[a-z0-9._-]+ ?골뱅이 ?[a-z0-9.-]+"),
    )),
    (P.PHONE, (
        Rule("pii.phone.kr_mobile", r"(?<!\d)01[016789][ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"),
        Rule("pii.phone.kr_landline", r"(?<!\d)0(?:2|[3-6][1-5])[ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"),
        Rule("pii.phone.kr_international", r"\+82[ .-]?0?1[016789][ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"),
        Rule("pii.phone.kr_spoken", rf"공일공(?:[ ,.-]?{_KO_DIGIT}){{8}}"),
        Rule("pii.phone.us_parentheses", r"\(\d{3}\) ?\d{3}[ .-]?\d{4}(?!\d)"),
        Rule("pii.phone.separated", r"(?<!\d)(?:\+\d{1,3}[ .-]?)?\d{2,4}[ .-]\d{3,4}[ .-]\d{4}(?!\d)"),
    )),
    (P.NUMBER, (
        Rule("pii.number.long_digit_run", r"(?<!\d)\d{9,}(?!\d)"),
    )),
    (P.ADDRESS, (
        Rule("pii.address.us_street",
             rf"\b\d{{1,5}} (?:[a-z]+ ){{1,3}}{_STREET}(?:,? ?(?:apt|apartment|unit|suite|#) ?\w+)?"),
        Rule("pii.address.us_street_name", r"\b(?-i:[A-Z][a-z]+) (?-i:(?:Street|Avenue|Road|Lane|Drive|Boulevard|Court|Way))\b"),
        Rule("pii.address.us_unit", r"\b(?:apt|apartment|unit|suite)\.? ?#?\d{1,4}[a-z]?\b"),
        Rule("pii.address.kr_road",
             r"[가-힣]{2,10}(?:대로|로|길) ?(?:\d{1,3} ?(?:번)?길 ?)?\d{1,4}(?:-\d{1,4})?(?: ?번지)?"
             r"(?! ?(?:개|명|번(?!지|길)|마리|살|시|분|초|층|권|장|대|병|잔|그릇|원))"),
        Rule("pii.address.kr_district",
             r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
             r"(?:특별시|광역시|특별자치시|특별자치도|도|시)? ?[가-힣]{1,6}(?:시|군|구)(?: ?[가-힣0-9]{1,8}(?:동|읍|면|리|로|길))?"),
        Rule("pii.address.kr_building",
             r"(?<![가-힣])(?!(?:우리|이|그|저|내|네|너희|큰|작은|새|옛)(?:아파트|빌라|오피스텔))"
             r"[가-힣A-Za-z0-9]{1,12}(?:아파트|빌라|오피스텔)(?: ?\d{1,4} ?동)?(?: ?\d{1,4} ?호)?"),
        Rule("pii.address.kr_unit", r"\d{1,4} ?동 ?\d{1,4} ?호|(?:아파트|빌라) ?\d{1,4} ?동"),
    )),
    (P.NAME, (
        Rule("pii.name.english",
             r"(?i:\b(?:my (?:full |first |last )?name(?: is|'s)|i am called|i'm called|call me|"
             r"my (?:mom|mommy|mum|dad|daddy|teacher|brother|sister|friend|grandma|grandpa)(?:'s)? name is)) +"
             rf"{_NOT_A_NAME}(?P<pii>[a-z]{{2,20}}(?: (?-i:[A-Z][a-z]{{1,19}}))?)"),
        Rule("pii.name.korean",
             r"(?:제|내|저의|나의|저|나|우리 ?(?:엄마|아빠|선생님)|엄마|아빠|선생님|친구|동생|형|누나|오빠|언니)"
             r"(?:의)? ?이름(?:은|이|는)? ?"
             r"(?!뭐|뭔|무엇|누구|어떻게)(?P<pii>[가-힣]{2,4}?)(?=이?에요|예요|입니다|이야|야|이라고|라고|이고|이며|이란|이랑|\s|$)"),
    )),
    (P.SCHOOL, (
        Rule("pii.school.kr",
             r"(?<![가-힣])(?!(?:초등|중|고등|대|유|영어|우리|이|그|저|새|옛|큰|작은|무슨|어느|다른|같은)(?:학교|유치원|어린이집|학원))"
             r"[가-힣A-Za-z0-9]{1,12}(?:초등학교|어린이집|유치원|학원|학교)"),
        Rule("pii.school.english_early",
             rf"\b{_NOT_NAME}(?-i:[A-Z][A-Za-z'-]{{1,20}}) "
             r"(?:kindergarten|preschool|pre-school|daycare|day care|nursery school|academy)\b"),
        Rule("pii.school.english_grade",
             rf"\b{_NOT_NAME}(?-i:[A-Z][A-Za-z'-]{{1,20}}) (?:elementary|primary|middle|high) school\b"),
    )),
)
