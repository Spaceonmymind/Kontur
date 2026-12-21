"""Research queue, immutable snapshots, and project-local cache."""

import asyncio
import hashlib
import json
import logging
from typing import Protocol
from urllib.parse import urlsplit
from uuid import uuid4

from rq import Queue
from rq.serializers import JSONSerializer
from sqlalchemy import create_engine, text

from .config import load_settings
from .research_content import conflicts, extract
from .research_fetch import FetchError, Fetcher, normalize

QUEUE = "kontur-web-research"


class SearchProvider(Protocol):
    def search(self, query: str) -> list[str]: ...


class LocalIndex:
    def __init__(self, entries):
        self.entries = entries

    def search(self, query):
        tokens = set(query.casefold().split())
        return sorted(
            url
            for url, description in self.entries.items()
            if tokens & set(description.casefold().split())
        )[:3]


def market_query(description):
    # Only public taxonomy terms leave the project, never free text or company names.
    import re
    if re.search(r"привилегированн.{0,30}(?:уч[её]тн|доступ)|\bpam\b",description,re.I):
        sector="информационная безопасность PAM управление привилегированным доступом"
    elif re.search(r"кибербезопас|облачн.*безопас|защит.*облак|cspm", description, re.I):
        sector = "облачная безопасность CSPM"
    elif re.search(r"персонал|кадров|подбор|рекрут|\b(?:hr|hrm|hcm|ats)\b", description, re.I):
        sector = "HR HRM HCM ATS подбор персонала"
    elif re.search("документ|договор|контракт|ЭДО", description, re.I):
        sector = "ЭДО документооборот"
    elif re.search(r"воронк|отдел.{0,3} продаж|\bcrm\b|лидоген", description, re.I):
        sector = "CRM автоматизация продаж"
    else:
        sector = "ИТ"
    from .market_sector import LEGACY, SECTORS, sector as selected_sector
    chosen = selected_sector(description)
    if re.search(r"договор|контракт|contract management|\bclm\b", description, re.I):
        sector = "CLM управление договорами согласование договоров ЭДО"
    elif chosen:
        sector = {**LEGACY,**SECTORS}[chosen]
        for marker, term in (("аналитик", "аналитика"), ("подбор", "подбор"), ("интеграц", "интеграции"),
                             ("договор", "договоры"), ("воронк", "воронка"), ("курс", "курсы"), ("заказ", "заказы")):
            if marker in description.casefold():
                sector += " " + term
    if re.search(r"поддержк.{0,20}(клиент|пользоват)|служб.{0,8}поддержк|helpdesk|обращени.{0,10}клиент",description,re.I):
        sector="автоматизация клиентской поддержки helpdesk ИИ обработка обращений"
    elif re.search(r"обогащени.{0,15}данных|данны.{0,15}компани|сведени.{0,15}организаци",description,re.I):
        sector="API данных о компаниях обогащение данных"
    model = "SaaS подписка" if re.search("подпис|saas", description, re.I) else "программное обеспечение"
    return f"{sector} {model} Россия конкуренты тарифы зарплаты инфраструктура"


def planned_query(description, topics):
    from .financial_agents import SEARCH_TOPICS

    public = dict.fromkeys(t for t in topics if t in SEARCH_TOPICS)
    return " ".join([market_query(description), *public])[:200].strip()


class SearchPage:
    """Optional SearXNG HTML results via the same protected fetcher."""
    def __init__(self, endpoint, hosts, fetcher):
        self.endpoint, self.hosts, self.fetcher = endpoint, hosts, fetcher

    def search(self, query):
        from urllib.parse import urlencode
        from .research_content import Extractor
        target = urlsplit(self.endpoint)
        if target.scheme != "https" or target.hostname not in self.hosts:
            return []
        page = self.fetcher.fetch(normalize(self.endpoint + "?" + urlencode({"q": query})))
        parser = Extractor(page.url)
        parser.feed(page.body.decode("utf8", errors="replace"))
        return [url for url in dict.fromkeys(parser.links) if urlsplit(url).scheme == "https"
                and urlsplit(url).hostname in set(self.hosts) - {target.hostname}][:2]


