import uuid


def new_id(prefix: str) -> str:
    """Short, human-readable reference id, e.g. WO-3F9A1C2B (read back to technicians by voice)."""
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"
