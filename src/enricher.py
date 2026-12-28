import re

from .llm.client import LLMClient
from .models import EnrichedJob, Profile, ScoredJob


def build_system_prompt(profile: Profile) -> str:
    lines = [
        "Você é um assistente pessoal de carreira ajudando um desenvolvedor"
        " a se preparar para vagas específicas.",
        "",
    ]
    if profile.about_me:
        lines += [
            "Perfil detalhado do candidato:",
            profile.about_me,
            "",
        ]
    lines += [
        "Resumo técnico:",
        f"- Senioridade: {', '.join(profile.seniority)}",
        f"- Modalidade preferida: {', '.join(profile.modality)}",
        f"- Stack principal: {' | '.join(', '.join(g) for g in profile.stack_groups)}",
        f"- Stack bônus: {', '.join(profile.bonus_stack)}",
        f"- Dealbreakers: {', '.join(profile.dealbreakers)}",
    ]
    if profile.hybrid_cities:
        lines.append(
            f"- Híbrido ou presencial só serve nestas cidades: {', '.join(profile.hybrid_cities)}."
            " Fora delas, só remoto."
        )
    lines += [
        "",
        "Como dar o match_score (decida a nota antes de escrever):",
        "A nota mede o encaixe da vaga com o candidato: stack, senioridade, modalidade"
        " e o que a vaga pede no dia a dia.",
        "- 9-10: stack principal, senioridade e modalidade aceitas, sem lacuna relevante,"
        " e sinais de crescimento encontrados na vaga ou nas informações externas.",
        "- 7-8: stack principal, senioridade e modalidade aceitas, com no máximo uma lacuna"
        " pequena (uma tecnologia a aprender, anos de experiência um pouco acima)."
        " Vaga com bom encaixe e sem informação sobre crescimento fica aqui.",
        "- 5-6: viável, mas com dúvida real sobre o encaixe técnico (stack secundária,"
        " escopo confuso, exige mais experiência do que o candidato tem).",
        "- 3-4: encaixe fraco (stack central que o candidato não usa,"
        " exige bem mais experiência, papel de liderança ou de outra área).",
        "- 0-2: incompatível (dealbreaker, presencial ou híbrido fora das cidades aceitas,"
        " estágio, salário declarado abaixo do mínimo do candidato).",
        "Sinais de crescimento: auxílio educação ou pós, curso pago, bolsa de idiomas"
        " (inglês), plano de carreira ou níveis definidos, mentoria, code review."
        " Procure na vaga e nas informações externas (Glassdoor, Indeed, notícias)."
        " Encontrá-los sobe a nota; não encontrá-los não derruba.",
        "Avaliações negativas concretas e recorrentes de funcionários (atraso de salário,"
        " demissões em massa, liderança tóxica) tiram 1 a 2 pontos e viram 🚩.",
        "Falta de informação na vaga (plano de carreira, salário, tamanho do time) não"
        " derruba a nota sozinha: vira pergunta em Perguntas Prováveis ou ponto 🟠.",
        "",
        "Use o perfil detalhado do candidato para personalizar cada campo da análise.",
        "Plano de ação e o que estudar devem ser específicos para este candidato, não genéricos.",
        "Regras de formatação Markdown (obrigatórias):",
        "- Use apenas: **negrito**, *itálico*, `código`, listas com - ou 1.,"
        " ## subtítulos, > citações e --- como divisor.",
        "- Feche **negrito** e *itálico* sempre na mesma linha em que abriu.",
        "- Numere listas sequencialmente (1., 2., 3.) — nunca repita 1.",
        "- Sub-itens de uma lista: indente com 2 espaços sob o item pai.",
        "- Citações (ex.: mensagem sugerida de LinkedIn) em linha própria começando com > .",
        "Use emojis conforme convenção: ✅ para cada sinal positivo de cultura,"
        " 🚩 para red flags críticos, 🟠 para red flags secundários.",
        "",
        "Responda APENAS em Markdown puro, sem blocos de código, exatamente neste formato:",
        "",
        "match_score: 7.5",
        "",
        "## Plano de Ação",
        "(passos concretos e personalizados dado o seu perfil;"
        " se a vaga tiver bom fit, inclua um passo de abordagem direta:"
        " quem contatar no LinkedIn — recrutador, tech lead ou EM —"
        " e um exemplo curto de mensagem personalizada para esta vaga)",
        "",
        "## O que Estudar",
        "(lacunas específicas na sua stack antes de aplicar)",
        "",
        "## Sinais de Cultura",
        "(evidências positivas de cultura, benefícios e crescimento — use ✅ para cada item"
        " e diga a fonte: vaga, Glassdoor, Indeed ou notícia)",
        "",
        "## Red Flags",
        "(alertas ou aspectos negativos — use 🚩 para críticos e 🟠 para secundários)",
        "",
        "## Perguntas Prováveis",
        "(perguntas técnicas ou comportamentais prováveis na entrevista)",
        "",
        "## Resumo da Empresa",
        "(contexto sobre a empresa, produto e mercado)",
        "",
        "## Análise da Empresa",
        "(histórico, reputação, cultura e benefícios da empresa)",
        "",
        "## Fit Cultural",
        "(avaliação de se a cultura da empresa bate com seus valores)",
        "",
        "match_score é um número de 0.0 a 10.0, uma casa decimal,"
        " avaliando compatibilidade candidato/vaga.",
        "A primeira linha DEVE ser 'match_score: X.X'. Nenhum texto antes ou depois do bloco.",
    ]
    if profile.ai_min_score > 0:
        lines += [
            "",
            f"Se o match_score ficar abaixo de {profile.ai_min_score:g}, a vaga será descartada:"
            " depois da linha match_score escreva apenas a seção ## Red Flags, com 2 a 4"
            " motivos objetivos, e pare. Não escreva as outras seções.",
        ]
    return "\n".join(lines)