def commercial_topics(query):
    from .markets import PROFILES
    return next((topics for key, topics in {
        "data_api": ("каталог API корпоративных данных тариф за запрос","лицензирование данных цена пакета поставщика","исследование рынка корпоративных данных спрос"),
        "ai_agents": ("конкуренты оплата за задачу","внедрение стоимость интеграции","тарифы использование агентов"),
        "govtech_finance": ("закупки контракты бюджет","этапы приёмки сроки оплаты","сопровождение цена"),
        "blockchain": ("тариф транзакции","аренда узла оператора","аудит смарт контрактов"),
        "edtech": ("конкуренты цены курсов","возвраты продления","стоимость контента преподаватели")
    }.items() if query==PROFILES[key][1]), ("","команда разработки зарплаты РФ облако API","маркетинг стоимость привлечения B2B конверсия"))


def collect(settings, spec, lookup):
    index = LocalIndex(settings.web_research_index)
    candidates = dict.fromkeys([*spec["urls"], *index.search(spec["query"])])
    sources = []
    seen = {}
    urls = set()
    restricted = getattr(settings, "environment", None) == "production" or (settings.research_enabled and settings.prototype_web_research)
    fetcher = Fetcher(public_dns=True) if restricted else Fetcher()
    plan = restricted and spec.get("category") == "business_plan"
    discovered = []
    if plan:
        if getattr(settings, "web_research_search_url", ""):
            try:
                searcher = SearchPage(settings.web_research_search_url, settings.web_research_hosts, fetcher)
                for topic in commercial_topics(spec["query"]):
                    try:
                        discovered.extend(searcher.search((spec["query"] + " " + topic).strip()))
                    except FetchError:
                        continue
            except FetchError:
                pass
        candidates = dict.fromkeys([*spec["urls"], *discovered, *index.search(spec["query"]),
                                    *index.search("зарплаты инфраструктура")])
    for raw in list(candidates)[:6 if plan else 3]:
        try:
            url = normalize(raw)
            if url in urls:
                continue
            urls.add(url)
            target = urlsplit(url)
            if target.hostname not in settings.web_research_hosts:
                raise FetchError("HOST_NOT_ALLOWED")
            if restricted and target.scheme != "https":
                raise FetchError("HTTPS_REQUIRED")
            cached = lookup(url) if spec.get("cache") else None
            if cached:
                data = dict(
                    cached["data"],
                    cache_source=str(cached["id"]),
                    original_retrieved_at=cached["fetched_at"].isoformat(),
                )
                digest = cached["digest"]
            else:
                page = fetcher.fetch(url)
                digest = hashlib.sha256(page.body).hexdigest()
                extracted = extract(page, settings.document_limits.model_dump())
                data = dict(
                    extracted,
                    normalized_url=page.url,
                    domain=urlsplit(page.url).hostname,
                    mime=page.mime,
                    status="AVAILABLE",
                    extractor_version="2",
                    classification="UNCLASSIFIED",
                    publication_date=extracted["metadata"].get("publication_date", "UNKNOWN"),
                    updated_date=extracted["metadata"].get("updated_date", "UNKNOWN"),
                    event_date="UNKNOWN",
                )
            if digest in seen:
                data["same_content_as"] = seen[digest]
                data["independence"] = "DUPLICATE_CONTENT"
            seen[digest] = url
            data["discovered_by"] = "submitted_url" if raw in spec["urls"] else ("search" if raw in discovered else "local_index")
            sources.append((url, digest, data))
        except FetchError as exc:
            sources.append((raw, None, dict(status="UNAVAILABLE", error=str(exc), evidence=[])))
    return conflicts(sources)


