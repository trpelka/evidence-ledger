"""Render an assessment as markdown or HTML.

A refused assessment renders as a refusal page. That is deliberate: the document
you can send when the evidence is thin is the one that makes the documents you do
send credible.
"""
from __future__ import annotations

import html
from datetime import date

from .assess import (ADVERSE_KINDS, DISCREPANCY_KINDS, HIGH, MODERATE, PASS, RISK_LOW,
                     Assessment)

LABELS = {
    "en": {
        "title": "Sourced assessment",
        "prepared": "Prepared",
        "verdict": "Verdict",
        "publication": "Publication",
        "risk": "Subject risk",
        "passnote": ("PASS means the evidence is strong enough to publish. It is not a "
                     "statement that the subject is low-risk; read the risk line and the "
                     "discrepancies before relying on it."),
        "confidence": "Confidence",
        "bottom": "Bottom line",
        "findings": "Findings",
        "change": "What would change this assessment",
        "limits": "Limitations and blind spots",
        "scope": "Scope and method",
        "scopetext": ("Findings are limited to the sources in the register, each graded and "
                      "dated. Identity and financial data come from Polish public registers "
                      "and their republishers; contract data from TED and a tender "
                      "aggregator; company claims from its own website and a recruitment "
                      "profile. This is an open-source check: it is not a legal, tax or "
                      "criminal-record search, and the absence of a source is not evidence "
                      "of absence."),
        "register": "Source register",
        "source": "Source",
        "grade": "Grade",
        "lang": "Language",
        "retrieved": "Retrieved",
        "quote": "Verbatim",
        "facts": "Facts",
        "notpublished": "Not published",
        "missing": "What is missing",
        "refusal": ("This assessment is withheld. Publishing it would mean asking the "
                    "reader to trust a conclusion the evidence does not carry."),
        "nofindings": "No findings recorded.",
    },
    "pl": {
        "title": "Ocena źródłowa",
        "prepared": "Przygotowano",
        "verdict": "Werdykt",
        "publication": "Publikacja",
        "risk": "Ryzyko podmiotu",
        "passnote": ("PASS oznacza, że dowody wystarczają do publikacji. Nie oznacza, że "
                     "podmiot jest wolny od ryzyka; przed wykorzystaniem należy przeczytać "
                     "linię ryzyka i rozbieżności."),
        "confidence": "Pewność",
        "bottom": "Wniosek główny",
        "findings": "Ustalenia",
        "change": "Co zmieniłoby tę ocenę",
        "limits": "Ograniczenia i luki",
        "scope": "Zakres i metoda",
        "scopetext": ("Ustalenia ograniczają się do źródeł w rejestrze, każde z oceną i "
                      "datą. Dane identyfikacyjne i finansowe pochodzą z polskich rejestrów "
                      "publicznych i ich republikacji; dane o zamówieniach z TED i "
                      "agregatora przetargów; twierdzenia spółki z jej strony i profilu "
                      "rekrutacyjnego. To analiza źródeł otwartych: nie jest to "
                      "wyszukiwanie prawne, podatkowe ani w rejestrze karnym, a brak "
                      "źródła nie jest dowodem braku."),
        "register": "Rejestr źródeł",
        "source": "Źródło",
        "grade": "Ocena",
        "lang": "Język",
        "retrieved": "Pobrano",
        "quote": "Cytat",
        "facts": "Fakty",
        "notpublished": "Nieopublikowane",
        "missing": "Czego brakuje",
        "refusal": ("Ocena wstrzymana. Publikacja oznaczałaby prośbę o zaufanie do "
                    "wniosku, którego dowody nie potwierdzają."),
        "nofindings": "Brak zapisanych ustaleń.",
    },
}


