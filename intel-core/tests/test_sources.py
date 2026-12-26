"""Offline tests for the source adapters.

Every parser is a pure function over a response captured from the live API, so
the mapping is tested without the network and without trusting a mock that was
written to match the code. The payloads below are trimmed from real answers, and
the identifiers are real companies.
"""
import pytest

from intel.assess import PASS, assess
from intel.ledger import Ledger
from intel.sources import ADAPTERS, collect, to_facts
from intel.sources import czech, denmark, finland, france, norway, poland, uk
from intel.sources.base import (
    CLAIM_BANK_ACCOUNTS,
    CLAIM_CAPITAL,
    CLAIM_CONTRACTS,
    CLAIM_DISSOLVED,
    CLAIM_EMPLOYEES,
    CLAIM_EXISTS,
    CLAIM_INSOLVENCY,
    CLAIM_LEGAL_FORM,
    CLAIM_NO_BANKRUPTCY,
    CLAIM_OFFICE,
    CLAIM_PROFIT,
    CLAIM_REPRESENTATION,
    CLAIM_REVENUE,
    CLAIM_VAT_REGISTERED,
    CLAIM_VAT_UNCONFIRMED,
    SourceError,
)
from intel.sources.eu import name_tokens, same_name, unrelated_names, vies


# --------------------------------------------------------------------- Poland

KRS_SAMPLE = {
    "odpis": {
        "naglowekA": {
            "numerKRS": "0000000001",
            "dataRejestracjiWKRS": "09.02.2021",
            "stanZDnia": "10.07.2026",
            "dataOstatniegoWpisu": "10.07.2026",
        },
        "dane": {
            "dzial1": {
                "danePodmiotu": {
                    "nazwa": "SAMPLE TRANSLATIONS SP. Z O.O.",
                    "formaPrawna": "SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ",
                    "identyfikatory": {"regon": "00000000001", "nip": "0000000001"},
                },
                "siedzibaIAdres": {"adres": {
                    "ulica": "UL. 1 MAJA", "nrDomu": "9", "miejscowosc": "KATOWICE",
                    "kodPocztowy": "40-224", "poczta": "KATOWICE", "kraj": "POLSKA"}},
                "kapital": {"wysokoscKapitaluZakladowego": {
                    "wartosc": "5000,00", "waluta": "PLN"}},
                "wspolnicySpzoo": [
                    {"nazwisko": {"nazwiskoICzlon": "W***********"},
                     "imiona": {"imie": "J**"},
                     "posiadaneUdzialy": "70 UDZIAŁÓW O ŁĄCZNEJ WARTOŚCI 3.500,00 PLN"},
                    {"nazwisko": {"nazwiskoICzlon": "G*******"},
                     "imiona": {"imie": "M****"},
                     "posiadaneUdzialy": "30 UDZIAŁÓW O ŁĄCZNEJ WARTOŚCI 1.500,00 PLN"},
                ],
            },
            "dzial2": {"reprezentacja": {
                "nazwaOrganu": "ZARZĄD",
                "sposobReprezentacji": (
                    "DO SKŁADANIA OŚWIADCZEŃ W IMIENIU SPÓŁKI JEST UPOWAŻNIONY "
                    "KAŻDY Z CZŁONKÓW ZARZĄDU SAMODZIELNIE."),
                "sklad": [
                    {"nazwisko": {"nazwiskoICzlon": "W***********"},
                     "imiona": {"imie": "J**"}, "funkcjaWOrganie": "PREZES ZARZĄDU"},
                    {"nazwisko": {"nazwiskoICzlon": "G*******"},
                     "imiona": {"imie": "M****"}, "funkcjaWOrganie": "CZŁONEK ZARZĄDU"},
                ],
            }},
            "dzial4": {},
        },
    }
}

VAT_SAMPLE = {"result": {
    "subject": {
        "name": "SAMPLE TRANSLATIONS SP. Z O.O.",
        "nip": "0000000001",
        "statusVat": "Czynny",
        "registrationLegalDate": "2022-02-01",
        "accountNumbers": [{"currency": "PLN"}, {"currency": "PLN"}, {"currency": "PLN"}],
    },
    "requestDateTime": "2026-11-16T15:00:00",
}}

