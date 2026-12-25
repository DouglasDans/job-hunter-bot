from ddgs import DDGS

_MAX_SNIPPETS = 6
_MAX_GLASSDOOR_SNIPPETS = 2


def _general_queries(company_name: str) -> list[str]:
    return [
        f'"{company_name}" empresa cultura trabalho avaliação benefícios',
        f'"{company_name}" company reviews employees culture',
    ]


def _glassdoor_query(company_name: str) -> str:
    return f'site:glassdoor.com.br "{company_name}" avaliações'


def _search(ddgs: DDGS, query: str, max_results: int) -> list[str]:
    return [f"[{r['title']}] {r['body']}" for r in ddgs.text(query, max_results=max_results)]


def research_company(company_name: str) -> str:
    try:
        with DDGS() as ddgs:
            glassdoor = _search(ddgs, _glassdoor_query(company_name), _MAX_GLASSDOOR_SNIPPETS)
            general: list[str] = []
            for query in _general_queries(company_name):
                general.extend(_search(ddgs, query, max_results=3))
    except Exception as e:
        print(f"[WARN] Company research failed for '{company_name}': {e}")
        return ""
    glassdoor = glassdoor[:_MAX_GLASSDOOR_SNIPPETS]
    general = general[: _MAX_SNIPPETS - len(glassdoor)]
    return "\n\n".join(glassdoor + general)
