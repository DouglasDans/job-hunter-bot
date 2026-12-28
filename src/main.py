import logging
import os

from dotenv import load_dotenv
from notion_client import Client

from .collectors.gupy import collect_gupy_jobs
from .collectors.inhire import collect_inhire_jobs
from .collectors.jobspy import collect_jobs
from .config import load_profile
from .dedup import fetch_existing_index, filter_new_jobs
from .enricher import enrich_job
from .llm import create_llm_client
from .notifier import push_job
from .researcher import research_company
from .scorer import score_jobs


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    load_dotenv()
    client = Client(auth=os.environ["NOTION_TOKEN"])
    profile = load_profile(client, os.environ["NOTION_PROFILE_DATABASE_ID"])

    n, loc, h = len(profile.keywords), profile.location, profile.hours_old
    print(f"Buscando {n} keywords em {loc} (últimas {h}h)")
    jobs = collect_jobs(profile) + collect_gupy_jobs(profile) + collect_inhire_jobs(profile)
    print(f"Coletadas: {len(jobs)} vagas")

    existing_urls, existing_keys = fetch_existing_index(
        client, os.environ["NOTION_VAGAS_DATABASE_ID"]
    )
    new_jobs = filter_new_jobs(jobs, existing_urls, existing_keys)
    print(f"Novas: {len(new_jobs)} (descartadas {len(jobs) - len(new_jobs)} duplicatas)")

    scored = score_jobs(new_jobs, profile)
    print(f"Aprovadas: {len(scored)} acima do threshold {profile.score_threshold}\n")

    vagas_db_id = os.environ["NOTION_VAGAS_DATABASE_ID"]
    llm = create_llm_client()
    pushed = 0
    for s in scored:
        stack = s.stack_hits + [f"+{b}" for b in s.bonus_hits]
        print(f"  [{s.score:4.1f}] {s.job.title} @ {s.job.company} ({s.job.source})")
        print(f"         {', '.join(stack)}")
        try:
            company_context = research_company(s.job.company)
            enriched = enrich_job(s, profile, llm, company_context=company_context)
        except Exception as e:
            print(f"         [ERR] enriquecimento falhou: {e}")
            continue
        try:
            push_job(client, vagas_db_id, enriched, profile.ai_min_score)
            pushed += 1
            print("         [OK] salvo no Notion")
        except Exception as e:
            print(f"         [ERR] push Notion falhou: {e}")

    print(f"\nSalvas no Notion: {pushed}/{len(scored)}")


if __name__ == "__main__":
    main()
