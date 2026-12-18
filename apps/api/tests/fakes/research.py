"""OpenAI bodies for research agent tests."""

import copy
from typing import Any

from tests.fakes.llm import load_response


def web_body(text: str, urls: list[str]) -> dict[str, Any]:
    """A completed web-search response whose text cites ``urls``."""
    body = copy.deepcopy(load_response("web_research_ok"))
    message = body["output"][-1]["content"][0]
    message["text"] = text
    message["annotations"] = [
        {
            "type": "url_citation",
            "start_index": 0,
            "end_index": len(text),
            "url": url,
            "title": f"Page {i}",
        }
        for i, url in enumerate(urls)
    ]
    return body


def sectioned_web_body(
    company: str, company_urls: list[str], person: str = "", person_urls: list[str] | None = None
) -> dict[str, Any]:
    """A combined research response: COMPANY then (optionally) PERSON, each section's
    URLs cited inside it, as the research prompt asks."""
    company_part = f"COMPANY\n{company}\n"
    text = company_part + (f"PERSON\n{person}\n" if person else "")
    body = copy.deepcopy(load_response("web_research_ok"))
    message = body["output"][-1]["content"][0]
    message["text"] = text
    annotations = [
        {"type": "url_citation", "start_index": 8, "end_index": 9, "url": u, "title": "Company"}
        for u in company_urls
    ]
    at = len(company_part) + 7
    annotations += [
        {
            "type": "url_citation",
            "start_index": at,
            "end_index": at + 1,
            "url": u,
            "title": "Person",
        }
        for u in person_urls or []
    ]
    message["annotations"] = annotations
    return body


def brief_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "company_summary": "Northwind makes inventory software for retailers.",
        "recent_events": [
            {
                "fact": "Raised a Series B",
                "date": "2026-03",
                "source_url": "https://news.example.com/northwind-series-b?utm_source=openai",
            },
            {"fact": "Invented event", "date": "", "source_url": "https://made-up.example.com/x"},
        ],
        "personalization_hooks": [
            {
                "hook": "Congrats on the Series B",
                "source_url": "https://news.example.com/northwind-series-b/",
                "confidence": "high",
            },
            {"hook": "Unsourced claim", "source_url": "", "confidence": "low"},
        ],
        "likely_pain_points": ["Thin pipeline after expansion"],
        "tech_signals": [],
        "icp_fit_score": 82,
        "icp_fit_reason": "VP Sales at a growing SaaS company.",
        "do_not_contact_flags": [],
    }
    return payload | overrides