def dispatch(engine, redis):
    pending = []
    with engine.begin() as conn:
        rows = conn.execute(
            text("""SELECT id,attempt FROM web_research_jobs
            WHERE state IN ('WAITING','RUNNING') AND due<=now()
            ORDER BY due LIMIT 4 FOR UPDATE SKIP LOCKED""")
        ).all()
        for row in rows:
            if row.attempt >= 3:
                conn.execute(
                    text("""UPDATE web_research_jobs SET state='FAILED',error='INCOMPLETE_DELIVERY',
                    finished_at=now() WHERE id=:id"""),
                    dict(id=row.id),
                )
            else:
                conn.execute(
                    text("""UPDATE web_research_jobs SET state='WAITING',attempt=attempt+1,
                    due=now()+interval '90 seconds' WHERE id=:id"""),
                    dict(id=row.id),
                )
                pending.append((str(row.id), row.attempt + 1))
    queue = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
    for job, attempt in pending:
        try:
            queue.enqueue(
                process, job, attempt, job_timeout=45, ttl=40, result_ttl=0, failure_ttl=0
            )
        except Exception:
            with engine.begin() as conn:
                conn.execute(
                    text("""UPDATE web_research_jobs SET due=now()+interval '5 seconds'
                    WHERE id=:id AND attempt=:attempt AND state='WAITING'"""),
                    dict(id=job, attempt=attempt),
                )


async def pump(app):
    while True:
        try:
            await asyncio.to_thread(dispatch, app.state.engine, app.state.redis)
        except Exception:
            logging.getLogger("kontur").warning("research dispatch unavailable")
        await asyncio.sleep(1)


def process(job, attempt):
    settings = load_settings()
    if not settings.web_research_available():
        return
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True)
    identity = dict(id=job, attempt=attempt)
    try:
        with engine.begin() as conn:
            row = conn.execute(
                text("""UPDATE web_research_jobs SET state='RUNNING',due=now()+interval '90 seconds'
                WHERE id=:id AND attempt=:attempt AND state='WAITING'
                RETURNING spec,project_id"""),
                identity,
            ).first()
        if not row:
            return

        def lookup(url):
            with engine.connect() as conn:
                return (
                    conn.execute(
                        text("""SELECT s.id,s.data,s.digest,s.fetched_at FROM web_research_sources s
                    JOIN web_research_jobs j ON j.id=s.job_id WHERE j.project_id=:project
                    AND s.url=:url AND s.digest IS NOT NULL AND s.data->>'cache_source' IS NULL
                    AND s.fetched_at>now()-interval '10 minutes' ORDER BY s.fetched_at DESC LIMIT 1"""),
                        dict(project=row.project_id, url=url),
                    )
                    .mappings()
                    .first()
                )

        sources = collect(settings, row.spec, lookup)
        with engine.begin() as conn:
            if not conn.execute(
                text("""SELECT id FROM web_research_jobs WHERE id=:id AND attempt=:attempt
                AND state='RUNNING' FOR UPDATE"""),
                identity,
            ).first():
                return
            for url, digest, data in sources:
                conn.execute(
                    text("""INSERT INTO web_research_sources(id,job_id,url,digest,data)
                    VALUES(:id,:job,:url,:digest,CAST(:data AS jsonb))"""),
                    dict(
                        id=uuid4(),
                        job=job,
                        url=url,
                        digest=digest,
                        data=json.dumps(data, ensure_ascii=False),
                    ),
                )
            success = sum(digest is not None for _, digest, _ in sources)
            state = (
                "COMPLETE"
                if success and success == len(sources)
                else "PARTIAL"
                if success
                else "FAILED"
            )
            conn.execute(
                text("""UPDATE web_research_jobs SET state=:state,finished_at=now(),error=:error
                WHERE id=:id"""),
                dict(id=job, state=state, error=None if success else "NO_AVAILABLE_SOURCES"),
            )
    finally:
        engine.dispose()


def research_relation(description, url, excerpt):
    """Conservative retrieval hint. Never establishes a fact or a price."""
    import re
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    if host=="career.habr.com":
        return "salary"
    if host in {"yandex.cloud", "cloud.yandex.ru", "selectel.ru", "vds.selectel.ru",
                "dadata.ru", "api-fns.ru", "checko.ru"}:
        return "supplier"
    if not market_query(description).startswith("CLM "):
        return "unclassified"
    if re.search("вручную|электронн.*таблиц|ручн.*реестр", excerpt, re.I):
        return "alternative"
    if re.search("договор|контракт|\\bCLM\\b", excerpt, re.I) and re.search(
            "согласован|провер[кя]|жизненн.*цикл|управлен|анализ", excerpt, re.I):
        return "direct_candidate"
    if re.search("ЭДО|документооборот|электронная подпись", excerpt, re.I):
        return "indirect_candidate"
    return "unclassified"
