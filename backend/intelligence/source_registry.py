from urllib.parse import urlparse

INDIAN_GOVERNMENT = {
    "gov.in", "nic.in",
}

FOREIGN_GOVERNMENT = {
    "gov.uk", "gov.au", "govt.nz", "gc.ca", "canada.ca",
    "gov.sg", "gov.cn", "go.jp", "gob.mx", "gob.es",
    "gouv.fr", "admin.ch", "gov.za", "gov.br", "gov.kr",
    "gov.id", "gov.my", "gov.ph",
}

INTERGOVERNMENTAL_ORGANIZATIONS = {
    "un.org", "fao.org", "worldbank.org", "imf.org",
    "wto.org", "who.int", "oecd.org", "wfp.org",
    "ifad.org", "ilo.org", "wmo.int", "unesco.org",
    "unep.org", "undp.org", "unido.org", "unctad.org",
    "unicef.org", "iaea.org", "iea.org", "adb.org",
    "afdb.org", "aiib.org", "bis.org", "europa.eu",
}

ESTABLISHED_REPORTING = {
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "bbci.co.uk",
    "theguardian.com", "ft.com", "bloomberg.com",
    "cnbc.com", "aljazeera.com",
    "thehindu.com", "indianexpress.com",
    "economictimes.indiatimes.com",
    "business-standard.com", "livemint.com",
}

SPECIALIST_INDUSTRY_SOURCES = {
    "spglobal.com", "argusmedia.com", "fastmarkets.com",
    "farmersweekly.co.uk",
}

ALLOWED_SEARCH_DOMAINS = sorted(
    INDIAN_GOVERNMENT
    | FOREIGN_GOVERNMENT
    | INTERGOVERNMENTAL_ORGANIZATIONS
    | ESTABLISHED_REPORTING
    | SPECIALIST_INDUSTRY_SOURCES
)


def matches_domain(domain: str, allowed_domain: str) -> bool:
    return domain == allowed_domain or domain.endswith("." + allowed_domain)


def classify_source(domain: str) -> dict:
    domain = domain.lower().removeprefix("www.")

    if any(matches_domain(domain, d) for d in INDIAN_GOVERNMENT):
        category = "indian_government"
    elif any(matches_domain(domain, d) for d in FOREIGN_GOVERNMENT):
        category = "foreign_government"
    elif any(matches_domain(domain, d) for d in INTERGOVERNMENTAL_ORGANIZATIONS):
        category = "intergovernmental_organization"
    elif any(matches_domain(domain, d) for d in ESTABLISHED_REPORTING):
        category = "established_reporting"
    elif any(matches_domain(domain, d) for d in SPECIALIST_INDUSTRY_SOURCES):
        category = "specialist_industry_source"
    else:
        category = "unapproved"

    return {
        "source_class": category,
        "approved": category != "unapproved",
        "is_official_indian_source": category == "indian_government",
    }


def is_allowed_domain(domain: str) -> bool:
    domain = domain.lower().removeprefix("www.")
    return any(
        matches_domain(domain, allowed)
        for allowed in ALLOWED_SEARCH_DOMAINS
    )


def classify_url(url: str) -> dict:
    domain = urlparse(url).hostname or ""
    return classify_source(domain)
