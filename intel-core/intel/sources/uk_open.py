"""United Kingdom: two official sources that need no Companies House key.

A free Companies House key is still the best single source, but it is not a hard
prerequisite. Contracts Finder publishes awarded suppliers and The Gazette
publishes insolvency notices; both are government publications, both are free and
neither needs registration. Together they let a UK check run today, and with a
Companies House key they become the corroboration that lifts it to PASS.

Both parsers are deliberately strict. A company that appears in a framework's
hundred-supplier list, or a subsidiary mentioned in a parent's insolvency notice,
is not attributed to the subject. The exact name is written into every quote.
"""
from __future__ import annotations

import html
import re
from typing import Any

from . import http
from .base import (
    CLAIM_CONTRACTS,
    CLAIM_EXISTS,
    CLAIM_INSOLVENCY,
    Hit,
    money,
    quote_fields,
)
from .eu import exact_name, name_tokens, same_name

CF_URL = "https://www.contractsfinder.service.gov.uk/api/rest/2/search_notices/json"
CF_SITE = "https://www.contractsfinder.service.gov.uk/Notice/"
GAZETTE_URL = "https://www.thegazette.co.uk/insolvency/notice/data.json"
CF_SOURCE = "Contracts Finder"
GAZETTE_SOURCE = "The Gazette (insolvency)"


def contracts_finder(name: str, *, client: Any = http.post_json,
                     limit: int = 5) -> list[Hit]:
    """Award notices where `awardedSupplier` names the subject as a supplier."""
    keyword = " ".join(name_tokens(name)) or name.strip()
    raw = client(CF_URL, {"searchCriteria": {"keyword": keyword}, "size": 50})
    notices = (raw or {}).get("noticeList") or []

    matched: list[tuple[str, dict[str, Any]]] = []
    for wrapper in notices:
        item = (wrapper or {}).get("item") or {}
        suppliers = [s.strip() for s in str(item.get("awardedSupplier") or "").split(",")]
        winner = next((s for s in suppliers if s and same_name(s, name)), "")
        if winner:
            matched.append((winner, item))

    hits: list[Hit] = []
    identity_added = False
    for winner, item in matched[:limit]:
        notice_id = str(item.get("id") or "")
        awarded = str(item.get("awardedDate") or "")[:10]
        hits.append(Hit(
            claim=CLAIM_CONTRACTS, source_name=CF_SOURCE,
            source_url=f"{CF_SITE}{notice_id}" if notice_id else CF_SITE,
            quote=quote_fields(
                ("notice id", item.get("noticeIdentifier")),
                ("awardedSupplier", winner),
                ("buyer", item.get("organisationName")),
                ("title", str(item.get("title") or "")[:160]),
                ("awardedValue", money(item.get("awardedValue"), "GBP")
                 if item.get("awardedValue") else None),
                ("awardedDate", awarded),
            ),
            reliability="A", credibility=1, language="en", kind="award",
        ))
        if not identity_added and exact_name(winner, name):
            identity_added = True
            hits.append(Hit(
                claim=CLAIM_EXISTS, source_name=CF_SOURCE,
                source_url=f"{CF_SITE}{notice_id}" if notice_id else CF_SITE,
                quote=quote_fields(
                    ("named as awarded supplier", winner),
                    ("checked entity", name),
                    ("buyer", item.get("organisationName")),
                    ("awardedDate", awarded),
                    ("notice id", item.get("noticeIdentifier")),
                ),
                reliability="A", credibility=2, language="en", kind="registry",
            ))
    return hits


_HIGHLIGHT = re.compile(r'<em class="highlight">(.*?)</em>', re.I | re.S)
_NAME_OF_COMPANY = re.compile(r"Name of Company:\s*(.*?)(?:[.<]|\Z)", re.I | re.S)


def company_names(content: str) -> list[str]:
    """Names the notice itself puts forward, not every word it mentions."""
    text = html.unescape(content or "")
    names = [re.sub(r"<[^>]+>", "", m.group(1)).strip()
             for m in _HIGHLIGHT.finditer(text)]
    named = _NAME_OF_COMPANY.search(text)
    if named:
        names.append(re.sub(r"<[^>]+>", "", named.group(1)).strip())
    return [n for n in names if n]


def gazette(name: str, *, client: Any = http.get_json, limit: int = 5) -> list[Hit]:
    """Insolvency notices naming the subject, or nothing.

    Absence of a notice is not published as "no insolvency": the feed indexes
    notices, not a negative register entry.
    """
    raw = client(GAZETTE_URL, params={
        "text": " ".join(name_tokens(name)) or name.strip(),
        "results-page-size": 25,
    })
    entries = (raw or {}).get("entry") or []
    if isinstance(entries, dict):
        entries = [entries]

    hits: list[Hit] = []
    for entry in entries:
        named = [candidate for candidate in company_names(str(entry.get("content") or ""))
                 if exact_name(candidate, name)]
        if not named:
            continue
        category = (entry.get("category") or {}).get("@term", "") if isinstance(
            entry.get("category"), dict) else ""
        url = str(entry.get("id") or "")
        hits.append(Hit(
            claim=CLAIM_INSOLVENCY, source_name=GAZETTE_SOURCE,
            source_url=url,
            quote=quote_fields(
                ("notice", entry.get("title")),
                ("category", category),
                ("named company", named[0]),
                ("published", str(entry.get("published") or "")[:10]),
            ),
            reliability="A", credibility=1, language="en", kind="adverse",
        ))
        if len(hits) >= limit:
            break
    return hits
