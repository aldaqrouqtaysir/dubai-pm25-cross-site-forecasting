"""OpenAQ sensor identity, provenance, timestamp, and context-data gate.

This module prepares community-operated low-cost sensor readings for later
scientific review. It does not create forecasting features, train models, or
produce experimental results.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import random
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd


API_BASE_URL = "https://api.openaq.org/v3"
START_UTC = "2025-10-01T00:00:00Z"
END_UTC = "2026-07-28T00:00:00Z"
PAGE_LIMIT = 1_000
REQUEST_TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 4
TRANSIENT_HTTP_STATUSES = {500, 502, 503, 504}

LOCATIONS = {
    "Dubai Motor City": 3099020,
    "Serena": 3092518,
    "Dubai Silicon Oasis": 5531836,
    "The Greens": 5774561,
}

PARAMETER_ALIASES = {
    "pm25": {
        "pm25",
        "pm25massconcentration",
        "particulatematter25",
        "particulatematterlessthan25micrometers",
    },
    "relative_humidity": {
        "relativehumidity",
        "humidity",
        "rh",
    },
    "temperature": {
        "temperature",
        "airtemperature",
        "temp",
    },
}

RAW_COLUMNS = [
    "location_id",
    "location_name",
    "sensor_id",
    "parameter_id",
    "parameter_name",
    "canonical_parameter",
    "units",
    "period_start_utc",
    "period_end_utc",
    "timestamp_utc",
    "value",
    "flag_has_flags",
    "flag_information",
    "retrieval_timestamp_utc",
]

PROCESSED_COLUMNS = [
    "location_id",
    "location_name",
    "timestamp_utc",
    "timestamp_dubai",
    "pm25",
    "relative_humidity",
    "temperature",
    "pm25_sensor_id",
    "humidity_sensor_id",
    "temperature_sensor_id",
    "qc_zero_flatline",
    "qc_duplicate",
    "qc_missing",
    "qc_other",
]


class DataGateError(RuntimeError):
    """Safe base error for the data gate."""


class ManualReviewRequired(DataGateError):
    """Raised when the program must not make a silent scientific decision."""


def redact_text(value: Any, secret: str | None) -> str:
    """Return text with the API key removed wherever it appears."""
    text = str(value)
    if secret:
        text = text.replace(secret, "[REDACTED]")
    return text


def get_api_key(
    environ: Mapping[str, str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
) -> str:
    """Read the key from the environment or a hidden interactive prompt."""
    environment = os.environ if environ is None else environ
    key = environment.get("OPENAQ_API_KEY", "").strip()
    if not key:
        key = prompt("OpenAQ API key (input hidden): ").strip()
    if not key:
        raise DataGateError("An OpenAQ API key is required.")
    return key


def _normalise_name(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).lower()
    text = text.replace("₂", "2").replace("₅", "5")
    return "".join(character for character in text if character.isalnum())


def _nested_utc(value: Any) -> Any:
    return value.get("utc") if isinstance(value, Mapping) else None


def parse_utc(value: Any, field_name: str) -> pd.Timestamp:
    if not isinstance(value, str) or not value.strip():
        raise ManualReviewRequired(f"Missing {field_name}; manual review required.")
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as error:
        raise ManualReviewRequired(
            f"Malformed {field_name}; manual review required."
        ) from error
    if timestamp.tzinfo is None:
        raise ManualReviewRequired(
            f"{field_name} has no UTC offset; manual review required."
        )
    return timestamp.tz_convert("UTC")


def parse_hourly_result(result: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an OpenAQ hour and use the exclusive interval end as timestamp."""
    if not isinstance(result, Mapping):
        raise ManualReviewRequired("Malformed hourly result; manual review required.")
    period = result.get("period")
    if not isinstance(period, Mapping):
        raise ManualReviewRequired("Hourly period is absent; manual review required.")
    start = parse_utc(_nested_utc(period.get("datetimeFrom")), "period.datetimeFrom.utc")
    end = parse_utc(_nested_utc(period.get("datetimeTo")), "period.datetimeTo.utc")
    if end <= start:
        raise ManualReviewRequired("Hourly period is reversed or empty.")
    if end - start != pd.Timedelta(hours=1):
        raise ManualReviewRequired("Hourly period is not exactly one hour.")

    parameter = result.get("parameter")
    if not isinstance(parameter, Mapping):
        raise ManualReviewRequired("Hourly parameter metadata is absent.")
    flag_info = result.get("flagInfo")
    flag_info = flag_info if isinstance(flag_info, Mapping) else {}
    return {
        "parameter_id": parameter.get("id"),
        "parameter_name": parameter.get("name"),
        "units": parameter.get("units"),
        "period_start_utc": start,
        "period_end_utc": end,
        "timestamp_utc": end,
        "value": result.get("value"),
        "flag_has_flags": bool(flag_info.get("hasFlags", False)),
        "flag_information": json.dumps(flag_info, sort_keys=True, separators=(",", ":")),
    }


def describe_sensor(sensor: Mapping[str, Any]) -> dict[str, Any]:
    parameter = sensor.get("parameter")
    parameter = parameter if isinstance(parameter, Mapping) else {}
    coverage = sensor.get("coverage")
    return {
        "sensor_id": sensor.get("id"),
        "sensor_name": sensor.get("name"),
        "parameter_id": parameter.get("id"),
        "parameter_name": parameter.get("name"),
        "display_name": parameter.get("displayName"),
        "units": parameter.get("units"),
        "first_timestamp": _nested_utc(sensor.get("datetimeFirst")),
        "last_timestamp": _nested_utc(sensor.get("datetimeLast")),
        "coverage_metadata": coverage if isinstance(coverage, Mapping) else None,
        "coverage_metadata_interpretation": interpret_coverage_metadata(coverage),
    }


def interpret_coverage_metadata(coverage: Any) -> str:
    """Label API lifetime coverage without treating it as study coverage."""
    if not isinstance(coverage, Mapping):
        return "coverage_metadata_absent"
    percentages = []
    for key in ("percentCoverage", "percentComplete"):
        value = coverage.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            percentages.append(float(value))
    if any(not math.isfinite(value) or value < 0 or value > 100 for value in percentages):
        return "non_interpretable_metadata_percentage_outside_0_100"
    if percentages:
        return "api_lifetime_metadata_not_study_period_coverage"
    return "coverage_metadata_has_no_percentage"