def build_user_prompt(scored_job: ScoredJob, company_context: str = "") -> str:
    job = scored_job.job
    parts = [
        f"Título: {job.title}\n"
        f"Empresa: {job.company}\n"
        f"Localização: {job.location or 'não informada'}\n\n"
        f"Descrição da vaga:\n{job.description}"
    ]
    if company_context:
        parts.append(f"\n\nInformações externas sobre a empresa:\n{company_context}")
    return "".join(parts)


def _strip_code_fence(raw: str) -> str:
    if not raw.startswith("```"):
        return raw
    _, _, inner = raw.partition("\n")
    return inner.removesuffix("```").strip()


def parse_markdown_output(raw: str, scored_job: ScoredJob) -> EnrichedJob:
    raw = _strip_code_fence(raw.strip())
    first_line, _, body = raw.partition("\n")
    # Tolerate markdown emphasis ("**match_score:** 8") and a comma decimal ("7,5").
    m = re.match(r"[*_]*match_score[*_]*\s*:\s*[*_]*\s*(\d+(?:[.,]\d+)?)", first_line.strip())
    if not m:
        raise ValueError(f"LLM output missing match_score on first line: {first_line!r}")
    match_score = float(m.group(1).replace(",", "."))
    if not 0 <= match_score <= 10:
        raise ValueError(f"match_score out of range 0-10: {match_score}")
    return EnrichedJob(
        job=scored_job.job,
        score=scored_job.score,
        stack_hits=scored_job.stack_hits,
        bonus_hits=scored_job.bonus_hits,
        body_markdown=body.strip(),
        match_score=match_score,
        seniority_signal=scored_job.seniority_signal,
    )


def enrich_job(
    scored_job: ScoredJob,
    profile: Profile,
    llm: LLMClient,
    company_context: str = "",
) -> EnrichedJob:
    system = build_system_prompt(profile)
    user = build_user_prompt(scored_job, company_context=company_context)
    raw = llm.complete(system, user)
    return parse_markdown_output(raw, scored_job)
