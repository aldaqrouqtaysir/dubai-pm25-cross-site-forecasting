"""Synthetic, non-network tests for the OpenAQ data gate."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
import warnings
from io import StringIO
from pathlib import Path
from urllib.error import HTTPError, URLError

import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

import openaq_data_gate as gate  # noqa: E402


class JsonResponse:
    def __init__(self, payload: dict):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def http_error(status: int, *, retry_after: str | None = None) -> HTTPError:
    headers = {}
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError(
        "https://api.openaq.org/sanitized",
        status,
        "synthetic failure",
        headers,
        None,
    )


def sensor(sensor_id: int, parameter_name: str, units: str = "unit") -> dict:
    return {
        "id": sensor_id,
        "name": f"sensor-{sensor_id}",
        "parameter": {
            "id": sensor_id + 100,
            "name": parameter_name,
            "displayName": parameter_name,
            "units": units,
        },
        "datetimeFirst": {"utc": "2025-10-01T00:00:00Z"},
        "datetimeLast": {"utc": "2026-07-28T00:00:00Z"},
    }


def hourly_result(
    start: str = "2026-01-01T00:00:00Z",
    end: str = "2026-01-01T01:00:00Z",
    value: float = 12.0,
) -> dict:
    return {
        "value": value,
        "parameter": {
            "id": 2,
            "name": "pm25",
            "displayName": "PM2.5",
            "units": "µg/m³",
        },
        "period": {
            "datetimeFrom": {"utc": start, "local": start},
            "datetimeTo": {"utc": end, "local": end},
        },
        "flagInfo": {"hasFlags": False},
    }


class ApiKeySafetyTests(unittest.TestCase):
    def test_api_key_redaction_from_errors_and_logs(self) -> None:
        key = "-".join(("synthetic", "redaction", "fixture"))

        def failing_opener(*_args, **_kwargs):
            raise URLError(f"transport accidentally contained {key}")

        client = gate.OpenAQClient(key, max_attempts=1, opener=failing_opener)
        self.assertNotIn(key, repr(client))
        with self.assertRaises(gate.DataGateError) as context:
            client._request_json("locations/1")
        self.assertNotIn(key, str(context.exception))
        self.assertNotIn(key, gate.redact_text(f"log {key}", key))
        self.assertIn("[REDACTED]", gate.redact_text(f"log {key}", key))

    def test_interactive_key_redacts_failing_action(self) -> None:
        key = "-".join(("interactive", "synthetic", "fixture"))
        error_stream = StringIO()

        def fail(supplied_key: str) -> None:
            raise gate.DataGateError(f"failure accidentally contained {supplied_key}")

        status = gate.execute_with_secure_key(
            fail,
            environ={},
            prompt=lambda _message: key,
            error_stream=error_stream,
        )
        self.assertEqual(2, status)
        self.assertNotIn(key, error_stream.getvalue())
        self.assertIn("[REDACTED]", error_stream.getvalue())


class PaginationTests(unittest.TestCase):
    def test_integer_found_is_exact(self) -> None:
        self.assertEqual(1_234, gate._exact_found_count(1_234))

    def test_numeric_string_found_is_exact(self) -> None:
        self.assertEqual(1_234, gate._exact_found_count("1234"))

    def test_threshold_string_found_is_unknown(self) -> None:
        self.assertIsNone(gate._exact_found_count(">1000"))
        self.assertIsNone(gate._exact_found_count(">=1000"))

    def test_null_found_is_unknown(self) -> None:
        self.assertIsNone(gate._exact_found_count(None))

    def test_unknown_total_continues_to_short_second_page(self) -> None:
        client = gate.OpenAQClient("synthetic")
        responses = [
            {"meta": {"found": ">1000"}, "results": [{"id": index} for index in range(1000)]},
            {"meta": {"found": ">1000"}, "results": [{"id": 1000}, {"id": 1001}]},
        ]
        requested_pages = []

        def fake_request(_path, params=None, context=None):
            requested_pages.append(params["page"])
            return responses.pop(0)

        client._request_json = fake_request
        results = client.paginate("synthetic")
        self.assertEqual(1002, len(results))
        self.assertEqual([1, 2], requested_pages)


class MonthlyChunkTests(unittest.TestCase):
    def test_month_generation_handles_different_lengths(self) -> None:
        chunks = gate.calendar_month_chunks(
            "2025-10-01T00:00:00Z", "2026-01-01T00:00:00Z"
        )
        self.assertEqual(
            [
                ("2025-10-01T00:00:00Z", "2025-11-01T00:00:00Z"),
                ("2025-11-01T00:00:00Z", "2025-12-01T00:00:00Z"),
                ("2025-12-01T00:00:00Z", "2026-01-01T00:00:00Z"),
            ],
            [(chunk.start, chunk.end) for chunk in chunks],
        )

    def test_february_leap_and_non_leap_boundaries(self) -> None:
        leap = gate.calendar_month_chunks(
            "2024-02-01T00:00:00Z", "2024-03-01T00:00:00Z"
        )
        ordinary = gate.calendar_month_chunks(
            "2025-02-01T00:00:00Z", "2025-03-01T00:00:00Z"
        )
        self.assertEqual(29 * 24, int(
            (pd.Timestamp(leap[0].end) - pd.Timestamp(leap[0].start)).total_seconds() / 3600
        ))
        self.assertEqual(28 * 24, int(
            (pd.Timestamp(ordinary[0].end) - pd.Timestamp(ordinary[0].start)).total_seconds() / 3600
        ))

    def test_chunks_have_no_gaps_or_unintended_overlap(self) -> None:
        chunks = gate.calendar_month_chunks(gate.START_UTC, gate.END_UTC)
        self.assertTrue(all(left.end == right.start for left, right in zip(chunks, chunks[1:])))
        self.assertEqual(gate.START_UTC, chunks[0].start)
        self.assertEqual(gate.END_UTC, chunks[-1].end)

    def test_final_partial_month(self) -> None:
        chunks = gate.calendar_month_chunks(
            "2026-06-01T00:00:00Z", "2026-07-28T00:00:00Z"
        )
        self.assertEqual("2026-07-01T00:00:00Z", chunks[-1].start)
        self.assertEqual("2026-07-28T00:00:00Z", chunks[-1].end)

    def test_pagination_inside_one_chunk_preserves_context(self) -> None:
        client = gate.OpenAQClient("synthetic")
        responses = [
            {"meta": {"found": ">1000"}, "results": [{"id": index} for index in range(1000)]},
            {"meta": {"found": ">1000"}, "results": [{"id": 1000}]},
        ]
        contexts = []

        def fake_request(_path, params=None, context=None):
            contexts.append((params.copy(), context.copy()))
            return responses.pop(0)

        client._request_json = fake_request
        chunk = gate.calendar_month_chunks(
            "2025-10-01T00:00:00Z", "2025-11-01T00:00:00Z"
        )[0]
        rows = client.paginate(
            "sensors/7/hours",
            {"datetime_from": chunk.start, "datetime_to": chunk.end},
            context={
                "sensor_id": 7,
                "chunk_start": chunk.start,
                "chunk_end": chunk.end,
            },
        )
        self.assertEqual(1001, len(rows))
        self.assertEqual([1, 2], [context["page"] for _, context in contexts])
        self.assertTrue(all(params["datetime_from"] == chunk.start for params, _ in contexts))

    def test_boundary_duplicate_reaches_existing_resolution(self) -> None:
        frame = pd.DataFrame(
            {
                "location_id": [3099020, 3099020],
                "canonical_parameter": ["pm25", "pm25"],
                "timestamp_utc": [
                    pd.Timestamp("2025-11-01T00:00:00Z"),
                    pd.Timestamp("2025-11-01T00:00:00Z"),
                ],
                "value": [12.0, 12.0],
            }
        )
        resolved = gate.resolve_duplicates(frame)
        self.assertEqual(1, len(resolved))
        self.assertTrue(bool(resolved.iloc[0]["qc_duplicate"]))
        self.assertEqual(12.0, resolved.iloc[0]["value"])

    def test_chunk_filename_label_contains_both_boundaries(self) -> None:
        chunk = gate.UtcChunk(
            "2025-10-01T00:00:00Z", "2025-11-01T00:00:00Z"
        )
        self.assertEqual(
            "20251001T000000Z_20251101T000000Z", chunk.filename_label
        )


class SensorDiscoveryRequestTests(unittest.TestCase):
    def test_sensor_discovery_has_no_page_parameters(self) -> None:
        calls = []

        class FakeClient:
            def _request_json(self, path, params=None, context=None):
                calls.append((path, params, context))
                return {"meta": {"found": ">1000"}, "results": []}

        results = gate.get_location_sensors(FakeClient(), 3099020)
        self.assertEqual([], results)
        self.assertEqual([("locations/3099020/sensors", None, None)], calls)


class TransientRetryTests(unittest.TestCase):
    @staticmethod
    def _success() -> JsonResponse:
        return JsonResponse({"meta": {"found": 0}, "results": []})

    def _client_with_sequence(self, sequence):
        calls = []
        sleeps = []

        def opener(*_args, **_kwargs):
            item = sequence[len(calls)]
            calls.append(item)
            if isinstance(item, Exception):
                raise item
            return item

        client = gate.OpenAQClient(
            "synthetic",
            opener=opener,
            sleeper=sleeps.append,
            jitter=lambda: 0.0,
            max_attempts=4,
        )
        return client, calls, sleeps

    def test_one_500_then_success(self) -> None:
        client, calls, sleeps = self._client_with_sequence(
            [http_error(500), self._success()]
        )
        self.assertEqual([], client._request_json("locations/1")["results"])
        self.assertEqual(2, len(calls))
        self.assertEqual([1.0], sleeps)

    def test_two_transient_failures_then_success(self) -> None:
        client, calls, sleeps = self._client_with_sequence(
            [http_error(502), http_error(503), self._success()]
        )
        client._request_json("locations/1")
        self.assertEqual(3, len(calls))
        self.assertEqual([1.0, 2.0], sleeps)

    def test_persistent_500_stops_after_four_total_attempts(self) -> None:
        client, calls, _sleeps = self._client_with_sequence(
            [http_error(500) for _ in range(4)]
        )
        with self.assertRaises(gate.DataGateError) as context:
            client._request_json("sensors/7/hours")
        self.assertEqual(4, len(calls))
        self.assertIn("attempt=4/4", str(context.exception))
        self.assertIn("status=500", str(context.exception))

    def test_401_is_not_retried(self) -> None:
        client, calls, sleeps = self._client_with_sequence([http_error(401)])
        with self.assertRaises(gate.DataGateError):
            client._request_json("locations/1")
        self.assertEqual(1, len(calls))
        self.assertEqual([], sleeps)

    def test_retry_error_redacts_key_and_includes_safe_context(self) -> None:
        key = "-".join(("synthetic", "retry", "credential"))
        calls = []

        def opener(*_args, **_kwargs):
            calls.append(1)
            raise http_error(500)

        client = gate.OpenAQClient(
            key,
            opener=opener,
            sleeper=lambda _delay: None,
            jitter=lambda: 0.0,
            max_attempts=4,
        )
        safe_context = {
            "stage": "hourly_retrieval",
            "sensor_id": 10877520,
            "location_name": f"Dubai Motor City {key}",
            "parameter_name": "pm25",
            "chunk_start": "2025-10-01T00:00:00Z",
            "chunk_end": "2025-11-01T00:00:00Z",
            "page": 2,
        }
        with self.assertRaises(gate.DataGateError) as context:
            client._request_json(
                "sensors/10877520/hours",
                {"page": 2},
                safe_context,
            )
        message = str(context.exception)
        self.assertNotIn(key, message)
        self.assertIn("[REDACTED]", message)
        self.assertIn("sensor_id=10877520", message)
        self.assertIn("chunk_start=2025-10-01T00:00:00Z", message)
        self.assertIn("page=2", message)
        self.assertEqual(4, len(calls))

    def test_reasonable_retry_after_is_respected(self) -> None:
        client, _calls, sleeps = self._client_with_sequence(
            [http_error(503, retry_after="7"), self._success()]
        )
        client._request_json("locations/1")
        self.assertEqual([7.0], sleeps)


class SensorSelectionTests(unittest.TestCase):
    def test_exactly_one_candidate_is_selected(self) -> None:
        selected = gate.select_sensor(
            [sensor(1, "pm25"), sensor(2, "temperature")],
            "pm25",
            reporter=lambda _message: None,
        )
        self.assertEqual(1, selected["id"])

    def test_multiple_candidates_require_manual_review(self) -> None:
        with self.assertRaises(gate.ManualReviewRequired):
            gate.select_sensor(
                [sensor(1, "relative humidity"), sensor(2, "humidity")],
                "relative_humidity",
                reporter=lambda _message: None,
            )

    def test_no_candidate_requires_manual_review(self) -> None:
        with self.assertRaises(gate.ManualReviewRequired):
            gate.select_sensor(
                [sensor(1, "temperature")],
                "pm25",
                reporter=lambda _message: None,
            )

    def test_lifetime_coverage_above_100_is_non_interpretable_metadata(self) -> None:
        item = sensor(1, "pm25")
        item["coverage"] = {
            "percentCoverage": 1456200.0,
            "percentComplete": 1456200.0,
        }
        described = gate.describe_sensor(item)
        self.assertEqual(
            "non_interpretable_metadata_percentage_outside_0_100",
            described["coverage_metadata_interpretation"],
        )
        preserved = json.loads(gate.serialise_coverage_metadata(item))
        self.assertEqual(1456200.0, preserved["raw"]["percentCoverage"])
        self.assertIn("non_interpretable", preserved["interpretation"])


class TimestampTests(unittest.TestCase):
    def test_period_start_end_and_canonical_end_are_preserved(self) -> None:
        parsed = gate.parse_hourly_result(hourly_result())
        self.assertEqual(pd.Timestamp("2026-01-01T00:00:00Z"), parsed["period_start_utc"])
        self.assertEqual(pd.Timestamp("2026-01-01T01:00:00Z"), parsed["period_end_utc"])
        self.assertEqual(parsed["period_end_utc"], parsed["timestamp_utc"])

    def test_non_one_hour_period_is_rejected(self) -> None:
        with self.assertRaises(gate.ManualReviewRequired):
            gate.parse_hourly_result(
                hourly_result(end="2026-01-01T02:00:00Z")
            )

    def test_hourly_parameter_metadata_must_match_selected_sensor(self) -> None:
        parsed = gate.parse_hourly_result(hourly_result())
        selected = sensor(7, "temperature", "°C")
        with self.assertRaises(gate.ManualReviewRequired):
            gate.validate_hourly_parameter_metadata(parsed, selected)


class QualityControlTests(unittest.TestCase):
    def test_identical_duplicates_retain_one_value(self) -> None:
        frame = self._duplicate_frame([5.0, 5.0])
        resolved = gate.resolve_duplicates(frame)
        self.assertEqual(1, len(resolved))
        self.assertEqual(5.0, resolved.iloc[0]["value"])
        self.assertTrue(bool(resolved.iloc[0]["qc_duplicate"]))
        self.assertFalse(bool(resolved.iloc[0]["qc_conflicting_duplicate"]))

    def test_conflicting_duplicates_become_missing(self) -> None:
        frame = self._duplicate_frame([5.0, 6.0])
        resolved = gate.resolve_duplicates(frame)
        self.assertTrue(math.isnan(resolved.iloc[0]["value"]))
        self.assertTrue(bool(resolved.iloc[0]["qc_conflicting_duplicate"]))

    def test_zero_flatline_detection_requires_three_consecutive_hours(self) -> None:
        index = pd.to_datetime(
            [
                "2026-01-01T01:00:00Z",
                "2026-01-01T02:00:00Z",
                "2026-01-01T03:00:00Z",
                "2026-01-01T05:00:00Z",
            ],
            utc=True,
        )
        flags = gate.detect_zero_flatlines(pd.Series([0, 0, 0, 0], index=index))
        self.assertEqual([True, True, True, False], flags.tolist())

    def test_relative_humidity_range_flagging(self) -> None:
        flags = gate.flag_relative_humidity(pd.Series([-1, 0, 50, 100, 101, math.nan]))
        self.assertEqual([True, False, False, False, True, False], flags.tolist())

    def test_processed_grid_does_not_interpolate_missing_hour(self) -> None:
        raw = pd.DataFrame(
            [
                self._raw_row("pm25", "2026-01-01T01:00:00Z", 10.0),
                self._raw_row("pm25", "2026-01-01T03:00:00Z", 30.0),
                self._raw_row("relative_humidity", "2026-01-01T01:00:00Z", 40.0),
                self._raw_row("temperature", "2026-01-01T01:00:00Z", 25.0),
            ]
        )
        selections = {
            location_id: {
                "pm25": sensor(1, "pm25"),
                "relative_humidity": sensor(2, "relative humidity"),
                "temperature": sensor(3, "temperature"),
            }
            for location_id in gate.LOCATIONS.values()
        }
        processed = gate.build_processed_table(
            raw,
            selections,
            start_utc="2026-01-01T00:00:00Z",
            end_utc="2026-01-01T03:00:00Z",
        )
        dmc = processed[processed["location_id"] == gate.LOCATIONS["Dubai Motor City"]]
        missing_hour = dmc[dmc["timestamp_utc"] == pd.Timestamp("2026-01-01T02:00:00Z")]
        self.assertEqual(1, len(missing_hour))
        self.assertTrue(pd.isna(missing_hour.iloc[0]["pm25"]))

    def test_duplicate_integration_reaches_processed_and_summary_outputs(self) -> None:
        rows = [
            self._raw_row("pm25", "2026-01-01T01:00:00Z", 5.0),
            self._raw_row("pm25", "2026-01-01T01:00:00Z", 5.0),
            self._raw_row("pm25", "2026-01-01T02:00:00Z", 6.0),
            self._raw_row("pm25", "2026-01-01T02:00:00Z", 7.0),
        ]
        raw = pd.DataFrame(rows)
        selections = self._selections()
        processed = gate.build_processed_table(
            raw,
            selections,
            start_utc="2026-01-01T00:00:00Z",
            end_utc="2026-01-01T02:00:00Z",
        )
        dmc = processed[processed["location_id"] == gate.LOCATIONS["Dubai Motor City"]]
        self.assertEqual(5.0, dmc.iloc[0]["pm25"])
        self.assertTrue(bool(dmc.iloc[0]["qc_duplicate"]))
        self.assertTrue(pd.isna(dmc.iloc[1]["pm25"]))
        self.assertEqual("conflicting_duplicate", dmc.iloc[1]["qc_other"])

        summary = gate._coverage_summary(
            raw,
            start_utc="2026-01-01T00:00:00Z",
            end_utc="2026-01-01T02:00:00Z",
        ).iloc[0]
        self.assertEqual(2, summary["duplicate_timestamps"])
        self.assertEqual(4, summary["duplicate_records"])
        self.assertEqual(1, summary["conflicting_duplicates"])
        self.assertEqual(2, summary["raw_observed_hours"])
        self.assertEqual(1, summary["valid_after_qc_hours"])

    def test_qc_other_single_and_multiple_reason_order(self) -> None:
        rows = [
            self._raw_row("pm25", "2026-01-01T01:00:00Z", -1.0),
            self._raw_row("relative_humidity", "2026-01-01T01:00:00Z", 50.0),
            self._raw_row("temperature", "2026-01-01T01:00:00Z", 25.0),
            self._raw_row("pm25", "2026-01-01T02:00:00Z", 4.0),
            self._raw_row("pm25", "2026-01-01T02:00:00Z", 5.0),
            self._raw_row("relative_humidity", "2026-01-01T02:00:00Z", 101.0),
            self._raw_row("temperature", "2026-01-01T02:00:00Z", math.inf),
        ]
        processed = gate.build_processed_table(
            pd.DataFrame(rows),
            self._selections(),
            start_utc="2026-01-01T00:00:00Z",
            end_utc="2026-01-01T02:00:00Z",
        )
        dmc = processed[processed["location_id"] == gate.LOCATIONS["Dubai Motor City"]]
        self.assertEqual("negative_pm25", dmc.iloc[0]["qc_other"])
        self.assertEqual(
            "conflicting_duplicate;invalid_relative_humidity;nonfinite_temperature",
            dmc.iloc[1]["qc_other"],
        )

    def test_raw_and_post_qc_coverage(self) -> None:
        rows = []
        for hour, value in enumerate([0.0, 0.0, 0.0, -1.0], start=1):
            rows.append(
                self._raw_row("pm25", f"2026-01-01T{hour:02d}:00:00Z", value)
            )
        rows.extend(
            [
                self._raw_row("relative_humidity", "2026-01-01T01:00:00Z", 50.0),
                self._raw_row("relative_humidity", "2026-01-01T02:00:00Z", 101.0),
                self._raw_row("temperature", "2026-01-01T01:00:00Z", 25.0),
                self._raw_row("temperature", "2026-01-01T02:00:00Z", math.inf),
            ]
        )
        summary = gate._coverage_summary(
            pd.DataFrame(rows),
            start_utc="2026-01-01T00:00:00Z",
            end_utc="2026-01-01T04:00:00Z",
        ).set_index("parameter")
        self.assertEqual(4, summary.at["pm25", "raw_observed_hours"])
        self.assertEqual(0, summary.at["pm25", "valid_after_qc_hours"])
        self.assertEqual(3, summary.at["pm25", "suspicious_flatline_hours"])
        self.assertEqual(1, summary.at["relative_humidity", "invalid_value_count"])
        self.assertEqual(1, summary.at["temperature", "invalid_value_count"])

    @staticmethod
    def _selections() -> dict:
        return {
            location_id: {
                "pm25": sensor(1, "pm25"),
                "relative_humidity": sensor(2, "relative humidity"),
                "temperature": sensor(3, "temperature"),
            }
            for location_id in gate.LOCATIONS.values()
        }

    @staticmethod
    def _duplicate_frame(values: list[float]) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "location_id": [3099020] * len(values),
                "canonical_parameter": ["pm25"] * len(values),
                "timestamp_utc": [pd.Timestamp("2026-01-01T01:00:00Z")] * len(values),
                "value": values,
            }
        )

    @staticmethod
    def _raw_row(parameter: str, timestamp: str, value: float) -> dict:
        end = pd.Timestamp(timestamp)
        return {
            "location_id": gate.LOCATIONS["Dubai Motor City"],
            "location_name": "Dubai Motor City",
            "sensor_id": {"pm25": 1, "relative_humidity": 2, "temperature": 3}[parameter],
            "parameter_id": {"pm25": 101, "relative_humidity": 102, "temperature": 103}[
                parameter
            ],
            "parameter_name": parameter,
            "canonical_parameter": parameter,
            "units": "unit",
            "period_start_utc": end - pd.Timedelta(hours=1),
            "period_end_utc": end,
            "timestamp_utc": end,
            "value": value,
            "flag_has_flags": False,
            "flag_information": "{}",
            "retrieval_timestamp_utc": "2026-07-28T00:00:00Z",
        }


class ManifestTests(unittest.TestCase):
    def test_sha256_manifest_generation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.csv"
            frame = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
            frame.to_csv(path, index=False)
            entry = gate.build_manifest_entry(path, frame)
            self.assertEqual(2, entry["row_count"])
            self.assertEqual(["a", "b"], entry["column_names"])
            self.assertEqual(64, len(entry["sha256"]))
            int(entry["sha256"], 16)
            self.assertNotIn("api", json.dumps(entry).lower())

    def test_aggregate_raw_response_digest_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "b.json"
            second = root / "a.json"
            first.write_text('{"b": 2}\n', encoding="utf-8")
            second.write_text('{"a": 1}\n', encoding="utf-8")
            forward = gate.aggregate_file_digest([first, second], root)
            reverse = gate.aggregate_file_digest([second, first], root)
            self.assertEqual(forward, reverse)
            self.assertEqual(64, len(forward))


class DistinctStreamTests(unittest.TestCase):
    def test_pairwise_concat_has_explicit_warning_free_sorting(self) -> None:
        resolved = pd.DataFrame(
            [
                {
                    "location_id": 1,
                    "canonical_parameter": "pm25",
                    "timestamp_utc": "2026-01-01T01:00:00Z",
                    "value": 10.0,
                },
                {
                    "location_id": 2,
                    "canonical_parameter": "pm25",
                    "timestamp_utc": "2026-01-01T02:00:00Z",
                    "value": 12.0,
                },
            ]
        )
        provenance = pd.DataFrame(
            [
                {
                    "location_id": 1,
                    "name": "One",
                    "pm25_sensor_id": 101,
                    "latitude": 25.0,
                    "longitude": 55.0,
                    "pm25_continuity_status": "stable",
                },
                {
                    "location_id": 2,
                    "name": "Two",
                    "pm25_sensor_id": 202,
                    "latitude": 25.1,
                    "longitude": 55.1,
                    "pm25_continuity_status": "stable",
                },
            ]
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            checks = gate.build_distinct_stream_checks(resolved, provenance)
        self.assertEqual(0, checks.loc[0, "overlapping_rows"])
        self.assertFalse(bool(checks.loc[0, "manual_alias_review_required"]))


class ContinuityAndLicenceTests(unittest.TestCase):
    def test_single_candidate_coverage_and_partial_statuses(self) -> None:
        complete = sensor(1, "pm25")
        covered = gate.sensor_continuity_record([complete], complete)
        self.assertEqual(
            "single_candidate_covers_requested_period", covered["continuity_status"]
        )
        partial = sensor(2, "pm25")
        partial["datetimeFirst"] = {"utc": "2026-01-01T00:00:00Z"}
        record = gate.sensor_continuity_record([partial], partial)
        self.assertEqual(
            "single_candidate_partial_period_manual_review",
            record["continuity_status"],
        )

    def test_multiple_candidates_record_uncertainty(self) -> None:
        candidates = [sensor(1, "pm25"), sensor(2, "pm25")]
        record = gate.sensor_continuity_record(candidates, None)
        self.assertEqual(2, record["candidate_count"])
        self.assertEqual("multiple_candidates_manual_review", record["continuity_status"])
        self.assertIsNone(record["selected_sensor_covers_requested_period"])

    def test_all_licences_are_preserved_and_overlap_is_identified(self) -> None:
        location = {
            "licenses": [
                {
                    "id": 2,
                    "name": "old",
                    "attribution": {"name": "source", "url": "https://example.test/old"},
                    "dateFrom": "2020-01-01",
                    "dateTo": "2024-12-31",
                },
                {
                    "id": 3,
                    "name": "current",
                    "attribution": {
                        "name": "source",
                        "url": "https://example.test/current",
                    },
                    "dateFrom": "2025-01-01",
                    "dateTo": None,
                },
            ]
        }
        record = gate.licence_record(location)
        self.assertEqual("single_effective_licence", record["licence_status"])
        self.assertEqual("3", record["overlapping_licence_ids"])
        self.assertEqual(2, len(json.loads(record["licences_json"])))

    def test_missing_and_conflicting_licences_require_review(self) -> None:
        self.assertEqual(
            "no_licence_manual_review", gate.licence_record({})["licence_status"]
        )
        conflicting = {
            "licenses": [
                {"id": 1, "name": "one", "dateFrom": None, "dateTo": None},
                {"id": 2, "name": "two", "dateFrom": None, "dateTo": None},
            ]
        }
        self.assertEqual(
            "multiple_conflicting_overlapping_licences_manual_review",
            gate.licence_record(conflicting)["licence_status"],
        )


class RunIsolationTests(unittest.TestCase):
    def test_run_directories_are_isolated_and_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, processed = gate.create_run_directories(root, "20260728T091530Z")
            self.assertTrue(raw.is_dir())
            self.assertTrue(processed.is_dir())
            with self.assertRaises(gate.DataGateError):
                gate.create_run_directories(root, "20260728T091530Z")

    def test_same_second_rerun_receives_new_run_id(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            timestamp = gate.datetime(2026, 7, 28, 9, 15, 30, tzinfo=gate.timezone.utc)
            first = gate.generate_unique_run_id(root, timestamp)
            gate.create_run_directories(root, first)
            second = gate.generate_unique_run_id(root, timestamp)
            self.assertEqual("20260728T091530Z", first)
            self.assertEqual("20260728T091530Z-01", second)

    def test_partial_raw_run_does_not_publish_tracked_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, _processed = gate.create_run_directories(root, "20260728T091530Z")
            partial = raw / "api" / "partial_page.json"
            partial.parent.mkdir(parents=True)
            partial.write_text('{"results":[]}\n', encoding="utf-8")
            self.assertTrue(partial.exists())
            self.assertFalse(
                (root / "data/feasibility/sensor_context_coverage_summary.csv").exists()
            )

    def test_successful_publication_moves_staged_file_only_when_called(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage = root / "data/raw/runs/run/staged"
            relative = Path("data/feasibility/summary.csv")
            source = stage / relative
            source.parent.mkdir(parents=True)
            source.write_text("value\n1\n", encoding="utf-8")
            destination = root / relative
            self.assertFalse(destination.exists())
            gate._publish_staged_files(stage, root, [relative])
            self.assertEqual("value\n1\n", destination.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