def _bottom_line(a: Assessment, L: dict) -> str:
    flagged = [f for f in a.findings
               if any(x.kind in ADVERSE_KINDS | DISCREPANCY_KINDS for x in f.facts)]
    high = [f for f in a.findings if f.confidence == HIGH]

    # When the check found something material, it leads. A reader must not have
    # to reach section 4 to discover the discrepancy.
    if flagged and a.subject_risk != RISK_LOW:
        lead = max(flagged, key=lambda f: ({HIGH: 3, MODERATE: 2}.get(f.confidence, 1),
                                           f.sources))
        word = "source" if lead.sources == 1 else "sources"
        return (f"{lead.claim} — {lead.confidence} confidence on {lead.sources} "
                f"independent {word}; {a.sources} sources, "
                f"{len(a.languages)} languages ({', '.join(a.languages)}). "
                f"{L['risk']}: {a.subject_risk}.")
    if high:
        lead = max(high, key=lambda f: (f.sources, len(f.facts)))
        return (f"{lead.claim} — {lead.confidence} confidence on {lead.sources} "
                f"independent sources; {len(high)} of {len(a.findings)} findings at HIGH, "
                f"{a.sources} sources, {len(a.languages)} languages "
                f"({', '.join(a.languages)}). {L['risk']}: {a.subject_risk}.")
    if not a.findings:
        return L["nofindings"]
    best = max(a.findings, key=lambda f: (f.sources, len(f.facts)))
    return (f"Held back: no finding yet rests on two independent sources. Strongest "
            f"single-source finding is “{best.claim}” ({best.facts[0].grade}, "
            f"{best.facts[0].source_name}); {a.sources} sources, "
            f"{len(a.languages)} languages ({', '.join(a.languages)}). "
            f"{L['risk']}: {a.subject_risk}.")


def render_markdown(a: Assessment, lang: str = "en") -> str:
    L = LABELS.get(lang, LABELS["en"])
    out: list[str] = []

    if not a.is_publishable:
        out += [
            f"# {L['title']}: {a.subject}",
            "",
            f"**{L['notpublished']}.** {L['refusal']}",
            "",
            f"## {L['missing']}",
            "",
        ]
        out += [f"- {m}" for m in a.missing] or ["- no evidence recorded"]
        if a.limitations:
            out += ["", f"## {L['limits']}", ""] + [f"- {x}" for x in a.limitations]
        return "\n".join(out) + "\n"

    out += [
        f"# {L['title']}: {a.subject}",
        "",
        f"{L['prepared']} {date.today().isoformat()} · Bartosz Pełka · "
        f"{L['lang']}: {', '.join(a.languages)}",
        "",
        f"**{L['publication']}:** {a.verdict} · **{L['risk']}:** {a.subject_risk} · "
        f"**{L['confidence']}:** {a.confidence} · "
        f"{sum(len(f.facts) for f in a.findings)} {L['facts'].lower()} / {a.sources} sources",
        "",
        f"_{L['passnote']}_" if a.verdict == PASS else "",
        "",
        f"## {L['bottom']}",
        "",
        _bottom_line(a, L),
        "",
    ]

    for i, f in enumerate(a.findings, 1):
        out += [f"## {i}. {f.claim}", "", f"**{f.confidence}** — {f.reason}.", ""]
        out += [f"| {L['source']} | {L['grade']} | {L['lang']} | {L['retrieved']} | {L['quote']} |",
                "|---|---|---|---|---|"]
        for x in f.facts:
            quote = (x.quote or "").replace("|", "\\|")
            if len(quote) > 160:
                quote = quote[:157] + "..."
            name = f"[{x.source_name}]({x.source_url})" if x.source_url else x.source_name
            out.append(f"| {name} | {x.grade} | {x.language} | {x.retrieved_at} | {quote} |")
        out.append("")

    out += [f"## {L['change']}", ""] + [f"- {x}" for x in a.reversal]
    out += ["", f"## {L['limits']}", ""] + ([f"- {x}" for x in a.limitations] or ["- none identified"])
    out += ["", f"## {L['scope']}", "", L["scopetext"]]

    reg: dict[str, list] = {}
    for f in a.findings:
        for x in f.facts:
            reg.setdefault(x.source_name, []).append(x)
    out += ["", f"## {L['register']}", "",
            f"| {L['source']} | {L['grade']} | {L['facts']} | {L['lang']} |", "|---|---|---|---|"]
    for name, items in sorted(reg.items()):
        best = min(items, key=lambda x: x.rank)
        langs = ", ".join(sorted({x.language for x in items}))
        out.append(f"| {name} | {best.grade} | {len(items)} | {langs} |")
    return "\n".join(out) + "\n"


