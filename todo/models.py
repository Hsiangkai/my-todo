from dataclasses import dataclass
from typing import Optional


@dataclass
class Project:
    id: Optional[int]
    name: str
    desc: Optional[str]


@dataclass
class Task:
    id: Optional[int]
    project_id: Optional[int]
    parent_id: Optional[int]
    title: str
    notes: Optional[str]
    status: str
    priority: int
    due_date: Optional[str]
    recur_pattern: Optional[str]
    recur_anchor_id: Optional[int]
    period_start: Optional[str]
    period_end: Optional[str]
    gcal_event_id: Optional[str]
    focused: bool
    created_at: Optional[str]
    updated_at: Optional[str]
    url: Optional[str] = None
    task_type: Optional[str] = None
    est_minutes: Optional[int] = None
    external_id: Optional[str] = None
    completed_at: Optional[str] = None


@dataclass
class TimeEntry:
    id: Optional[int]
    task_id: int
    started_at: str
    stopped_at: Optional[str]
    duration_s: Optional[int]


@dataclass
class ActiveSession:
    task_id: int
    started_at: str
