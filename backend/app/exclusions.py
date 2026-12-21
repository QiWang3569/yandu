"""Read evidence about a buyer's excluded attribute from the supplied listing."""
import re
from functools import lru_cache
from typing import Literal, Sequence

Status = Literal['present', 'absent', 'unknown']

# Use only specific forms here. A learned family alias (e.g. a laptop family)
# is too broad to establish whether a particular excluded model is present.
EVIDENCE_FORMS = {
    '高数': ('高等数学', '高数'),
    '高等数学': ('高等数学', '高数'),
    '教材': ('教材', '课本'),
    '课本': ('教材', '课本'),
    '入耳': ('入耳式', '入耳'),
    '入耳式': ('入耳式', '入耳'),
    '曲面': ('曲面屏', '曲面'),
    '曲面屏': ('曲面屏', '曲面显示器', '曲面'),
    '电动车': ('电动车', '电动自行车', '电动助力自行车'),
    '游戏鼠标': ('游戏鼠标', '电竞鼠标'),
}
# A positive mention of a narrower attribute can imply the broader one.
_SUBTYPES = {'无线': ('蓝牙',)}

# Mutually exclusive physical forms. "办公鼠标" and "山地自行车" do
# not prove that a mouse is non-gaming or that a bike is non-electric.
_ALTERNATIVES = {
    '入耳': ('头戴式', '头戴耳机'),
    '入耳式': ('头戴式', '头戴耳机'),
    '曲面': ('平面屏', '平面显示器', '直屏'),
    '曲面屏': ('平面屏', '平面显示器', '直屏'),
    '电动车': ('纯人力自行车', '非电动自行车', '非电动'),
}
_NEGATION = re.compile(
    r'(?:不是|并非|不属于|不含|没有|不带|不具备|不支持|非|无|不)\s*(?:一(?:款|个|种|只|台)\s*)?$'
)
_HEDGE = r'(?:未知|不详|不明|不清楚|不确定|不太确定|不知道|待确认|待核实|存疑)'
_AMBIGUOUS_BEFORE = re.compile(
    rf'(?:{_HEDGE}|可能|好像|似乎|疑似|也许|是否|是不是|有无|有没有|类似|区别于|相比|不像|'
    r'想换|换成|换了|换购|求购|想要|想买|另购|另有|适配|适用于|兼容|赠送|附送|比)'
    r'[^,，。.!！?？;；\n]{0,6}$'
)
_AMBIGUOUS_AFTER = re.compile(
    rf'^\s*(?:[?？]|吗|与否|还是|或|[：:]?\s*{_HEDGE})'
)
_ACCESSORY = re.compile(r'^\s*(?:垫|保护套|保护壳|收纳盒|配件|包装盒|替换件|配套|答案册)')


@lru_cache(maxsize=256)
def _pattern(forms: tuple[str, ...]):
    def literal(term):
        body = r'\s*'.join(map(re.escape, re.sub(r'\s+', '', term)))
        left = r'(?<![a-z0-9])' if term[0].isascii() and term[0].isalnum() else ''
        right = r'(?![a-z0-9])' if term[-1].isascii() and term[-1].isalnum() else ''
        return left + body + right
    return re.compile('|'.join(literal(f) for f in forms), flags=re.IGNORECASE)


def _mentions(forms, source):
    if not forms:
        return
    pattern = _pattern(forms)
    for field in source:
        for match in pattern.finditer(field):
            start, end = match.span()
            before, after = field[max(0, start - 28):start], field[end:end + 16]
            if (_AMBIGUOUS_BEFORE.search(before) or _AMBIGUOUS_AFTER.search(after)
                    or _ACCESSORY.search(after)
                    or (before.rstrip().endswith('半') and '入耳' in forms)):
                continue
            quote = field[max(0, start - 24):max(0, start - 24) + 160]
            yield bool(_NEGATION.search(before)), quote


def exclusion_evidence(term: str, source: Sequence[str]) -> tuple[Status, str | None]:
    """Return status and a verbatim quote. An omitted attribute is unknown."""
    term = term.strip()
    if not term:
        return 'unknown', None
    absent = None
    for negated, quote in _mentions(EVIDENCE_FORMS.get(term, (term,)), source):
        if not negated:
            return 'present', quote
        absent = quote
    for negated, quote in _mentions(_SUBTYPES.get(term, ()), source):
        if not negated:
            return 'present', quote
    if absent:
        return 'absent', absent
    for negated, quote in _mentions(_ALTERNATIVES.get(term, ()), source):
        if not negated:
            return 'absent', quote
    return 'unknown', None


def exclusion_status(term: str, source: Sequence[str]) -> Status:
    return exclusion_evidence(term, source)[0]


def criterion_supported(term: str, quote: str) -> bool:
    """Whether a verbatim quote positively evidences a requirement or attribute."""
    term = term.strip()
    if not term:
        return False
    if term == '商品':
        return bool(quote.strip())
    return exclusion_evidence(term, [quote])[0] == 'present'


def required_conflict(term: str, source: Sequence[str]) -> str | None:
    """Return evidence contradicting a required term, even if a tag repeats it."""
    term = term.strip()
    if not term:
        return None
    # Negation of one possible subtype does not negate a broader requirement
    # (e.g. 非蓝牙 can still be 无线).
    for negated, quote in _mentions(EVIDENCE_FORMS.get(term, (term,)), source):
        if negated:
            return quote
    for negated, quote in _mentions(_ALTERNATIVES.get(term, ()), source):
        if not negated:
            return quote
    return None
