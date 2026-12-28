import logging
import re
import unicodedata

from .models import Job, Profile, ScoredJob

logger = logging.getLogger(__name__)

_SYNONYM_GROUPS = [
    {"node.js", "nodejs", "node"},
    {".net", "dotnet", "asp.net"},
    {"c#", "csharp"},
    {"react", "reactjs"},
    {"next.js", "nextjs"},
    {"spring", "spring boot"},
    {"nest", "nestjs"},
    {"llm", "llms"},
]

_MODALITY_TERMS = {"presencial", "on-site", "on site"}
_REMOTE_SIGNALS = {"remoto", "remota", "remote", "híbrido", "hibrido", "hybrid", "home office"}

_SENIOR_VETO_TOKENS = {
    "senior", "sênior", "sr", "iii", "especialista", "staff", "lead", "principal",
}
# Roles outside the current target, vetoed whatever the profile's seniority.
# Architect is a later career goal, not a target now: drop it from here when it is.
_OFF_TARGET_ROLE_TOKENS = {
    "estágio", "estagio", "estagiário", "estagiario", "intern", "internship",
    "gerente", "manager", "coordenador", "coordenadora", "coordinator", "head",
    "arquiteto", "arquiteta", "architect",
    # Trainee programs sit below a Dev II with 1.5 years of formal experience.
    "trainee",
}

# Remote stated in the description: only explicit phrases, since "home office 1x
# por semana" or "remote desktop" do not make a job remote.
_REMOTE_DESCRIPTION = re.compile(
    r"100% ?remot|totalmente remot|trabalho remoto|modelo remoto|modalidade:? ?remot"
    r"|regime remoto|vaga remota|fully remote|remote[- ]first|remote (?:position|role|work)"
    r"|work remotely|full home ?office|home office integral"
)
# On-site stated in the description: only unambiguous phrases, and not when followed
# by flexibility ("presencial flexível, 2x na semana") or occasional presence.
_ON_SITE_DESCRIPTION = re.compile(
    r"(?:100% presencial|presencial integral|integralmente presencial|totalmente presencial"
    r"|modelo (?:de trabalho)?:? ?presencial|regime presencial|modalidade:? ?presencial"
    r"|fully on-?site|on-?site only)"
    r"(?![^.\n]{0,40}(?:flex|\d+ ?(?:x|vezes|dias)|h[ií]brid|ocasion|eventual|visita))"
)
_NOT_A_CITY = {"", "brazil", "brasil", "remoto", "remote", "sp", "rj", "anywhere"}

# A title giving a range ("Pleno/Sênior", "Pleno ou Sênior", "Júnior a Sênior")
# accepts the lower level too, so the senior token in it does not veto.
_LEVEL = r"(?:pleno|pl|j[uú]nior|jr|s[eê]nior|sr)"
_SENIORITY_RANGE = re.compile(rf"(?<![\w]){_LEVEL}\s*(?:/|\bou\b|\ba\b|-|\be\b)\s*{_LEVEL}(?![\w])")

_POSITIVE_SENIORITY_TOKENS = {
    "pleno": "Pleno",
    "pl": "Pleno",
    "júnior": "Junior",
    "junior": "Junior",
    "jr": "Junior",
}


def _variants(term: str) -> set[str]:
    key = term.lower().strip()
    for group in _SYNONYM_GROUPS:
        if key in group:
            return group
    return {key}


def _contains_term(text: str, term: str) -> bool:
    for variant in _variants(term):
        pattern = r"(?<![a-z0-9])" + re.escape(variant) + r"(?![a-z0-9])"
        if re.search(pattern, text):
            return True
    return False


def _title_tokens(title: str) -> set[str]:
    return set(re.findall(r"[\w#+]+", title.lower()))


def _is_modality_dealbreaker(entry: str) -> bool:
    entry_lower = entry.lower()
    return any(term in entry_lower for term in _MODALITY_TERMS)


def _dealbreaker_veto(job: Job, profile: Profile) -> str | None:
    text = f"{job.title} {job.description}".lower()
    for dealbreaker in profile.dealbreakers:
        if _is_modality_dealbreaker(dealbreaker):
            continue
        if _contains_term(text, dealbreaker):
            return dealbreaker
    return None


_HYBRID_SIGNALS = {"híbrido", "hibrido", "hybrid"}


def signaled_modality(job: Job) -> str | None:
    """Modality stated in the job's title or location, or None when it states none.

    Hybrid is checked first: "Remoto/Híbrido" style titles usually mean hybrid.
    """
    text = f"{job.title} {job.location}".lower()
    if any(_contains_term(text, s) for s in _HYBRID_SIGNALS):
        return "Híbrido"
    if any(_contains_term(text, s) for s in _REMOTE_SIGNALS - _HYBRID_SIGNALS):
        return "Remoto"
    if any(_contains_term(text, s) for s in _MODALITY_TERMS):
        return "Presencial"
    return None


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode().strip()


def _job_city(job: Job) -> str | None:
    city = _fold(job.location.split(",")[0]) if job.location else ""
    return None if city in _NOT_A_CITY else city


