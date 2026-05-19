from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from app.database.db import Base


def utc_now():
    return datetime.now(timezone.utc)


class Video(Base):
    __tablename__ = "videos"

    id = Column(Integer, primary_key=True)
    filename = Column(String, nullable=False)
    original_name = Column(String, nullable=False)
    filepath = Column(String, nullable=False)
    width = Column(Integer)
    height = Column(Integer)
    fps = Column(Float)
    duration_sec = Column(Float)
    frame_count = Column(Integer)
    first_frame_path = Column(String)
    uploaded_at = Column(DateTime, default=utc_now)


class Analysis(Base):
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, nullable=False)
    status = Column(String, default="pending")
    status_message = Column(String, default="Laukiama")
    progress = Column(Float, default=0.0)
    error_message = Column(String)

    check_helmet = Column(Boolean, default=False)
    check_vest = Column(Boolean, default=False)
    check_zone = Column(Boolean, default=False)
    zone_time_limit_sec = Column(Integer, default=2)
    save_annotated = Column(Boolean, default=False)
    zones_json = Column(Text, default="[]")

    analysis_fps = Column(Float)
    analysis_width = Column(Integer)
    analysis_height = Column(Integer)
    analysis_duration_sec = Column(Float)
    annotated_video_path = Column(String)

    total_violations = Column(Integer, default=0)
    helmet_violations = Column(Integer, default=0)
    vest_violations = Column(Integer, default=0)
    zone_violations = Column(Integer, default=0)

    created_at = Column(DateTime, default=utc_now)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)


class Violation(Base):
    __tablename__ = "violations"

    id = Column(Integer, primary_key=True)
    analysis_id = Column(Integer, nullable=False)
    violation_type = Column(String, nullable=False)
    track_id = Column(Integer, nullable=False)
    start_time_sec = Column(Float, nullable=False)
    end_time_sec = Column(Float, nullable=False)
    duration_sec = Column(Float, nullable=False)
    description = Column(String)