def serialise_coverage_metadata(sensor: Mapping[str, Any]) -> str:
    coverage = sensor.get("coverage")
    return json.dumps(
        {
            "interpretation": interpret_coverage_metadata(coverage),
            "raw": coverage if isinstance(coverage, Mapping) else None,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def sensor_candidates(
    sensors: Sequence[Mapping[str, Any]], canonical_parameter: str
) -> list[Mapping[str, Any]]:
    aliases = PARAMETER_ALIASES[canonical_parameter]
    matches = []
    for sensor in sensors:
        parameter = sensor.get("parameter")
        if not isinstance(parameter, Mapping):
            continue
        names = {
            _normalise_name(parameter.get("name")),
            _normalise_name(parameter.get("displayName")),
        }
        if aliases.intersection(names):
            matches.append(sensor)
    return matches


def select_sensor(
    sensors: Sequence[Mapping[str, Any]],
    canonical_parameter: str,
    *,
    location_name: str = "location",
    reporter: Callable[[str], None] = print,
) -> Mapping[str, Any]:
    """Select only when exact parameter metadata yields one candidate."""
    candidates = sensor_candidates(sensors, canonical_parameter)
    public_candidates = [describe_sensor(sensor) for sensor in candidates]
    reporter(
        f"{location_name} {canonical_parameter} candidates: "
        f"{json.dumps(public_candidates, sort_keys=True, default=str)}"
    )
    if not candidates:
        raise ManualReviewRequired(
            f"No {canonical_parameter} sensor candidate at {location_name}."
        )
    if len(candidates) > 1:
        raise ManualReviewRequired(
            f"Multiple {canonical_parameter} sensor candidates at {location_name}."
        )
    return candidates[0]


def validate_selected_units(
    selections: Mapping[int, Mapping[str, Mapping[str, Any]]]
) -> None:
    """Stop when selected metadata omit units or disagree across sites."""
    for canonical_parameter in ("pm25", "relative_humidity", "temperature"):
        units = []
        for location_id, selected in selections.items():
            parameter = selected[canonical_parameter].get("parameter")
            parameter = parameter if isinstance(parameter, Mapping) else {}
            unit = parameter.get("units")
            if not isinstance(unit, str) or not unit.strip():
                raise ManualReviewRequired(
                    f"Missing {canonical_parameter} units at location {location_id}."
                )
            normalised = _normalise_name(
                unit.replace("μ", "u").replace("µ", "u").replace("³", "3").replace("°", "")
            )
            units.append((location_id, unit, normalised))
        if len({normalised for _, _, normalised in units}) != 1:
            public = [{"location_id": item[0], "units": item[1]} for item in units]
            raise ManualReviewRequired(
                f"Inconsistent {canonical_parameter} units: {json.dumps(public)}"
            )


def validate_hourly_parameter_metadata(
    parsed: Mapping[str, Any],
    selected_sensor: Mapping[str, Any],
) -> None:
    """Require hourly parameter identity to match discovered sensor metadata."""
    selected = selected_sensor.get("parameter")
    selected = selected if isinstance(selected, Mapping) else {}
    comparisons = {
        "parameter ID": (parsed.get("parameter_id"), selected.get("id")),
        "parameter name": (parsed.get("parameter_name"), selected.get("name")),
        "units": (parsed.get("units"), selected.get("units")),
    }
    mismatches = [
        label for label, (observed, expected) in comparisons.items() if observed != expected
    ]
    if mismatches:
        raise ManualReviewRequired(
            "Hourly parameter metadata disagrees with the selected sensor for: "
            + ", ".join(mismatches)
            + "."
        )


def _exact_found_count(value: Any) -> int | None:
    """Return exact totals only; threshold strings are intentionally unknown."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _format_utc(timestamp: pd.Timestamp) -> str:
    return timestamp.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class UtcChunk:
    start: str
    end: str

    @property
    def filename_label(self) -> str:
        def compact(value: str) -> str:
            return value.replace("-", "").replace(":", "")

        return f"{compact(self.start)}_{compact(self.end)}"


def calendar_month_chunks(start_utc: str, end_utc: str) -> list[UtcChunk]:
    """Partition an interval into ordered, gap-free UTC calendar-month chunks."""
    start = parse_utc(start_utc, "retrieval start")
    end = parse_utc(end_utc, "retrieval end")
    if end <= start:
        raise ValueError("Retrieval end must be later than retrieval start.")
    chunks: list[UtcChunk] = []
    cursor = start
    while cursor < end:
        if cursor.month == 12:
            next_month = pd.Timestamp(
                year=cursor.year + 1, month=1, day=1, tz="UTC"
            )
        else:
            next_month = pd.Timestamp(
                year=cursor.year, month=cursor.month + 1, day=1, tz="UTC"
            )
        chunk_end = min(next_month, end)
        chunks.append(UtcChunk(_format_utc(cursor), _format_utc(chunk_end)))
        cursor = chunk_end
    return chunks


@dataclass
class OpenAQClient:
    """Small bounded OpenAQ v3 client that never exposes its API key."""

    api_key: str = field(repr=False)
    base_url: str = API_BASE_URL
    timeout: int = REQUEST_TIMEOUT_SECONDS
    max_attempts: int = MAX_ATTEMPTS
    opener: Callable[..., Any] = urlopen
    sleeper: Callable[[float], None] = time.sleep
    jitter: Callable[[], float] = random.random

    def _retry_delay(
        self,
        error: HTTPError,
        attempt: int,
        *,
        rate_limited: bool,
    ) -> float:
        headers = error.headers or {}
        retry_after = headers.get("Retry-After")
        reset = headers.get("x-ratelimit-reset") if rate_limited else None
        header_value = retry_after or reset
        try:
            header_delay = float(header_value) if header_value is not None else None
        except (TypeError, ValueError):
            header_delay = None
        if header_delay is not None and 0 <= header_delay <= 120:
            base = header_delay
        else:
            base = float(2 ** (attempt - 1))
        return max(0.25, min(base + (self.jitter() * 0.25), 120.0))

    def _safe_failure_message(
        self,
        *,
        path: str,
        status: int | str,
        attempt: int,
        context: Mapping[str, Any] | None,
    ) -> str:
        fields: list[tuple[str, Any]] = [
            ("endpoint", path),
            ("status", status),
            ("attempt", f"{attempt}/{self.max_attempts}"),
        ]
        for key in (
            "stage",
            "sensor_id",
            "location_name",
            "parameter_name",
            "chunk_start",
            "chunk_end",
            "page",
        ):
            if context and context.get(key) is not None:
                fields.append((key, context[key]))
        rendered = ", ".join(
            f"{key}={redact_text(value, self.api_key)}" for key, value in fields
        )
        return f"OpenAQ request failed after bounded attempts ({rendered})."

    def _request_json(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        query = urlencode(params or {})
        url = f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        if query:
            url = f"{url}?{query}"
        request = Request(url, headers={"X-API-Key": self.api_key, "Accept": "application/json"})

        for attempt in range(1, self.max_attempts + 1):
            try:
                with self.opener(request, timeout=self.timeout) as response:
                    raw = response.read()
                    try:
                        payload = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as error:
                        raise DataGateError(
                            "OpenAQ returned malformed JSON; response content was not logged. "
                            + self._safe_failure_message(
                                path=path,
                                status="malformed_json",
                                attempt=attempt,
                                context=context,
                            )
                        ) from error
                    if not isinstance(payload, dict):
                        raise DataGateError(
                            "OpenAQ returned a malformed response object. "
                            + self._safe_failure_message(
                                path=path,
                                status="malformed_response",
                                attempt=attempt,
                                context=context,
                            )
                        )
                    if not isinstance(payload.get("results"), list):
                        raise DataGateError(
                            "OpenAQ response has no results list. "
                            + self._safe_failure_message(
                                path=path,
                                status="missing_results",
                                attempt=attempt,
                                context=context,
                            )
                        )
                    return payload
            except HTTPError as error:
                status = error.code
                retryable = status == 429 or status in TRANSIENT_HTTP_STATUSES
                if retryable and attempt < self.max_attempts:
                    self.sleeper(
                        self._retry_delay(
                            error, attempt, rate_limited=status == 429
                        )
                    )
                    continue
                messages = {
                    401: "OpenAQ rejected authentication (401). Check or rotate the API key.",
                    403: "OpenAQ denied access (403). Check account permissions and rate policy.",
                    404: "OpenAQ resource not found (404). Verify location and discovered sensor IDs.",
                    422: "OpenAQ rejected request parameters (422). Review the sanitized request context.",
                    429: "OpenAQ rate limit remained exceeded after bounded retries (429).",
                }
                prefix = messages.get(status)
                detail = self._safe_failure_message(
                    path=path,
                    status=status,
                    attempt=attempt,
                    context=context,
                )
                raise DataGateError(f"{prefix} {detail}" if prefix else detail) from None
            except (URLError, TimeoutError, OSError) as error:
                if attempt < self.max_attempts:
                    self.sleeper(
                        min(float(2 ** (attempt - 1)) + (self.jitter() * 0.25), 120.0)
                    )
                    continue
                raise DataGateError(
                    self._safe_failure_message(
                        path=path,
                        status=redact_text(type(error).__name__, self.api_key),
                        attempt=attempt,
                        context=context,
                    )
                ) from None
        raise DataGateError("OpenAQ request exhausted its bounded attempt limit.")

    def paginate(
        self,
        path: str,
        params: Mapping[str, Any] | None = None,
        page_sink: Callable[[int, Mapping[str, Any]], None] | None = None,
        max_pages: int = 10_000,
        context: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        all_results: list[dict[str, Any]] = []
        page = 1
        while page <= max_pages:
            page_params = dict(params or {})
            page_params.update({"limit": PAGE_LIMIT, "page": page})
            page_context = dict(context or {})
            page_context["page"] = page
            payload = self._request_json(path, page_params, page_context)
            if page_sink:
                page_sink(page, payload)
            results = payload["results"]
            all_results.extend(results)
            meta = payload.get("meta")
            meta = meta if isinstance(meta, Mapping) else {}
            found = _exact_found_count(meta.get("found"))
            if not results or len(results) < PAGE_LIMIT:
                break
            if found is not None and len(all_results) >= found:
                break
            page += 1
        else:
            raise DataGateError("Pagination exceeded its safety page limit.")
        return all_results


def get_location_sensors(
    client: OpenAQClient,
    location_id: int,
    response_sink: Callable[[Mapping[str, Any]], None] | None = None,
    context: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve the location-sensor collection once, without page parameters."""
    payload = client._request_json(
        f"locations/{location_id}/sensors", context=context
    )
    results = payload.get("results")
    if not isinstance(results, list):
        raise DataGateError("OpenAQ sensor-discovery response has no results list.")
    if response_sink:
        response_sink(payload)
    return results


def resolve_duplicates(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep identical duplicates once; replace conflicting values with missing."""
    required = {"location_id", "canonical_parameter", "timestamp_utc", "value"}
    if not required.issubset(frame.columns):
        raise ValueError(f"Duplicate input missing columns: {sorted(required - set(frame.columns))}")
    rows: list[dict[str, Any]] = []
    keys = ["location_id", "canonical_parameter", "timestamp_utc"]
    for _, group in frame.groupby(keys, dropna=False, sort=True):
        first = group.iloc[0].to_dict()
        numeric = pd.to_numeric(group["value"], errors="coerce")
        non_missing = numeric.dropna()
        unique_values = pd.unique(non_missing)
        is_duplicate = len(group) > 1
        is_conflict = len(unique_values) > 1 or (
            non_missing.empty and group["value"].notna().any()
        )
        first["value"] = math.nan if is_conflict else (
            float(unique_values[0]) if len(unique_values) == 1 else math.nan
        )
        first["qc_duplicate"] = bool(is_duplicate)
        first["qc_conflicting_duplicate"] = bool(is_conflict)
        first["duplicate_record_count"] = int(len(group))
        rows.append(first)
    return pd.DataFrame(rows)


def _consecutive_run_mask(
    values: pd.Series, predicate: pd.Series, minimum_length: int
) -> pd.Series:
    timestamps = pd.to_datetime(values.index, utc=True)
    gaps = pd.Series(timestamps, index=values.index).diff().ne(pd.Timedelta(hours=1))
    groups = (gaps | ~predicate | ~predicate.shift(fill_value=False)).cumsum()
    lengths = predicate.groupby(groups).transform("sum")
    return predicate & lengths.ge(minimum_length)


def detect_zero_flatlines(series: pd.Series, minimum_length: int = 3) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return _consecutive_run_mask(numeric, numeric.eq(0), minimum_length).astype(bool)


def flag_relative_humidity(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return (numeric.notna() & ((numeric < 0) | (numeric > 100))).astype(bool)


def _longest_true_run(mask: Iterable[bool]) -> int:
    longest = current = 0
    for value in mask:
        current = current + 1 if bool(value) else 0
        longest = max(longest, current)
    return longest


def _reason_codes(
    index: pd.Index,
    *,
    conflicting_duplicate: pd.Series,
    negative_pm25: pd.Series,
    invalid_relative_humidity: pd.Series,
    nonfinite_temperature: pd.Series,
) -> pd.Series:
    ordered = [
        ("conflicting_duplicate", conflicting_duplicate),
        ("negative_pm25", negative_pm25),
        ("invalid_relative_humidity", invalid_relative_humidity),
        ("nonfinite_temperature", nonfinite_temperature),
    ]
    aligned = [
        (reason, mask.reindex(index, fill_value=False).to_numpy(dtype=bool))
        for reason, mask in ordered
    ]
    values = []
    for position in range(len(index)):
        values.append(
            ";".join(
                reason
                for reason, mask in aligned
                if bool(mask[position])
            )
        )
    return pd.Series(values, index=index, dtype="string")


def build_processed_table(
    raw_frame: pd.DataFrame,
    selections: Mapping[int, Mapping[str, Mapping[str, Any]]],
    *,
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
) -> pd.DataFrame:
    """Create a complete UTC hourly grid without filling measurement values."""
    resolved = resolve_duplicates(raw_frame)
    start = pd.Timestamp(start_utc)
    end = pd.Timestamp(end_utc)
    hours = pd.date_range(start + pd.Timedelta(hours=1), end, freq="h", tz="UTC")
    output: list[pd.DataFrame] = []

    for location_name, location_id in LOCATIONS.items():
        local = resolved[resolved["location_id"] == location_id].copy()
        wide = local.pivot(
            index="timestamp_utc", columns="canonical_parameter", values="value"
        ).reindex(hours)
        duplicates = local.groupby("timestamp_utc")["qc_duplicate"].any().reindex(
            hours, fill_value=False
        )
        conflicts = local.groupby("timestamp_utc")["qc_conflicting_duplicate"].any().reindex(
            hours, fill_value=False
        )
        for parameter in ("pm25", "relative_humidity", "temperature"):
            if parameter not in wide:
                wide[parameter] = math.nan
            wide[parameter] = pd.to_numeric(wide[parameter], errors="coerce")

        pm_negative = wide["pm25"].notna() & (wide["pm25"] < 0)
        rh_invalid = flag_relative_humidity(wide["relative_humidity"])
        temp_invalid = wide["temperature"].notna() & ~wide["temperature"].map(math.isfinite)
        zero_flatline = detect_zero_flatlines(wide["pm25"])
        reasons = _reason_codes(
            hours,
            conflicting_duplicate=conflicts,
            negative_pm25=pm_negative,
            invalid_relative_humidity=rh_invalid,
            nonfinite_temperature=temp_invalid,
        )
        wide.loc[pm_negative | zero_flatline, "pm25"] = math.nan
        wide.loc[rh_invalid, "relative_humidity"] = math.nan
        wide.loc[temp_invalid, "temperature"] = math.nan

        selected = selections[location_id]
        table = pd.DataFrame(
            {
                "location_id": location_id,
                "location_name": location_name,
                "timestamp_utc": hours,
                "timestamp_dubai": hours.tz_convert("Asia/Dubai"),
                "pm25": wide["pm25"].to_numpy(),
                "relative_humidity": wide["relative_humidity"].to_numpy(),
                "temperature": wide["temperature"].to_numpy(),
                "pm25_sensor_id": selected["pm25"]["id"],
                "humidity_sensor_id": selected["relative_humidity"]["id"],
                "temperature_sensor_id": selected["temperature"]["id"],
                "qc_zero_flatline": zero_flatline.to_numpy(),
                "qc_duplicate": duplicates.to_numpy(),
                "qc_missing": wide[
                    ["pm25", "relative_humidity", "temperature"]
                ].isna().any(axis=1).to_numpy(),
                "qc_other": reasons.to_numpy(),
            }
        )
        output.append(table)
    return pd.concat(output, ignore_index=True)[PROCESSED_COLUMNS]


def _coverage_summary(
    raw_frame: pd.DataFrame,
    *,
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
) -> pd.DataFrame:
    start = pd.Timestamp(start_utc)
    end = pd.Timestamp(end_utc)
    expected_index = pd.date_range(start + pd.Timedelta(hours=1), end, freq="h", tz="UTC")
    expected = len(expected_index)
    records: list[dict[str, Any]] = []
    for (location_id, location_name, parameter), group in raw_frame.groupby(
        ["location_id", "location_name", "canonical_parameter"], sort=True
    ):
        resolved = resolve_duplicates(group)
        resolved_index = pd.to_datetime(resolved["timestamp_utc"], utc=True)
        values = pd.Series(
            resolved["value"].to_numpy(),
            index=resolved_index,
        ).reindex(expected_index)
        numeric = pd.to_numeric(values, errors="coerce")
        raw_observed = pd.Series(expected_index.isin(resolved_index), index=expected_index)
        conflicts = pd.Series(
            resolved["qc_conflicting_duplicate"].to_numpy(), index=resolved_index
        ).reindex(expected_index, fill_value=False)
        zeros = numeric.eq(0)
        suspicious_flatline = (
            detect_zero_flatlines(numeric) if parameter == "pm25" else pd.Series(
                False, index=expected_index
            )
        )
        parameter_invalid = conflicts.copy()
        if parameter == "pm25":
            parameter_invalid |= numeric.notna() & numeric.lt(0)
            parameter_invalid |= suspicious_flatline
        elif parameter == "relative_humidity":
            parameter_invalid |= flag_relative_humidity(numeric)
        elif parameter == "temperature":
            parameter_invalid |= numeric.notna() & ~numeric.map(math.isfinite)
        valid = raw_observed & numeric.notna() & ~parameter_invalid
        duplicate_count = int(resolved["qc_duplicate"].sum())
        conflict_count = int(resolved["qc_conflicting_duplicate"].sum())
        duplicate_records = int(
            group.duplicated(
                ["location_id", "canonical_parameter", "timestamp_utc"], keep=False
            ).sum()
        )
        valid_values = numeric.where(valid)
        finite_distribution = numeric.where(
            numeric.isna() | numeric.map(lambda value: math.isfinite(value))
        )
        records.append(
            {
                "location_id": location_id,
                "location_name": location_name,
                "parameter": parameter,
                "expected_hourly_rows": expected,
                "observed_rows": len(group),
                "unique_timestamps": group["timestamp_utc"].nunique(),
                "duplicate_timestamps": duplicate_count,
                "duplicate_records": duplicate_records,
                "conflicting_duplicates": conflict_count,
                "raw_observed_hours": int(raw_observed.sum()),
                "raw_coverage_percentage": 100 * raw_observed.sum() / expected,
                "valid_after_qc_hours": int(valid.sum()),
                "valid_after_qc_coverage_percentage": 100 * valid.sum() / expected,
                "invalid_value_count": int((raw_observed & ~valid).sum()),
                "suspicious_flatline_hours": int(suspicious_flatline.sum()),
                "first_valid_timestamp": valid_values.first_valid_index(),
                "last_valid_timestamp": valid_values.last_valid_index(),
                "longest_missing_run_hours": _longest_true_run(~valid),
                "negative_values": int((numeric < 0).sum()),
                "exact_zero_count": int(zeros.sum()),
                "longest_exact_zero_run_hours": _longest_true_run(zeros),
                "minimum": finite_distribution.min(),
                "median": finite_distribution.median(),
                "p95": finite_distribution.quantile(0.95),
                "p99": finite_distribution.quantile(0.99),
                "maximum": finite_distribution.max(),
                "unit": group["units"].dropna().iloc[0] if group["units"].notna().any() else None,
                "api_flag_count": int(group["flag_has_flags"].fillna(False).astype(bool).sum()),
            }
        )
    return pd.DataFrame(records)


def _feature_availability_summary(processed: pd.DataFrame) -> pd.DataFrame:
    records = []
    for (location_id, location_name), group in processed.groupby(
        ["location_id", "location_name"], sort=True
    ):
        pm25 = group["pm25"].notna()
        full = group[["pm25", "relative_humidity", "temperature"]].notna().all(axis=1)
        records.append(
            {
                "location_id": location_id,
                "location_name": location_name,
                "expected_hourly_rows": len(group),
                "valid_pm25_hours": int(pm25.sum()),
                "valid_pm25_and_time_context_hours": int(pm25.sum()),
                "valid_full_sensor_context_hours": int(full.sum()),
            }
        )
    return pd.DataFrame(records)


def _metadata_value(record: Mapping[str, Any], key: str, child: str) -> Any:
    value = record.get(key)
    return value.get(child) if isinstance(value, Mapping) else None


def sensor_continuity_record(
    candidates: Sequence[Mapping[str, Any]],
    selected_sensor: Mapping[str, Any] | None,
    *,
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
) -> dict[str, Any]:
    candidate_count = len(candidates)
    if candidate_count > 1:
        status = "multiple_candidates_manual_review"
        covers: bool | None = None
    elif candidate_count == 0 or selected_sensor is None:
        status = "continuity_not_fully_verifiable_from_metadata"
        covers = None
    else:
        first_raw = _nested_utc(selected_sensor.get("datetimeFirst"))
        last_raw = _nested_utc(selected_sensor.get("datetimeLast"))
        try:
            first = parse_utc(first_raw, "sensor datetimeFirst.utc")
            last = parse_utc(last_raw, "sensor datetimeLast.utc")
        except ManualReviewRequired:
            status = "continuity_not_fully_verifiable_from_metadata"
            covers = None
        else:
            covers = first <= pd.Timestamp(start_utc) and last >= pd.Timestamp(end_utc)
            status = (
                "single_candidate_covers_requested_period"
                if covers
                else "single_candidate_partial_period_manual_review"
            )
    return {
        "candidate_count": candidate_count,
        "selected_sensor_id": (
            selected_sensor.get("id") if selected_sensor is not None else None
        ),
        "selected_sensor_first_timestamp": (
            _nested_utc(selected_sensor.get("datetimeFirst"))
            if selected_sensor is not None
            else None
        ),
        "selected_sensor_last_timestamp": (
            _nested_utc(selected_sensor.get("datetimeLast"))
            if selected_sensor is not None
            else None
        ),
        "selected_sensor_covers_requested_period": covers,
        "continuity_status": status,
    }


def _normalise_licences(location: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_licences = location.get("licenses")
    raw_licences = raw_licences if isinstance(raw_licences, list) else []
    records = []
    for licence in raw_licences:
        if not isinstance(licence, Mapping):
            continue
        attribution = licence.get("attribution")
        attribution = attribution if isinstance(attribution, Mapping) else {}
        records.append(
            {
                "id": licence.get("id"),
                "name": licence.get("name"),
                "attribution_name": attribution.get("name"),
                "attribution_url": attribution.get("url"),
                "dateFrom": licence.get("dateFrom"),
                "dateTo": licence.get("dateTo"),
            }
        )
    return sorted(
        records,
        key=lambda item: (
            str(item.get("dateFrom") or ""),
            str(item.get("dateTo") or ""),
            str(item.get("id") or ""),
            str(item.get("name") or ""),
        ),
    )


def _licence_overlaps(
    licence: Mapping[str, Any],
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
) -> bool:
    study_start = pd.Timestamp(start_utc).date()
    study_end = pd.Timestamp(end_utc).date()
    try:
        licence_start = (
            pd.Timestamp(licence["dateFrom"]).date() if licence.get("dateFrom") else None
        )
        licence_end = (
            pd.Timestamp(licence["dateTo"]).date() if licence.get("dateTo") else None
        )
    except (TypeError, ValueError):
        return False
    return (
        (licence_start is None or licence_start <= study_end)
        and (licence_end is None or licence_end >= study_start)
    )


def licence_record(location: Mapping[str, Any]) -> dict[str, Any]:
    licences = _normalise_licences(location)
    overlapping = [licence for licence in licences if _licence_overlaps(licence)]
    signatures = {
        (
            item.get("id"),
            item.get("name"),
            item.get("attribution_name"),
            item.get("attribution_url"),
        )
        for item in overlapping
    }
    if not licences:
        status = "no_licence_manual_review"
    elif not overlapping:
        status = "no_overlapping_licence_manual_review"
    elif len(signatures) > 1:
        status = "multiple_conflicting_overlapping_licences_manual_review"
    else:
        status = "single_effective_licence"
    return {
        "licences_json": json.dumps(
            licences, sort_keys=True, separators=(",", ":"), default=str
        ),
        "overlapping_licence_ids": "|".join(
            str(item.get("id")) for item in overlapping
        ),
        "overlapping_licence_count": len(overlapping),
        "licence_status": status,
    }


def build_provenance_rows(
    locations: Mapping[int, Mapping[str, Any]],
    selections: Mapping[int, Mapping[str, Mapping[str, Any]]],
    inventories: Mapping[int, Sequence[Mapping[str, Any]]],
    retrieval_timestamp: str,
    run_id: str,
) -> pd.DataFrame:
    rows = []
    for location_id, location in locations.items():
        coordinates = location.get("coordinates")
        coordinates = coordinates if isinstance(coordinates, Mapping) else {}
        instruments = location.get("instruments")
        instruments = instruments if isinstance(instruments, list) else []
        selected = selections[location_id]
        continuity = {}
        for parameter in ("pm25", "relative_humidity", "temperature"):
            candidates = sensor_candidates(inventories[location_id], parameter)
            continuity[parameter] = sensor_continuity_record(
                candidates, selected.get(parameter)
            )
        rows.append(
            {
                "run_id": run_id,
                "location_id": location_id,
                "name": location.get("name"),
                "locality": location.get("locality"),
                "latitude": coordinates.get("latitude"),
                "longitude": coordinates.get("longitude"),
                "timezone": location.get("timezone"),
                "is_mobile": location.get("isMobile"),
                "is_monitor_metadata_flag": location.get("isMonitor"),
                "instrument_names": "|".join(
                    str(item.get("name")) for item in instruments if isinstance(item, Mapping)
                ),
                "owner_id": _metadata_value(location, "owner", "id"),
                "owner_name": _metadata_value(location, "owner", "name"),
                "provider_id": _metadata_value(location, "provider", "id"),
                "provider_name": _metadata_value(location, "provider", "name"),
                **licence_record(location),
                "location_first_timestamp": _nested_utc(location.get("datetimeFirst")),
                "location_last_timestamp": _nested_utc(location.get("datetimeLast")),
                "pm25_sensor_id": selected["pm25"].get("id"),
                "humidity_sensor_id": selected["relative_humidity"].get("id"),
                "temperature_sensor_id": selected["temperature"].get("id"),
                "pm25_units": selected["pm25"].get("parameter", {}).get("units"),
                "humidity_units": selected["relative_humidity"].get("parameter", {}).get("units"),
                "temperature_units": selected["temperature"].get("parameter", {}).get("units"),
                "pm25_sensor_first_timestamp": _nested_utc(
                    selected["pm25"].get("datetimeFirst")
                ),
                "pm25_sensor_last_timestamp": _nested_utc(
                    selected["pm25"].get("datetimeLast")
                ),
                "humidity_sensor_first_timestamp": _nested_utc(
                    selected["relative_humidity"].get("datetimeFirst")
                ),
                "humidity_sensor_last_timestamp": _nested_utc(
                    selected["relative_humidity"].get("datetimeLast")
                ),
                "temperature_sensor_first_timestamp": _nested_utc(
                    selected["temperature"].get("datetimeFirst")
                ),
                "temperature_sensor_last_timestamp": _nested_utc(
                    selected["temperature"].get("datetimeLast")
                ),
                "pm25_coverage_metadata": serialise_coverage_metadata(
                    selected["pm25"]
                ),
                "humidity_coverage_metadata": serialise_coverage_metadata(
                    selected["relative_humidity"]
                ),
                "temperature_coverage_metadata": serialise_coverage_metadata(
                    selected["temperature"]
                ),
                "pm25_candidate_count": continuity["pm25"]["candidate_count"],
                "pm25_covers_requested_period": continuity["pm25"][
                    "selected_sensor_covers_requested_period"
                ],
                "pm25_continuity_status": continuity["pm25"]["continuity_status"],
                "humidity_candidate_count": continuity["relative_humidity"][
                    "candidate_count"
                ],
                "humidity_covers_requested_period": continuity["relative_humidity"][
                    "selected_sensor_covers_requested_period"
                ],
                "humidity_continuity_status": continuity["relative_humidity"][
                    "continuity_status"
                ],
                "temperature_candidate_count": continuity["temperature"][
                    "candidate_count"
                ],
                "temperature_covers_requested_period": continuity["temperature"][
                    "selected_sensor_covers_requested_period"
                ],
                "temperature_continuity_status": continuity["temperature"][
                    "continuity_status"
                ],
                "retrieval_timestamp_utc": retrieval_timestamp,
            }
        )
    return pd.DataFrame(rows)


def build_sensor_inventory_rows(
    inventories: Mapping[int, Sequence[Mapping[str, Any]]],
    location_names: Mapping[int, str],
    run_id: str,
) -> pd.DataFrame:
    rows = []
    for location_id, sensors in inventories.items():
        for item in sensors:
            rows.append(
                {
                    "run_id": run_id,
                    "location_id": location_id,
                    "location_name": location_names[location_id],
                    **describe_sensor(item),
                }
            )
    return pd.DataFrame(rows)


def build_distinct_stream_checks(
    resolved_raw: pd.DataFrame,
    provenance: pd.DataFrame,
) -> pd.DataFrame:
    pm = resolved_raw[resolved_raw["canonical_parameter"] == "pm25"].copy()
    series = {
        int(location_id): pd.Series(
            group["value"].to_numpy(),
            index=pd.to_datetime(group["timestamp_utc"], utc=True),
            dtype=float,
        )
        for location_id, group in pm.groupby("location_id")
    }
    provenance_by_id = provenance.set_index("location_id")
    rows = []
    ids = sorted(series)
    for index, left_id in enumerate(ids):
        for right_id in ids[index + 1 :]:
            left = series[left_id].rename("left")
            right = series[right_id].rename("right")
            overlap = pd.concat([left, right], axis=1, sort=False).dropna()
            overlap_count = len(overlap)
            exact = overlap["left"].eq(overlap["right"]) if overlap_count else pd.Series(dtype=bool)
            sensor_equal = (
                provenance_by_id.at[left_id, "pm25_sensor_id"]
                == provenance_by_id.at[right_id, "pm25_sensor_id"]
            )
            coordinates_equal = (
                provenance_by_id.at[left_id, "latitude"]
                == provenance_by_id.at[right_id, "latitude"]
                and provenance_by_id.at[left_id, "longitude"]
                == provenance_by_id.at[right_id, "longitude"]
            )
            equality_pct = 100 * exact.mean() if overlap_count else math.nan
            alias_review = bool(
                sensor_equal
                or coordinates_equal
                or (overlap_count >= 24 and equality_pct >= 99.0)
            )
            rows.append(
                {
                    "left_location_id": left_id,
                    "right_location_id": right_id,
                    "left_location_name": provenance_by_id.at[left_id, "name"],
                    "right_location_name": provenance_by_id.at[right_id, "name"],
                    "duplicate_sensor_id": sensor_equal,
                    "duplicate_location_id": left_id == right_id,
                    "identical_coordinates": coordinates_equal,
                    "overlapping_rows": overlap_count,
                    "exactly_equal_rows": int(exact.sum()) if overlap_count else 0,
                    "exactly_equal_percentage": equality_pct,
                    "mean_absolute_difference": (
                        (overlap["left"] - overlap["right"]).abs().mean()
                        if overlap_count
                        else math.nan
                    ),
                    "correlation": (
                        overlap["left"].corr(overlap["right"])
                        if overlap_count >= 2
                        else math.nan
                    ),
                    "left_pm25_continuity_status": provenance_by_id.at[
                        left_id, "pm25_continuity_status"
                    ],
                    "right_pm25_continuity_status": provenance_by_id.at[
                        right_id, "pm25_continuity_status"
                    ],
                    "manual_alias_review_required": alias_review,
                    "alias_decision": "manual review required" if alias_review else "no alias signal",
                }
            )
    return pd.DataFrame(rows)


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest_entry(path: Path, frame: pd.DataFrame) -> dict[str, Any]:
    return {
        "filename": path.as_posix(),
        "byte_size": path.stat().st_size,
        "row_count": int(len(frame)),
        "column_names": list(frame.columns),
        "sha256": sha256_file(path),
    }


def aggregate_file_digest(paths: Sequence[Path], base_directory: Path) -> str:
    """Hash sorted relative names and individual digests deterministically."""
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.relative_to(base_directory).as_posix()):
        relative = path.relative_to(base_directory).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(sha256_file(path).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _timestamp_report(run_id: str) -> str:
    return f"""# Timestamp Semantics Check

Status: generated by the live data-gate run

Run ID: `{run_id}`

## API Fields Observed

Each accepted hourly record contained `period.datetimeFrom.utc` and
`period.datetimeTo.utc`. The gate retained both values and verified that the
end minus the start was exactly one hour.

## Interval Convention

The represented observation interval begins at `period_start_utc` and ends at
`period_end_utc`. The canonical `timestamp_utc` is the exclusive end of that
hourly interval; it is copied from `period.datetimeTo.utc` and is never inferred
from the start.

## Feasibility-Notebook Comparison

The first feasibility notebook must be inspected manually to establish which API
timestamp it used and whether its convention differs from this gate.

## Protocol Review

If the notebook or frozen protocol interpreted split dates using another
timestamp convention, record a pre-result decision and consider a v0.2
clarification. Do not silently edit protocol v0.1.
"""


def _save_coverage_figure(summary: pd.DataFrame, path: Path) -> None:
    try:
        import matplotlib.pyplot as plt
    except ImportError as error:
        raise DataGateError(
            "matplotlib is required for the coverage figure; install requirements.txt."
        ) from error
    plot_data = summary.pivot(
        index="location_name",
        columns="parameter",
        values=["raw_coverage_percentage", "valid_after_qc_coverage_percentage"],
    )
    axis = plot_data.plot(kind="bar", figsize=(12, 6))
    axis.set_ylabel("Coverage (%)")
    axis.set_xlabel("Community sensor location")
    axis.set_ylim(0, 100)
    axis.set_title("Raw versus valid-after-QC hourly sensor-context coverage")
    axis.legend(title="Coverage stage, parameter", fontsize="small")
    axis.figure.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    axis.figure.savefig(path, dpi=160)
    plt.close(axis.figure)


def _raw_page_sink(directory: Path, prefix: str) -> Callable[[int, Mapping[str, Any]], None]:
    def save(page: int, payload: Mapping[str, Any]) -> None:
        _write_json(directory / f"{prefix}_page_{page:04d}.json", payload)

    return save


def _publish_staged_files(
    stage_root: Path, repository_root: Path, relative_paths: Sequence[Path]
) -> None:
    for relative in relative_paths:
        source = stage_root / relative
        destination = repository_root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, destination)


def create_run_directories(root: Path, run_id: str) -> tuple[Path, Path]:
    raw_dir = root / "data" / "raw" / "runs" / run_id
    processed_dir = root / "data" / "processed" / "runs" / run_id
    if raw_dir.exists() or processed_dir.exists():
        raise DataGateError(f"Run directory already exists for {run_id}; refusing overwrite.")
    raw_dir.mkdir(parents=True)
    processed_dir.mkdir(parents=True)
    return raw_dir, processed_dir


def generate_unique_run_id(root: Path, timestamp: datetime) -> str:
    base = timestamp.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for suffix in range(0, 10_000):
        candidate = base if suffix == 0 else f"{base}-{suffix:02d}"
        raw = root / "data" / "raw" / "runs" / candidate
        processed = root / "data" / "processed" / "runs" / candidate
        if not raw.exists() and not processed.exists():
            return candidate
    raise DataGateError("Could not allocate a unique UTC run ID.")


def run_data_gate(root: Path, api_key: str) -> None:
    """Execute live retrieval and write local data plus tracked gate summaries."""
    client = OpenAQClient(api_key)
    retrieval_time = datetime.now(timezone.utc)
    retrieval = retrieval_time.isoformat().replace("+00:00", "Z")
    run_id = generate_unique_run_id(root, retrieval_time)

    raw_dir, processed_dir = create_run_directories(root, run_id)
    stage_root = raw_dir / "staged_tracked_outputs"
    for relative in ("data/feasibility", "data/manifests", "figures"):
        (stage_root / relative).mkdir(parents=True)

    locations: dict[int, Mapping[str, Any]] = {}
    sensor_inventories: dict[int, Sequence[Mapping[str, Any]]] = {}
    selections: dict[int, dict[str, Mapping[str, Any]]] = {}
    raw_rows: list[dict[str, Any]] = []
    chunks = calendar_month_chunks(START_UTC, END_UTC)

    for expected_name, location_id in LOCATIONS.items():
        location_payload = client._request_json(
            f"locations/{location_id}",
            context={
                "stage": "location_metadata",
                "location_name": expected_name,
            },
        )
        _write_json(raw_dir / "api" / str(location_id) / "location.json", location_payload)
        location_results = location_payload["results"]
        if len(location_results) != 1:
            raise ManualReviewRequired(
                f"Location {location_id} did not resolve to exactly one metadata record."
            )
        location = location_results[0]
        if int(location.get("id", -1)) != location_id:
            raise ManualReviewRequired(f"Location identity mismatch for {location_id}.")
        licence_status = licence_record(location)["licence_status"]
        if licence_status != "single_effective_licence":
            raise ManualReviewRequired(
                f"Location {location_id} licence status is {licence_status}."
            )
        locations[location_id] = location

        sensor_metadata_path = raw_dir / "api" / str(location_id) / "sensors.json"
        sensors = get_location_sensors(
            client,
            location_id,
            response_sink=lambda payload, path=sensor_metadata_path: _write_json(
                path, payload
            ),
            context={
                "stage": "sensor_discovery",
                "location_name": expected_name,
            },
        )
        sensor_inventories[location_id] = sensors
        print(
            f"{expected_name} discovered sensors: "
            f"{json.dumps([describe_sensor(sensor) for sensor in sensors], default=str)}"
        )
        selected = {
            parameter: select_sensor(
                sensors, parameter, location_name=expected_name
            )
            for parameter in ("pm25", "relative_humidity", "temperature")
        }
        for parameter, selected_sensor in selected.items():
            continuity = sensor_continuity_record(
                sensor_candidates(sensors, parameter), selected_sensor
            )
            if (
                continuity["continuity_status"]
                != "single_candidate_covers_requested_period"
            ):
                raise ManualReviewRequired(
                    f"{expected_name} {parameter} continuity status is "
                    f"{continuity['continuity_status']}."
                )
        selections[location_id] = selected

        for canonical_parameter, sensor in selected.items():
            sensor_id = int(sensor["id"])
            pages_dir = raw_dir / "api" / str(location_id) / str(sensor_id)
            for chunk in chunks:
                context = {
                    "stage": "hourly_retrieval",
                    "sensor_id": sensor_id,
                    "location_name": expected_name,
                    "parameter_name": canonical_parameter,
                    "chunk_start": chunk.start,
                    "chunk_end": chunk.end,
                }
                results = client.paginate(
                    f"sensors/{sensor_id}/hours",
                    {"datetime_from": chunk.start, "datetime_to": chunk.end},
                    page_sink=_raw_page_sink(
                        pages_dir, f"hours_{chunk.filename_label}"
                    ),
                    context=context,
                )
                for result in results:
                    parsed = parse_hourly_result(result)
                    validate_hourly_parameter_metadata(parsed, sensor)
                    if not (pd.Timestamp(START_UTC) <= parsed["period_start_utc"]):
                        raise ManualReviewRequired(
                            f"Hourly row precedes retrieval start for {expected_name} "
                            f"{canonical_parameter}."
                        )
                    if not (parsed["period_end_utc"] <= pd.Timestamp(END_UTC)):
                        raise ManualReviewRequired(
                            f"Hourly row exceeds retrieval end for {expected_name} "
                            f"{canonical_parameter}."
                        )
                    raw_rows.append(
                        {
                            "location_id": location_id,
                            "location_name": expected_name,
                            "sensor_id": sensor_id,
                            "canonical_parameter": canonical_parameter,
                            "retrieval_timestamp_utc": retrieval,
                            **parsed,
                        }
                    )

    raw_frame = pd.DataFrame(raw_rows, columns=RAW_COLUMNS)
    if raw_frame.empty:
        raise ManualReviewRequired("No hourly rows were retained; manual review required.")
    present_streams = set(
        raw_frame[["location_id", "canonical_parameter"]].itertuples(
            index=False, name=None
        )
    )
    expected_streams = {
        (location_id, parameter)
        for location_id in LOCATIONS.values()
        for parameter in ("pm25", "relative_humidity", "temperature")
    }
    if present_streams != expected_streams:
        missing = sorted(expected_streams - present_streams)
        raise ManualReviewRequired(
            f"Required location/parameter streams have no retained hourly rows: {missing}"
        )
    validate_selected_units(selections)

    raw_csv = raw_dir / "openaq_sensor_context_hourly_long.csv"
    raw_frame.to_csv(raw_csv, index=False)

    processed = build_processed_table(raw_frame, selections)
    processed_csv = processed_dir / "sensor_context_hourly_analysis_ready.csv"
    processed.to_csv(processed_csv, index=False)

    coverage = _coverage_summary(raw_frame)
    provenance = build_provenance_rows(
        locations, selections, sensor_inventories, retrieval, run_id
    )
    identity_manifest_csv = stage_root / "data/manifests/sensor_identity_manifest.csv"
    provenance.to_csv(identity_manifest_csv, index=False)
    inventory = build_sensor_inventory_rows(
        sensor_inventories,
        {identifier: name for name, identifier in LOCATIONS.items()},
        run_id,
    )
    inventory_csv = stage_root / "data/manifests/discovered_sensor_inventory.csv"
    inventory.to_csv(inventory_csv, index=False)
    coverage_csv = stage_root / "data/feasibility/sensor_context_coverage_summary.csv"
    coverage.to_csv(coverage_csv, index=False)
    provenance_csv = stage_root / "data/feasibility/sensor_identity_and_provenance.csv"
    provenance.to_csv(provenance_csv, index=False)
    availability = _feature_availability_summary(processed)
    availability_csv = stage_root / "data/feasibility/feature_set_availability_summary.csv"
    availability.to_csv(availability_csv, index=False)
    flatline_summary = coverage[
        [
            "location_id",
            "location_name",
            "parameter",
            "duplicate_timestamps",
            "duplicate_records",
            "conflicting_duplicates",
            "suspicious_flatline_hours",
            "exact_zero_count",
            "longest_exact_zero_run_hours",
        ]
    ].copy()
    flatline_summary["suspicious_zero_flatline_present"] = (
        flatline_summary["longest_exact_zero_run_hours"] >= 3
    )
    flatline_summary["known_site_flatline_observed"] = (
        flatline_summary["location_name"].isin(["Dubai Silicon Oasis", "The Greens"])
        & flatline_summary["parameter"].eq("pm25")
        & flatline_summary["suspicious_zero_flatline_present"]
    )
    flatline_csv = stage_root / "data/feasibility/duplicate_and_flatline_summary.csv"
    flatline_summary.to_csv(flatline_csv, index=False)
    timestamp_report = stage_root / "data/feasibility/timestamp_semantics_check.md"
    timestamp_report.parent.mkdir(parents=True, exist_ok=True)
    timestamp_report.write_text(
        _timestamp_report(run_id), encoding="utf-8"
    )

    resolved = resolve_duplicates(raw_frame)
    distinct = build_distinct_stream_checks(resolved, provenance)
    distinct_csv = stage_root / "data/feasibility/distinct_stream_checks.csv"
    distinct.to_csv(distinct_csv, index=False)
    figure_path = stage_root / "figures/sensor_context_coverage.png"
    _save_coverage_figure(coverage, figure_path)

    if distinct["manual_alias_review_required"].any():
        raise ManualReviewRequired(
            "Distinct-stream gate requires manual review; modelling must not proceed."
        )

    api_response_files = list((raw_dir / "api").rglob("*.json"))
    try:
        matplotlib_version = importlib.metadata.version("matplotlib")
    except importlib.metadata.PackageNotFoundError:
        matplotlib_version = "not-installed"

    manifest = {
        "schema_version": "2.0",
        "run_id": run_id,
        "retrieval_period": {"start_utc": START_UTC, "end_utc": END_UTC},
        "retrieval_timestamp_utc": retrieval,
        "api_base_url": API_BASE_URL,
        "location_ids": LOCATIONS,
        "selected_sensor_ids": {
            str(location_id): {
                parameter: selected[parameter].get("id")
                for parameter in ("pm25", "relative_humidity", "temperature")
            }
            for location_id, selected in selections.items()
        },
        "runtime": {
            "python_version": platform.python_version(),
            "pandas_version": pd.__version__,
            "matplotlib_version": matplotlib_version,
        },
        "raw_api_responses": {
            "file_count": len(api_response_files),
            "aggregate_sha256": aggregate_file_digest(api_response_files, raw_dir),
        },
        "files": [
            {
                **build_manifest_entry(raw_csv, raw_frame),
                "filename": raw_csv.relative_to(root).as_posix(),
            },
            {
                **build_manifest_entry(processed_csv, processed),
                "filename": processed_csv.relative_to(root).as_posix(),
            },
            {
                **build_manifest_entry(identity_manifest_csv, provenance),
                "filename": "data/manifests/sensor_identity_manifest.csv",
            },
            {
                **build_manifest_entry(inventory_csv, inventory),
                "filename": "data/manifests/discovered_sensor_inventory.csv",
            },
        ],
        "credential_fields_included": False,
    }
    retrieval_manifest = stage_root / "data/manifests/data_retrieval_manifest.json"
    _write_json(retrieval_manifest, manifest)

    published = [
        Path("data/feasibility/sensor_context_coverage_summary.csv"),
        Path("data/feasibility/sensor_identity_and_provenance.csv"),
        Path("data/feasibility/feature_set_availability_summary.csv"),
        Path("data/feasibility/duplicate_and_flatline_summary.csv"),
        Path("data/feasibility/timestamp_semantics_check.md"),
        Path("data/feasibility/distinct_stream_checks.csv"),
        Path("data/manifests/sensor_identity_manifest.csv"),
        Path("data/manifests/discovered_sensor_inventory.csv"),
        Path("data/manifests/data_retrieval_manifest.json"),
        Path("figures/sensor_context_coverage.png"),
    ]
    _publish_staged_files(stage_root, root, published)
    print("Data gate completed. Review every tracked summary before modelling.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Retrieve and validate OpenAQ sensor identity and context data."
    )
    parser.add_argument(
        "--repository-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root; defaults to the parent of src/.",
    )
    return parser


def execute_with_secure_key(
    action: Callable[[str], None],
    *,
    environ: Mapping[str, str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
    error_stream: Any = None,
) -> int:
    """Acquire a key, retain it for redaction, and never expose it."""
    key: str | None = None
    stream = sys.stderr if error_stream is None else error_stream
    try:
        key = get_api_key(environ=environ, prompt=prompt)
        action(key)
    except (DataGateError, ManualReviewRequired) as error:
        print(f"STOP: {redact_text(error, key)}", file=stream)
        return 2
    finally:
        key = None
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return execute_with_secure_key(
        lambda key: run_data_gate(args.repository_root.resolve(), key)
    )


if __name__ == "__main__":
    raise SystemExit(main())
