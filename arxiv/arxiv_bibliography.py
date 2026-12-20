import logging
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from urllib import parse

import httpx


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)

ARXIV_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class ArxivFoundObject:
    published: str
    title: str
    authors: str
    matched_terms: str
    url: str
    summary: str


@dataclass(frozen=True)
class ArxivQueryObject:
    ads: str
    arxiv_url: str
    arxiv_api: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ArxivQueryParams:
    search_query: str
    start: int
    max_results: int
    sort_by: str
    sort_order: str


def arxiv_query_params_builder(
    arxiv_query: str,
    start: int = 0,
    max_results: int = 20,
    sort_by: str = "relevance",
    sort_order: str = "descending",
) -> ArxivQueryParams:
    return ArxivQueryParams(
        search_query=arxiv_query,
        start=start,
        max_results=max_results,
        sort_by=sort_by,
        sort_order=sort_order,
    )


def arxiv_query_builder(object_name: str) -> ArxivQueryObject:
    keywords = '"time series" OR period OR periods OR periodicity OR timing OR variability'
    ads_query = f'"{object_name}" AND ({keywords})'
    arxiv_query = (
        f'all:"{object_name}" AND '
        '(all:"time series" OR all:period OR all:periodicity OR all:timing OR all:variability)'
    )
    query_params = arxiv_query_params_builder(arxiv_query)
    return ArxivQueryObject(
        ads="https://ui.adsabs.harvard.edu/search/q=" + parse.quote(ads_query),
        arxiv_url="https://arxiv.org/search/astro-ph?query="
        + parse.quote(object_name)
        + "&searchtype=all",
        arxiv_api="https://export.arxiv.org/api/query?"
        + parse.urlencode(asdict(query_params)),
    )


def transform_xml(data: str) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        logger.exception("Could not parse the arXiv Atom response")
        raise ValueError("The arXiv bibliography response was invalid.") from exc

    namespace = {"atom": "http://www.w3.org/2005/Atom"}
    rows: list[dict[str, str]] = []
    for entry in root.findall("atom:entry", namespaces=namespace):
        title = " ".join(
            (entry.findtext("atom:title", default="", namespaces=namespace) or "").split()
        )
        summary = " ".join(
            (entry.findtext("atom:summary", default="", namespaces=namespace) or "").split()
        )
        published = (
            entry.findtext("atom:published", default="", namespaces=namespace) or ""
        )[:10]
        link = ""
        for link_node in entry.findall("atom:link", namespaces=namespace):
            if link_node.attrib.get("rel") == "alternate":
                link = link_node.attrib.get("href", "")
                break

        authors: list[str] = []
        for author in entry.findall("atom:author", namespaces=namespace):
            name = author.findtext("atom:name", default="", namespaces=namespace)
            if name:
                authors.append(name)

        keyword_hits = [
            word
            for word in [
                "time series",
                "period",
                "periodicity",
                "timing",
                "variability",
                "Lomb",
                "folding",
            ]
            if word.lower() in f"{title} {summary}".lower()
        ]
        rows.append(
            {
                "published": published,
                "title": title,
                "authors": ", ".join(authors[:4])
                + (" et al." if len(authors) > 4 else ""),
                "matched_terms": (
                    ", ".join(keyword_hits) if keyword_hits else "object match"
                ),
                "url": link,
                "summary": summary,
            }
        )
    return rows


async def search_object_in_arxiv_bibliography(
    object_name: str,
) -> list[dict[str, str]]:
    query = arxiv_query_builder(object_name)
    try:
        async with httpx.AsyncClient(
            timeout=ARXIV_TIMEOUT_SECONDS,
            follow_redirects=True,
        ) as client:
            response = await client.get(query.arxiv_api)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.exception("Could not retrieve arXiv bibliography results")
        raise RuntimeError("Could not retrieve arXiv bibliography results.") from exc
    return transform_xml(response.text)