def _states_remote(job: Job) -> bool:
    title_location = f"{job.title} {job.location}".lower()
    if job.is_remote is True:
        return True
    if any(_contains_term(title_location, s) for s in _REMOTE_SIGNALS - _HYBRID_SIGNALS):
        return True
    return bool(_REMOTE_DESCRIPTION.search(job.description.lower()))


def _location_veto(job: Job, profile: Profile) -> str | None:
    if not profile.hybrid_cities:
        return None
    city = _job_city(job)
    if city is None or city in {_fold(c) for c in profile.hybrid_cities}:
        return None
    if _states_remote(job):
        return None
    return f"cidade fora do híbrido: {city}"


def _on_site_description_veto(job: Job, profile: Profile) -> bool:
    if "Presencial" in profile.modality or _states_remote(job):
        return False
    return bool(_ON_SITE_DESCRIPTION.search(job.description.lower()))


def _modality_veto(job: Job, profile: Profile) -> str | None:
    title_location = f"{job.title} {job.location}".lower()
    if job.is_remote is True or any(_contains_term(title_location, s) for s in _REMOTE_SIGNALS):
        return None

    has_modality_dealbreaker = any(_is_modality_dealbreaker(d) for d in profile.dealbreakers)
    if has_modality_dealbreaker and any(
        _contains_term(title_location, term) for term in _MODALITY_TERMS
    ):
        return "modality dealbreaker in title/location"

    if job.is_remote is False and "Presencial" not in profile.modality:
        return "is_remote=False and profile does not accept Presencial"

    return None


def _seniority_veto(job: Job, profile: Profile) -> bool:
    if not profile.seniority or "Senior" in profile.seniority:
        return False
    title_tokens = _title_tokens(job.title)
    if title_tokens & _SENIOR_VETO_TOKENS and not _is_range_with_accepted_level(job.title):
        return True
    if job.job_level and _is_senior_job_level(job.job_level):
        return True
    return False


def _is_range_with_accepted_level(title: str) -> bool:
    text = title.lower()
    return any(
        _title_tokens(m.group(0)) & set(_POSITIVE_SENIORITY_TOKENS)
        for m in _SENIORITY_RANGE.finditer(text)
    )


def _off_target_role(job: Job) -> str | None:
    hits = _title_tokens(job.title) & _OFF_TARGET_ROLE_TOKENS
    return min(hits) if hits else None


# LinkedIn levels: Internship, Entry level, Associate, Mid-Senior level, Director,
# Executive. "Mid-Senior level" covers pleno/experienced roles, so it does not veto;
# a senior role there is still caught by the title tokens.
_SENIOR_JOB_LEVELS = {"senior", "director", "executive"}


def _is_senior_job_level(job_level: str) -> bool:
    level = job_level.lower()
    if "mid-senior" in level:
        return False
    return any(_contains_term(level, term) for term in _SENIOR_JOB_LEVELS)


def _seniority_signal(job: Job) -> str | None:
    tokens = _title_tokens(job.title)
    for token, label in _POSITIVE_SENIORITY_TOKENS.items():
        if token in tokens:
            return label
    return None


def score_job(job: Job, profile: Profile) -> ScoredJob | None:
    role = _off_target_role(job)
    if role:
        logger.info("Vetada (cargo fora do alvo: %s): %s @ %s", role, job.title, job.company)
        return None

    if _seniority_veto(job, profile):
        logger.info("Vetada (senioridade): %s @ %s", job.title, job.company)
        return None

    modality_reason = _modality_veto(job, profile)
    if modality_reason:
        logger.info("Vetada (modalidade: %s): %s @ %s", modality_reason, job.title, job.company)
        return None

    location_reason = _location_veto(job, profile)
    if location_reason:
        logger.info("Vetada (%s): %s @ %s", location_reason, job.title, job.company)
        return None

    if _on_site_description_veto(job, profile):
        logger.info("Vetada (presencial na descrição): %s @ %s", job.title, job.company)
        return None

    dealbreaker = _dealbreaker_veto(job, profile)
    if dealbreaker:
        logger.info("Vetada (dealbreaker: %s): %s @ %s", dealbreaker, job.title, job.company)
        return None

    text = f"{job.title} {job.description}".lower()
    stack_hits = [
        tech for group in profile.stack_groups for tech in group if _contains_term(text, tech)
    ]
    bonus_hits = [tech for tech in profile.bonus_stack if _contains_term(text, tech)]
    matched_groups = sum(
        1 for group in profile.stack_groups if any(_contains_term(text, tech) for tech in group)
    )

    required_score = 7 * matched_groups / len(profile.stack_groups)
    bonus_score = 3 * len(bonus_hits) / len(profile.bonus_stack) if profile.bonus_stack else 0.0
    score = round(required_score + bonus_score, 1)

    if score < profile.score_threshold:
        logger.info(
            "Descartada (score %.1f < threshold %.1f): %s @ %s",
            score, profile.score_threshold, job.title, job.company,
        )
        return None

    return ScoredJob(
        job=job,
        score=score,
        stack_hits=stack_hits,
        bonus_hits=bonus_hits,
        seniority_signal=_seniority_signal(job),
    )


def score_jobs(jobs: list[Job], profile: Profile) -> list[ScoredJob]:
    scored = [score_job(job, profile) for job in jobs]
    return sorted([s for s in scored if s is not None], key=lambda s: s.score, reverse=True)