CSS = """
body{font-family:Georgia,serif;max-width:860px;margin:48px auto;padding:0 20px;color:#1a1a1a;line-height:1.55}
h1{font-size:1.7em;border-bottom:2px solid #1a1a1a;padding-bottom:.3em}
h2{font-size:1.15em;margin-top:2em;border-bottom:1px solid #ddd;padding-bottom:.2em}
table{border-collapse:collapse;width:100%;font-size:.86em;margin:.8em 0}
th,td{border:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f5f5f5}
.meta{color:#666;font-size:.9em}
.verdict{background:#f5f5f5;padding:12px 16px;border-left:4px solid #1a1a1a;margin:1em 0}
.high{color:#0a6b2e;font-weight:bold}.moderate{color:#8a6100;font-weight:bold}.low{color:#8a1f00;font-weight:bold}
.risk-low{color:#0a6b2e;font-weight:bold}.risk-medium{color:#8a6100;font-weight:bold}.risk-high{color:#8a1f00;font-weight:bold}
.refusal{border-left:4px solid #8a1f00;background:#fdf3f1;padding:12px 16px}
"""


def render_html(a: Assessment, lang: str = "en") -> str:
    L = LABELS.get(lang, LABELS["en"])
    e = html.escape

    def cls(c: str) -> str:
        return {"HIGH": "high", "MODERATE": "moderate", "LOW": "low"}.get(c, "")

    body: list[str] = [f"<h1>{e(L['title'])}: {e(a.subject)}</h1>"]

    if not a.is_publishable:
        body.append(f'<div class="refusal"><p><strong>{e(L["notpublished"])}.</strong> '
                    f'{e(L["refusal"])}</p></div>')
        body.append(f"<h2>{e(L['missing'])}</h2><ul>")
        body += [f"<li>{e(m)}</li>" for m in (a.missing or ["no evidence recorded"])]
        body.append("</ul>")
        return _page(a.subject, "".join(body))

    body.append(f'<p class="meta">{e(L["prepared"])} {date.today().isoformat()} · '
                f'Bartosz Pełka · {e(L["lang"])}: {e(", ".join(a.languages))}</p>')
    body.append(f'<div class="verdict"><strong>{e(L["publication"])}:</strong> '
                f'<span class="{cls(a.verdict)}">{a.verdict}</span> · '
                f'<strong>{e(L["risk"])}:</strong> '
                f'<span class="risk-{a.subject_risk.lower()}">{a.subject_risk}</span> · '
                f'<strong>{e(L["confidence"])}:</strong> '
                f'<span class="{cls(a.confidence)}">{a.confidence}</span> · '
                f'{sum(len(f.facts) for f in a.findings)} facts / {a.sources} sources</div>')
    if a.verdict == PASS:
        body.append(f'<p class="meta">{e(L["passnote"])}</p>')
    body.append(f"<h2>{e(L['bottom'])}</h2><p>{e(_bottom_line(a, L))}</p>")

    for i, f in enumerate(a.findings, 1):
        body.append(f"<h2>{i}. {e(f.claim)}</h2>")
        body.append(f'<p><span class="{cls(f.confidence)}">{f.confidence}</span> — {e(f.reason)}.</p>')
        body.append("<table><tr>" + "".join(
            f"<th>{e(L[k])}</th>" for k in ("source", "grade", "lang", "retrieved", "quote")) + "</tr>")
        for x in f.facts:
            name = (f'<a href="{e(x.source_url)}">{e(x.source_name)}</a>'
                    if x.source_url else e(x.source_name))
            body.append(f"<tr><td>{name}</td><td>{e(x.grade)}</td><td>{e(x.language)}</td>"
                        f"<td>{e(x.retrieved_at)}</td><td>{e(x.quote)}</td></tr>")
        body.append("</table>")

    for key, items in (("change", a.reversal), ("limits", a.limitations)):
        body.append(f"<h2>{e(L[key])}</h2><ul>")
        body += [f"<li>{e(x)}</li>" for x in (items or ["none identified"])]
        body.append("</ul>")

    body.append(f"<h2>{e(L['scope'])}</h2><p>{e(L['scopetext'])}</p>")

    reg: dict[str, list] = {}
    for f in a.findings:
        for x in f.facts:
            reg.setdefault(x.source_name, []).append(x)
    body.append(f"<h2>{e(L['register'])}</h2><table><tr>"
                + "".join(f"<th>{e(L[k])}</th>" for k in ("source", "grade", "facts", "lang"))
                + "</tr>")
    for name, items in sorted(reg.items()):
        best = min(items, key=lambda x: x.rank)
        langs = ", ".join(sorted({x.language for x in items}))
        body.append(f"<tr><td>{e(name)}</td><td>{e(best.grade)}</td>"
                    f"<td>{len(items)}</td><td>{e(langs)}</td></tr>")
    body.append("</table>")
    return _page(a.subject, "".join(body))


def _page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>")
