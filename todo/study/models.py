from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Topic:
    id: str
    title: str
    estimated_days: int
    subtopics: list[Topic] = field(default_factory=list)
    description: list[str] = field(default_factory=list)

    @property
    def is_leaf(self) -> bool:
        return len(self.subtopics) == 0


@dataclass
class Subject:
    id: str
    title: str
    description: str
    topics: list[Topic] = field(default_factory=list)


@dataclass
class Progress:
    topic_id: str
    subject_id: str
    status: str  # 'pending' | 'in_progress' | 'done'
    last_studied_at: Optional[str]
    times_studied: int
    notes: Optional[str]
    created_at: str
    updated_at: str
    session_started_at: Optional[str] = None


@dataclass
class StudyHistory:
    id: int
    topic_id: str
    round_num: int
    started_at: str
    finished_at: str
    days_spent: float
    notes_snapshot: Optional[str]


@dataclass
class TopicStats:
    topic_id: str
    status: str
    rounds_completed: int
    total_days_spent: float
    avg_days_per_round: float
    estimated_days: int
    efficiency_ratio: Optional[float]
    last_started_at: Optional[str]
    last_finished_at: Optional[str]
    current_session_days: float


@dataclass
class TopicWithProgress:
    id: str
    title: str
    estimated_days: int
    subtopics: list[Topic] = field(default_factory=list)
    description: list[str] = field(default_factory=list)
    status: str = "pending"
    last_studied_at: Optional[str] = None
    times_studied: int = 0
    notes: Optional[str] = None
    session_started_at: Optional[str] = None

    @property
    def is_leaf(self) -> bool:
        return len(self.subtopics) == 0

    @classmethod
    def from_topic(
        cls, topic: Topic, progress: Optional[Progress] = None
    ) -> TopicWithProgress:
        twp = cls(
            id=topic.id,
            title=topic.title,
            estimated_days=topic.estimated_days,
            subtopics=topic.subtopics,
            description=topic.description,
        )
        if progress is not None:
            twp.status = progress.status
            twp.last_studied_at = progress.last_studied_at
            twp.times_studied = progress.times_studied
            twp.notes = progress.notes
            twp.session_started_at = progress.session_started_at
        return twp