VIES_SAMPLE = {
    "isValid": True, "requestDate": "2026-11-16T15:28:15.889Z",
    "vatNumber": "0000000001", "countryCode": "PL",
    "name": "SAMPLE TRANSLATIONS SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ",
    "address": "1 MAJA 9\n40-224 KATOWICE",
}

TED_SAMPLE = {"notices": [
    {
        "publication-number": "570998-2025",
        "notice-type": "can-standard",
        "winner-name": {"pol": ["Sample Translations Sp. z o. o."]},
        "winner-country": ["POL"],
        "buyer-name": {"pol": ["35 WOJSKOWY ODDZIAŁ GOSPODARCZY"]},
        "notice-title": {"eng": "Poland – Translation services"},
        "total-value": 1784160,
        "total-value-cur": ["PLN"],
        "result-value-notice": "1784160",
        "publication-date": "2025-09-02+02:00",
    },
    {
        "publication-number": "111111-2025",
        "winner-name": {"eng": ["Sample Translations Kft."]},
        "winner-country": ["HUN"],
        "buyer-name": {"eng": ["Some Hungarian buyer"]},
        "total-value": 900000,
        "total-value-cur": ["HUF"],
        "publication-date": "2025-05-01+02:00",
    },
    {
        "publication-number": "222222-2024",
        "winner-name": {"eng": ["Unrelated Vendor Ltd"]},
        "winner-country": ["POL"],
        "buyer-name": {"eng": ["Another buyer"]},
        "total-value": 500000,
        "total-value-cur": ["PLN"],
        "publication-date": "2024-01-01+01:00",
    },
]}


def test_poland_reads_the_court_register():
    name, nip, hits = poland.parse_krs("0000000001", KRS_SAMPLE)
    assert name == "SAMPLE TRANSLATIONS SP. Z O.O."
    assert nip == "0000000001"
    claims = {h.claim for h in hits}
    assert CLAIM_EXISTS in claims and CLAIM_CAPITAL in claims
    exists = next(h for h in hits if h.claim == CLAIM_EXISTS)
    assert "09.02.2021" in exists.quote
    assert exists.reliability == "A" and exists.credibility == 1
    assert exists.language == "pl"
    capital = next(h for h in hits if h.claim == CLAIM_CAPITAL)
    assert "5000,00" in capital.quote and "PLN" in capital.quote


def test_poland_does_not_invent_no_insolvency_from_an_empty_section():
    _, _, hits = poland.parse_krs("0000000001", KRS_SAMPLE)
    assert CLAIM_INSOLVENCY not in {h.claim for h in hits}


def test_poland_insolvency_section_is_adverse_evidence():
    raw = {"odpis": {**KRS_SAMPLE["odpis"], "dane": {
        **KRS_SAMPLE["odpis"]["dane"],
        "dzial4": {"informacjaOStatusiePostepowania": "UPADŁOŚĆ"}}}}
    _, _, hits = poland.parse_krs("0000000001", raw)
    insolvent = [h for h in hits if h.claim == CLAIM_INSOLVENCY]
    assert insolvent and insolvent[0].kind == "adverse"


def test_poland_vat_active_records_accounts():
    hits = poland.parse_vat(VAT_SAMPLE, "0000000001")
    claims = {h.claim for h in hits}
    assert CLAIM_BANK_ACCOUNTS in claims
    accounts = next(h for h in hits if h.claim == CLAIM_BANK_ACCOUNTS)
    assert "3" in accounts.quote


def test_poland_whitelist_name_corroborates_identity():
    hits = poland.parse_vat(VAT_SAMPLE, "0000000001",
                            subject_name="SAMPLE TRANSLATIONS SP. Z O.O.")
    assert CLAIM_EXISTS in {h.claim for h in hits}


def test_poland_whitelist_name_of_another_company_is_adverse():
    raw = {"result": {"subject": {**VAT_SAMPLE["result"]["subject"],
                                  "name": "ALFA BETA SP. Z O.O."},
                      "requestDateTime": "2026-11-16T10:00:00"}}
    hits = poland.parse_vat(raw, "0000000001", subject_name="SAMPLE TRANSLATIONS SP. Z O.O.")
    assert any(h.kind == "adverse" for h in hits)


