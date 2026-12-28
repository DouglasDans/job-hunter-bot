from ddgs import DDGS

_RESULTS_PER_QUERY = 3

# (section label, query template). Growth signals (education allowance, language
# courses, career levels) usually surface in Glassdoor benefits pages and news.
_QUERIES = [
    ("Glassdoor — avaliações", 'site:glassdoor.com.br "{company}" avaliações'),
    ("Glassdoor — benefícios", 'site:glassdoor.com.br "{company}" benefícios'),
    (
        "Benefícios, educação e carreira",
        '"{company}" empresa benefícios auxílio educação idiomas plano de carreira',
    ),
    ("Cultura e engenharia", '"{company}" empresa cultura engenharia tecnologia trabalhar'),
]

_GENERIC_WORDS = {"grupo", "group", "banco", "the", "companhia", "cia"}


def _company_key(company_name: str) -> str:
    words = [w for w in company_name.casefold().split() if w not in _GENERIC_WORDS]
    return words[0] if words else company_name.casefold()


def _search(ddgs: DDGS, query: str) -> list[dict]:
    try:
        return list(ddgs.text(query, max_results=_RESULTS_PER_QUERY))
    except Exception as e:
        print(f"[WARN] Company search failed for {query!r}: {e}")
        return []


def research_company(company_name: str) -> str:
    key = _company_key(company_name)
    seen_titles: set[str] = set()
    sections: list[str] = []
    try:
        with DDGS() as ddgs:
            for label, template in _QUERIES:
                lines = []
                for r in _search(ddgs, template.format(company=company_name)):
                    title, body = r.get("title", ""), r.get("body", "")
                    if key not in f"{title} {body}".casefold() or title in seen_titles:
                        continue
                    seen_titles.add(title)
                    lines.append(f"- [{title}] {body}")
                if lines:
                    sections.append(f"{label}:\n" + "\n".join(lines))
    except Exception as e:
        print(f"[WARN] Company research failed for '{company_name}': {e}")
        return ""
    return "\n\n".join(sections)
