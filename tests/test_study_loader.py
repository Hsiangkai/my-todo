import textwrap
from pathlib import Path

import pytest

from todo.study.loader import load_subject, load_all_subjects, get_all_topic_ids
from todo.study.models import Subject, Topic


MINIMAL_YAML = textwrap.dedent("""\
    subject: Test Subject
    id: test
    description: A test
    topics:
      - id: test.alpha
        title: Alpha
        estimated_days: 3
        subtopics:
          - id: test.alpha.one
            title: Alpha One
            estimated_days: 1
      - id: test.beta
        title: Beta
        estimated_days: 5
""")


def _sample_subject() -> Subject:
    return Subject(
        id="test", title="Test Subject", description="x",
        topics=[
            Topic(id="test.a", title="A", estimated_days=2, subtopics=[
                Topic(id="test.a.1", title="A1", estimated_days=1),
                Topic(id="test.a.2", title="A2", estimated_days=1),
            ]),
            Topic(id="test.b", title="B", estimated_days=3),
        ],
    )


def test_load_subject_valid(tmp_path: Path) -> None:
    yaml_file = tmp_path / "test.yaml"
    yaml_file.write_text(MINIMAL_YAML)
    subject = load_subject(yaml_file)
    assert isinstance(subject, Subject)
    assert subject.id == "test"
    assert subject.title == "Test Subject"
    assert len(subject.topics) == 2
    assert subject.topics[0].subtopics[0].id == "test.alpha.one"


def test_load_subject_missing_id(tmp_path: Path) -> None:
    yaml_file = tmp_path / "bad.yaml"
    yaml_file.write_text("subject: No ID\ndescription: x\ntopics: []\n")
    with pytest.raises(ValueError, match="id"):
        load_subject(yaml_file)


def test_load_topic_missing_estimated_days(tmp_path: Path) -> None:
    yaml_file = tmp_path / "bad.yaml"
    yaml_file.write_text(
        "subject: S\nid: s\ndescription: d\ntopics:\n  - id: s.t\n    title: T\n"
    )
    with pytest.raises(ValueError, match="estimated_days"):
        load_subject(yaml_file)


def test_load_all_subjects_empty(tmp_path: Path) -> None:
    assert load_all_subjects(tmp_path) == []


def test_load_all_subjects_sorted(tmp_path: Path) -> None:
    (tmp_path / "z.yaml").write_text("subject: ZZZ\nid: z\ndescription: z\ntopics: []\n")
    (tmp_path / "a.yaml").write_text("subject: AAA\nid: a\ndescription: a\ntopics: []\n")
    subjects = load_all_subjects(tmp_path)
    assert [s.title for s in subjects] == ["AAA", "ZZZ"]


def test_get_all_topic_ids_traverses_tree() -> None:
    ids = get_all_topic_ids(_sample_subject())
    assert ids == ["test.a", "test.a.1", "test.a.2", "test.b"]