def test_poland_vat_not_active_is_an_adverse_fact_not_a_silent_zero():
    raw = {"result": {"subject": {"name": "X", "statusVat": "Niezarejestrowany"},
                      "requestDateTime": "2026-11-16T10:00:00"}}
    hits = poland.parse_vat(raw, "1111111111")
    assert [h.kind for h in hits] == ["adverse"]


def test_poland_collect_reports_a_failed_tax_check_without_failing_the_run():
    def client(url, params=None, **_):
        if "api-krs" in url:
            return KRS_SAMPLE
        raise SourceError("HTTP 503")

    result = poland.collect("0000000001", client=client)
    assert result.subject == "SAMPLE TRANSLATIONS SP. Z O.O. (KRS 0000000001)"
    assert result.vat == "PL0000000001"
    assert any("VAT whitelist" in e for e in result.errors)
    assert result.hits


# --------------------------------------------------------------------- Norway

NO_ENTITY = {
    "navn": "EQUINOR ASA", "organisasjonsnummer": "923609016",
    "organisasjonsform": {"kode": "ASA", "beskrivelse": "Allmennaksjeselskap"},
    "stiftelsesdato": "1972-09-18", "registreringsdatoEnhetsregisteret": "1995-03-12",
    "konkurs": False, "antallAnsatte": 21182, "hjemmeside": "www.equinor.com",
    "registrertIMvaregisteret": True,
    "forretningsadresse": {"adresse": ["Forusbeen 50"], "postnummer": "4035",
                           "poststed": "STAVANGER", "kommune": "STAVANGER"},
    "kapital": {"antallAksjer": 2390749040, "belop": 5976872600,
                "valuta": "NOK", "type": "Aksjekapital", "innfortDato": "2026-07-02"},
}

NO_ACCOUNTS = [
    {"regnskapsperiode": {"fraDato": "2022-01-01", "tilDato": "2022-12-31"},
     "valuta": "USD", "resultatregnskapResultat": {"aarsresultat": 1},
     "eiendeler": {"sumEiendeler": 1}},
    {"regnskapsperiode": {"fraDato": "2023-01-01", "tilDato": "2023-12-31"},
     "valuta": "USD",
     "resultatregnskapResultat": {"driftsresultat": 500, "aarsresultat": 11904000000},
     "eiendeler": {"sumEiendeler": 143580000000},
     "egenkapitalGjeld": {"egenkapital": {"sumEgenkapital": 48500000000}}},
]


def test_norway_reads_entity_and_takes_the_latest_accounts():
    name, hits = norway.parse_entity("923609016", NO_ENTITY)
    assert name == "EQUINOR ASA"
    claims = {h.claim for h in hits}
    assert CLAIM_NO_BANKRUPTCY in claims
    assert "Forusbeen 50" in next(h for h in hits if h.claim == CLAIM_OFFICE).quote

    accounts = norway.parse_accounts("923609016", NO_ACCOUNTS)
    result_quote = next(h for h in accounts if h.claim == CLAIM_PROFIT).quote
    assert "2023-12-31" in result_quote
    assert "11,904,000,000 USD" in result_quote


def test_norway_reports_bankruptcy_as_adverse():
    _, hits = norway.parse_entity("923609016", {**NO_ENTITY, "konkurs": True})
    hit = next(h for h in hits if h.claim == CLAIM_NO_BANKRUPTCY)
    assert hit.kind == "adverse"


# -------------------------------------------------------------------- Denmark

DK_NOVO = {
    "vat": 24256790, "name": "NOVO NORDISK A/S", "address": "Novo Alle 1",
    "zipcode": "2880", "city": "Bagsværd", "startdate": "28/11 - 1931",
    "enddate": None, "employees": 27151, "industrycode": 212000,
    "industrydesc": "Fremstilling af farmaceutiske præparater",
    "companydesc": "Aktieselskab", "creditbankrupt": False,
    "owners": [], "protected": False,
}


