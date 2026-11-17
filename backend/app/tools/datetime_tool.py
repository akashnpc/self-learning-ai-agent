"""Date and time utilities."""

from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator

from app.tools.base import StrictArgs, Tool, ToolContext, ToolResult, ToolValidationError


class DateTimeArgs(StrictArgs):
    operation: Literal["now", "weekday", "add_days", "days_between"] = Field(
        description=(
            "now: current date/time in `timezone`. weekday: day of week for `date`. "
            "add_days: `date` (default today) plus `days`. days_between: days from `date` to `other_date`."
        )
    )
    timezone: str = Field(default="UTC", max_length=64, description="IANA timezone, e.g. 'Europe/Paris'")
    date: str | None = Field(default=None, description="ISO date YYYY-MM-DD")
    other_date: str | None = Field(default=None, description="ISO date YYYY-MM-DD (days_between only)")
    days: int | None = Field(default=None, ge=-36500, le=36500, description="Days to add (add_days only)")

    @model_validator(mode="after")
    def _check_required(self) -> "DateTimeArgs":
        needs = {
            "weekday": ["date"],
            "add_days": ["days"],
            "days_between": ["date", "other_date"],
        }.get(self.operation, [])
        missing = [f for f in needs if getattr(self, f) is None]
        if missing:
            raise ValueError(f"operation '{self.operation}' requires: {', '.join(missing)}")
        return self


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise ToolValidationError(f"'{value[:30]}' is not a valid ISO date (YYYY-MM-DD)") from None


def _run(args: DateTimeArgs, ctx: ToolContext) -> ToolResult:
    try:
        tz = ZoneInfo(args.timezone)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise ToolValidationError(f"Unknown timezone '{args.timezone[:40]}'") from None
    now = ctx.now().astimezone(tz)

    if args.operation == "now":
        data = {
            "iso": now.isoformat(timespec="seconds"),
            "date": now.date().isoformat(),
            "time": now.strftime("%H:%M:%S"),
            "weekday": now.strftime("%A"),
            "timezone": args.timezone,
        }
        return ToolResult(data, f"Now in {args.timezone}: {data['weekday']} {data['date']} {data['time']}")

    if args.operation == "weekday":
        d = _parse_date(args.date)  # type: ignore[arg-type]
        return ToolResult({"date": d.isoformat(), "weekday": d.strftime("%A")}, f"{d.isoformat()} is a {d.strftime('%A')}")

    if args.operation == "add_days":
        start = _parse_date(args.date) if args.date else now.date()
        result = start + timedelta(days=args.days or 0)
        return ToolResult(
            {"start": start.isoformat(), "days": args.days, "result": result.isoformat(), "weekday": result.strftime("%A")},
            f"{start.isoformat()} {args.days:+d} days = {result.isoformat()} ({result.strftime('%A')})",
        )

    start, end = _parse_date(args.date), _parse_date(args.other_date)  # type: ignore[arg-type]
    delta = (end - start).days
    return ToolResult(
        {"from": start.isoformat(), "to": end.isoformat(), "days": delta},
        f"{delta} days from {start.isoformat()} to {end.isoformat()}",
    )


datetime_tool = Tool(
    name="datetime",
    description="Get the current date/time, the weekday of a date, add days to a date, or count days between two dates.",
    args_model=DateTimeArgs,
    handler=_run,
)
