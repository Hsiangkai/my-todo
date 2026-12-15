"""YAML curriculum loader for the study tracker."""

from pathlib import Path
from typing import Any

import yaml

from .models import Subject, Topic


def _parse_topic(data: dict[str, Any], path: str = "") -> Topic:
    if "id" not in data:
        raise ValueError(f"Topic missing required field 'id' (at {path or 'root'})")
    if "title" not in data:
        raise ValueError(f"Topic {data['id']!r} missing required field 'title'")
    if "estimated_days" not in data:
        raise ValueError(
            f"Topic {data['id']!r} missing required field 'estimated_days'"
        )

    subtopics = [
        _parse_topic(sub, path=data["id"])
        for sub in data.get("subtopics", [])
    ]
    return Topic(
        id=data["id"],
        title=data["title"],
        estimated_days=int(data["estimated_days"]),
        subtopics=subtopics,
        description=list(data.get("description", [])),
    )


def load_subject(path: Path) -> Subject:
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"Expected a YAML mapping in {path}")
    if "id" not in raw:
        raise ValueError(f"Subject in {path} missing required field 'id'")
    if "subject" not in raw:
        raise ValueError(f"Subject in {path} missing required field 'subject'")

    topics = [_parse_topic(t) for t in raw.get("topics", [])]
    return Subject(
        id=raw["id"],
        title=raw["subject"],
        description=raw.get("description", ""),
        topics=topics,
    )


def load_all_subjects(plans_dir: Path) -> list[Subject]:
    subjects = []
    for yaml_file in sorted(plans_dir.glob("*.yaml")):
        subjects.append(load_subject(yaml_file))
    return sorted(subjects, key=lambda s: s.title)


def get_all_topic_ids(subject: Subject) -> list[str]:
    ids: list[str] = []

    def _collect(topics: list[Topic]) -> None:
        for topic in topics:
            ids.append(topic.id)
            _collect(topic.subtopics)

    _collect(subject.topics)
    return ids


def default_plans_dir() -> Path:
    """Directory holding the bundled default YAML curricula."""
    return Path(__file__).parent / "plans"
