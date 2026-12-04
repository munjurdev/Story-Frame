from datetime import datetime
from uuid import UUID

from django.utils import timezone


def utc_now() -> datetime:
    return timezone.now().replace(microsecond=0)


def normalize_record(record: dict) -> dict:
    normalized = {}
    for key, value in record.items():
        if isinstance(value, datetime):
            value = value.isoformat(timespec="seconds")
        elif isinstance(value, UUID):
            value = str(value)
        elif isinstance(value, bool):
            value = int(value)
        normalized[key] = value
    return normalized


def model_record(instance) -> dict:
    record = {
        field.attname: getattr(instance, field.attname)
        for field in instance._meta.concrete_fields
    }
    return normalize_record(record)
