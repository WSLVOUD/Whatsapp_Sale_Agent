from datetime import datetime, timedelta, timezone

BUSINESS_TIMEZONE = timezone(timedelta(hours=8))


def business_now() -> datetime:
    return datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None)


def business_from_timestamp(timestamp: int | float) -> datetime:
    return datetime.fromtimestamp(timestamp, BUSINESS_TIMEZONE).replace(tzinfo=None)