def test_denmark_is_graded_as_a_republisher_not_an_authority():
    name, hits = denmark.parse_cvr("24256790", DK_NOVO)
    assert name == "NOVO NORDISK A/S"
    assert all(h.reliability == "B" for h in hits)
    assert all(h.credibility >= 2 for h in hits)
    assert "republisher" in hits[0].source_name


def test_denmark_dissolved_company_is_adverse():
    _, hits = denmark.parse_cvr("24256790", {**DK_NOVO, "enddate": "01/01 - 2024"})
    dissolved = [h for h in hits if h.claim == CLAIM_DISSOLVED]
    assert dissolved and dissolved[0].kind == "adverse"


# --------------------------------------------------------------------- France

FR_DANONE = {"results": [{
    "siren": "552032534", "nom_complet": "DANONE", "nom_raison_sociale": "DANONE",
    "date_creation": "1899-01-01", "etat_administratif": "A",
    "nature_juridique": "5710", "categorie_entreprise": "GE",
    "tranche_effectif_salarie": "42",
    "activite_principale": "70.10Z",
    "siege": {"siret": "55203253400017", "adresse": "17 BOULEVARD MALESHERBES",
              "code_postal": "75008", "libelle_commune": "PARIS"},
    "dirigeants": [{"nom": "BERNARD", "prenoms": "ANTOINE",
                    "qualite": "Directeur Général", "type_dirigeant": "personne physique"}],
    "finances": {"2025": {"ca": 27376000000, "resultat_net": 2100000000}},
}]}


def test_france_derives_the_vat_number_from_the_siren():
    # published check-digit rule: key = (12 + 3 * (SIREN mod 97)) mod 97.
    # The French register publishes the same number for this SIREN.
    assert france.vat_from_siren("552032534") == "FR27552032534"
    assert france.vat_from_siren("424761419") == "FR22424761419"


def test_france_prefers_the_published_vat_number_over_the_derived_one():
    raw = {"results": [{**FR_DANONE["results"][0], "tva": ["FR99552032534"]}]}
    result = france.collect("552032534", client=lambda *a, **k: raw)
    assert result.vat == "FR99552032534"


def test_france_reads_directors_finances_and_manager_band():
    name, hits = france.parse_search("552032534", FR_DANONE)
    assert name == "DANONE"
    claims = {h.claim for h in hits}
    assert {CLAIM_REVENUE, CLAIM_REPRESENTATION,
            CLAIM_EMPLOYEES} <= claims
    revenue = next(h for h in hits if h.claim == CLAIM_REVENUE)
    assert "27,376,000,000 EUR" in revenue.quote


def test_france_closed_company_is_adverse():
    raw = {"results": [{**FR_DANONE["results"][0], "etat_administratif": "C"}]}
    _, hits = france.parse_search("552032534", raw)
    assert next(h for h in hits if h.claim == CLAIM_DISSOLVED).kind == "adverse"


# -------------------------------------------------------------------- Finland

FI_KESKO = {"companies": [{
    "businessId": {"value": "0109862-8"},
    "euId": "FI01098628",
    "names": [
        {"name": "Kesko Oyj", "type": "1", "registrationDate": "1998-04-30"},
        {"name": "Kesko Oy", "type": "1", "registrationDate": "1960-04-29",
         "endDate": "1998-04-29"},
    ],
    "companyForms": [{"type": "17", "descriptions": [
        {"languageCode": "1", "description": "Julkinen osakeyhtiö"},
        {"languageCode": "3", "description": "Public limited company"}],
        "registrationDate": "1998-04-30"}],
    "addresses": [{"type": 1, "street": "Työpajankatu", "postCode": "00580",
                   "buildingNumber": "12",
                   "postOffices": [{"city": "HELSINKI", "languageCode": "1"}]}],
    "mainBusinessLine": {"type": "46900", "descriptions": [
        {"languageCode": "3", "description": "Non-specialised wholesale trade"}]},
    "tradeRegisterStatus": "1", "status": "2",
    "registrationDate": "1940-10-12",
}]}


def test_finland_takes_the_current_name_not_the_historical_one():
    name, hits = finland.parse_company("0109862-8", FI_KESKO)
    assert name == "Kesko Oyj"
    office = next(h for h in hits if h.claim == CLAIM_OFFICE)
    assert "Työpajankatu 12" in office.quote
    legal = next(h for h in hits if h.claim == CLAIM_LEGAL_FORM)
    assert "Public limited company" in legal.quote


