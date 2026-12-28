from unittest.mock import MagicMock, patch

from src.researcher import research_company


def _mock_ddgs(results: list[dict]) -> MagicMock:
    instance = MagicMock()
    instance.__enter__ = MagicMock(return_value=instance)
    instance.__exit__ = MagicMock(return_value=False)
    instance.text.return_value = results
    return instance


def _queries(mock: MagicMock) -> list[str]:
    return [call.args[0] for call in mock.text.call_args_list]


def test_research_company_returns_string():
    mock = _mock_ddgs([{"title": "Acme Reviews", "body": "Great company culture."}])
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme Corp")
    assert isinstance(result, str)
    assert "Great company culture" in result


def test_research_company_empty_when_no_results():
    mock = _mock_ddgs([])
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Unknown Corp")
    assert result == ""


def test_research_company_handles_exception_gracefully():
    with patch("src.researcher.DDGS", side_effect=Exception("network error")):
        result = research_company("Acme Corp")
    assert result == ""


def test_research_company_includes_title_and_body():
    results = [{"title": "Glassdoor Acme", "body": "Employees love the culture."}]
    mock = _mock_ddgs(results)
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme Corp")
    assert "Glassdoor Acme" in result
    assert "Employees love the culture" in result


def test_research_company_runs_glassdoor_specific_query():
    mock = _mock_ddgs([])
    with patch("src.researcher.DDGS", return_value=mock):
        research_company("Acme Corp")
    assert any("site:glassdoor.com.br" in q and '"Acme Corp"' in q for q in _queries(mock))


def test_research_company_runs_glassdoor_benefits_query():
    mock = _mock_ddgs([])
    with patch("src.researcher.DDGS", return_value=mock):
        research_company("Acme Corp")
    assert any("site:glassdoor.com.br" in q and "benefícios" in q for q in _queries(mock))


def test_research_company_runs_growth_query():
    mock = _mock_ddgs([])
    with patch("src.researcher.DDGS", return_value=mock):
        research_company("Acme Corp")
    assert any(
        "auxílio educação" in q and "plano de carreira" in q and "site:" not in q
        for q in _queries(mock)
    )


def test_research_company_keeps_glassdoor_snippets_when_general_results_are_many():
    general = [{"title": f"Acme result {i}", "body": f"Content {i}"} for i in range(10)]
    glassdoor = [{"title": "Acme | Glassdoor", "body": "Nota 4,2 - oportunidades de carreira 3,9"}]
    mock = _mock_ddgs([])
    mock.text.side_effect = lambda query, max_results: (
        glassdoor if "site:glassdoor" in query else general
    )
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme Corp")
    assert "oportunidades de carreira 3,9" in result


def test_research_company_limits_total_snippets():
    many_results = [{"title": f"Big Corp {i}", "body": f"Content {i}"} for i in range(10)]
    mock = _mock_ddgs([])
    mock.text.side_effect = lambda query, max_results: many_results[:max_results]
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Big Corp")
    snippets = [line for line in result.splitlines() if line.startswith("- ")]
    assert 0 < len(snippets) <= 12


def test_research_company_drops_snippets_that_do_not_mention_the_company():
    results = [
        {"title": "Incentivar | Glassdoor", "body": "Salários na Incentivar."},
        {"title": "Como incentivar autonomia no time", "body": "Dicas para líderes."},
        {"title": "Bolsas de estudo no exterior", "body": "25 melhores bolsas."},
    ]
    mock = _mock_ddgs(results)
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Incentivar")
    assert "Salários na Incentivar" in result
    assert "Bolsas de estudo no exterior" not in result


def test_research_company_matches_company_by_first_significant_word():
    results = [{"title": "Addvisor Consulting | Glassdoor", "body": "15 avaliações."}]
    mock = _mock_ddgs(results)
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Addvisor Group")
    assert "Addvisor Consulting" in result


def test_research_company_deduplicates_repeated_pages():
    results = [{"title": "Benefícios — Acme | Glassdoor", "body": "Plano de saúde."}]
    mock = _mock_ddgs(results)
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme")
    assert result.count("Benefícios — Acme | Glassdoor") == 1


def test_research_company_keeps_other_queries_when_one_fails():
    def text(query, max_results):
        if "benefícios" in query and "site:" in query:
            raise RuntimeError("rate limited")
        return [{"title": f"Acme {query[:10]}", "body": "Algo sobre a Acme."}]

    mock = _mock_ddgs([])
    mock.text.side_effect = text
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme")
    assert "Algo sobre a Acme" in result


def test_research_company_labels_each_section():
    results = [{"title": "Acme page", "body": "Texto da Acme."}]
    mock = _mock_ddgs(results)
    mock.text.side_effect = lambda query, max_results: (
        [{"title": f"Acme {query}", "body": "Texto da Acme."}]
    )
    with patch("src.researcher.DDGS", return_value=mock):
        result = research_company("Acme")
    assert "Glassdoor — avaliações:" in result
    assert "Glassdoor — benefícios:" in result
    assert "Benefícios, educação e carreira:" in result
