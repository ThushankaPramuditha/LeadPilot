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


def brief_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "company_summary": "Northwind makes inventory software for retailers.",
        "what_they_sell": "Inventory planning SaaS",
        "recent_events": [
            {
                "fact": "Raised a Series B",
                "date": "2026-03",
                "source_url": "https://news.example.com/northwind-series-b?utm_source=openai",
            },
            {"fact": "Invented event", "date": "", "source_url": "https://made-up.example.com/x"},
        ],
        "hiring_signals": ["Hiring 5 SDRs"],
        "tech_signals": ["Uses Salesforce"],
        "person_context": {
            "role_focus": "Owns outbound sales targets",
            "public_activity": ["Spoke at SaaStr 2026"],
        },
        "likely_pain_points": ["Thin pipeline after expansion"],
        "personalization_hooks": [
            {
                "hook": "Congrats on the Series B",
                "source_url": "https://news.example.com/northwind-series-b/",
                "confidence": "high",
            },
            {"hook": "Unsourced claim", "source_url": "", "confidence": "low"},
        ],
        "icp_fit_score": 82,
        "icp_fit_reason": "VP Sales at a growing SaaS company.",
        "do_not_contact_flags": [],
    }
    return payload | overrides