# ---------------------------------------------------------------------- Czech

CZ_CEZ = {
    "ico": "45274649", "obchodniJmeno": "ČEZ, a. s.",
    "datumVzniku": "1992-05-06", "dic": "CZ45274649", "pravniForma": "121",
    "pravniFormaRos": "Akciová společnost",
    "sidlo": {"textovaAdresa": "Duhová 1444/2, Michle, 14000 Praha 4"},
    "seznamRegistraci": {"stavZdrojeVr": "AKTIVNI", "stavZdrojeDph": "AKTIVNI"},
}


def test_czech_reads_ares_and_vat_state():
    name, hits = czech.parse_subject("45274649", CZ_CEZ)
    assert name == "ČEZ, a. s."
    claims = {h.claim for h in hits}
    assert CLAIM_VAT_REGISTERED in claims
    assert all(h.kind != "adverse" for h in hits)


def test_czech_missing_vat_is_marked_adverse():
    raw = {**CZ_CEZ, "seznamRegistraci": {"stavZdrojeVr": "AKTIVNI",
                                          "stavZdrojeDph": "ZANIKLY"}}
    _, hits = czech.parse_subject("45274649", raw)
    vat = next(h for h in hits if h.claim == CLAIM_VAT_REGISTERED)
    assert vat.kind == "adverse"


# ------------------------------------------------------------------------- UK

UK_RAW = {
    "company_name": "MONZO BANK LIMITED", "company_number": "09446231",
    "company_status": "active", "type": "ltd", "date_of_creation": "2015-02-18",
    "jurisdiction": "england-wales", "sic_codes": ["64191"],
    "has_insolvency_history": False, "has_been_liquidated": False,
    "registered_office_address": {"address_line_1": "Broadwalk House",
                                  "address_line_2": "5 Appold Street",
                                  "locality": "London", "postal_code": "EC2A 2DA"},
    "accounts": {"next_due": "2026-12-31",
                 "last_accounts": {"made_up_to": "2025-03-31", "type": "full"}},
}


def test_uk_needs_a_key_and_says_so(monkeypatch):
    monkeypatch.delenv(uk.ENV_KEY, raising=False)
    with pytest.raises(SourceError) as err:
        uk.collect("09446231", client=lambda *a, **k: UK_RAW)
    assert "COMPANIES_HOUSE_API_KEY" in str(err.value)


def test_uk_overdue_accounts_become_an_adverse_fact():
    _, hits = uk.parse_company("09446231", {
        **UK_RAW, "accounts": {"next_due": "2026-06-30",
                               "last_accounts": {"made_up_to": "2025-03-31"}}},
        today="2026-11-16")
    accounts = [h for h in hits if "accounts are filed" in h.claim]
    assert accounts[0].kind == "adverse"
    assert "overdue: True" in accounts[0].quote


def test_uk_counts_only_officers_who_have_not_resigned():
    hits = uk.parse_officers("09446231", {"items": [
        {"name": "A SMITH", "officer_role": "director"},
        {"name": "B JONES", "officer_role": "director", "resigned_on": "2024-01-01"},
    ]})
    assert "count: 1" in hits[0].quote
    assert "B JONES" not in hits[0].quote


# ------------------------------------------------------------------- EU-wide

def test_name_matching_accepts_legal_form_variants():
    assert same_name("Sample Translations Sp. z o. o.", "SAMPLE TRANSLATIONS")
    assert same_name("ČEZ, a. s.", "CEZ AS")
    assert not same_name("Sample Translations", "Sample Translation Services")
    assert not same_name("Sample", "Sample Translations")  # one token is not identity


def test_unrelated_names_is_conservative():
    assert unrelated_names("SAMPLE TRANSLATIONS SP. Z O.O.", "ALFA BETA SP. Z O.O.")
    assert not unrelated_names("SAMPLE TRANSLATIONS", "SAMPLE TRANS")
    assert unrelated_names("SAMPLE TRANSLATIONS", "ALFA BETA")


def test_tokens_drop_the_legal_form():
    assert name_tokens("SAMPLE TRANSLATIONS SP. Z O.O.") == ["sample", "translations"]


def test_vies_confirms_identity_when_the_name_matches():
    hits = vies("PL0000000001", subject_name="SAMPLE TRANSLATIONS SP. Z O.O.",
                client=lambda *a, **k: VIES_SAMPLE)
    claims = {h.claim for h in hits}
    assert CLAIM_EXISTS in claims
    assert all(h.kind != "adverse" for h in hits)


def test_vies_flags_a_vat_number_registered_to_another_company():
    other = {**VIES_SAMPLE, "name": "ALFA BETA SPÓŁKA Z OGRANICZONĄ ODPOWIEDZIALNOŚCIĄ"}
    hits = vies("PL0000000001", subject_name="SAMPLE TRANSLATIONS SP. Z O.O.",
                client=lambda *a, **k: other)
    assert any(h.kind == "adverse" for h in hits)


def test_vies_not_confirming_is_a_note_about_the_check_not_the_company():
    # France answered INVALID for a number the French register publishes, then
    # VALID for the same number later the same day. That must not become an
    # accusation, and it must not raise subject risk.
    dead = {"isValid": False, "userError": "INVALID", "vatNumber": "552032534",
            "countryCode": "FR", "name": "---", "requestDate": "2026-11-16T15:28:15Z"}
    hits = vies("FR27552032534", subject_name="DANONE", client=lambda *a, **k: dead)
    assert [h.kind for h in hits] == ["unverified"]
    assert hits[0].claim == CLAIM_VAT_UNCONFIRMED
    assert "INVALID" in hits[0].quote


def test_ted_ignores_similar_names_and_other_countries():
    result = collect("PL", "0000000001", client=_router(), today="2026-11-16")
    awards = [h for h in result.hits if h.claim == CLAIM_CONTRACTS]
    assert len(awards) == 1
    assert "570998-2025" in awards[0].quote
    assert "1784160 PLN" in awards[0].quote
    assert "35 WOJSKOWY ODDZIAŁ GOSPODARCZY" in awards[0].quote


# ------------------------------------------------------------------ end to end

def _router():
    def client(url, payload=None, params=None, **_):
        if "api-krs" in url:
            return KRS_SAMPLE
        if "wl-api" in url:
            return VAT_SAMPLE
        if "vies" in url:
            return VIES_SAMPLE
        if "ted" in url:
            return TED_SAMPLE
        raise SourceError(f"unexpected URL in test: {url}")
    return client


def test_collect_combines_four_independent_sources():
    result = collect("PL", "0000000001", client=_router(), today="2026-11-16")
    names = {h.source_name for h in result.hits}
    assert {"KRS", "VAT whitelist", "VIES", "TED"} <= names
    assert not result.errors


def test_a_polish_company_check_reaches_pass_without_any_paid_source():
    result = collect("PL", "0000000001", client=_router(), today="2026-11-16")
    with Ledger(":memory:") as ledger:
        ledger.add_many(to_facts(result, retrieved_at="2026-11-16"))
        assessment = assess(ledger, result.subject)
    assert assessment.verdict == PASS
    assert assessment.subject_risk == "LOW"
    identity = next(f for f in assessment.findings if f.claim == CLAIM_EXISTS)
    assert identity.sources >= 3  # register, tax office, VIES and now TED awards

def test_unknown_country_is_a_clear_error():
    with pytest.raises(SourceError) as err:
        collect("ZZ", "1")
    assert "no source adapter" in str(err.value)


# ------------------------------------------------------------------- coverage

def test_coverage_table_matches_the_adapters():
    from intel import coverage
    assert coverage.validate(ADAPTERS) == []


def test_coverage_keeps_every_profile_language():
    from intel import coverage
    assert set(coverage.PROFILE_LANGUAGES) <= set(coverage.by_language())
    extras = set(coverage.by_language()) - set(coverage.PROFILE_LANGUAGES)
    assert extras == {"cs", "fi"}  # declared extras, not silent additions


def test_blind_spots_are_declared_not_dropped():
    from intel import coverage
    blind = {m.language for m in coverage.MARKETS if m.status == coverage.BLIND}
    assert blind == {"ru", "zh"}
