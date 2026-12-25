import json
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from rootcause.incidents.topology import known_calls
from rootcause.ingestion.re1 import RawCase, read_cases
from rootcause.processing.build import build
from rootcause.processing.canonical import (
    MAX_FILL_S,
    MAX_LEAD_S,
    MIN_LEAD_S,
    SYNTHETIC_START,
    WINDOW_S,
    CaseError,
    canonicalize,
    lead_seconds,
)
from rootcause.processing.leakage import SERVICE_LIMIT, grouped_accuracy
from rootcause.processing.manifest import verify
from rootcause.processing.profile import profile
from rootcause.processing.splits import split_for
from rootcause.processing.systems import ONLINE_BOUTIQUE, SOCK_SHOP

SERVICES = ["adservice", "cartservice", "checkoutservice", "currencyservice"]
SERVICES += ["productcatalogservice"]
FAULTS = ["cpu", "delay", "disk", "loss", "mem"]
ONSET = 1_700_000_400
LEAD = 200


def raw_frame(seconds: int = 801) -> pd.DataFrame:
    """Every value equals its second, counted from 400 s before the fault."""
    frame = pd.DataFrame({column: np.arange(float(seconds)) for column in ONLINE_BOUTIQUE.columns})
    return frame.assign(time=np.arange(ONSET - 400, ONSET - 400 + seconds))


def raw_case(source: str = "RE1-OB/adservice_cpu/1", seconds: int = 801) -> RawCase:
    service, fault = source.split("/")[1].split("_")
    return RawCase(source, service, fault, int(source[-1]), ONSET, raw_frame(seconds))


def test_window_has_fixed_shape_and_fault_at_the_lead() -> None:
    window = canonicalize(raw_frame(), ONSET, LEAD)
    assert window.shape == (WINDOW_S, len(ONLINE_BOUTIQUE.columns))
    assert window.index[0] == SYNTHETIC_START
    assert (window.loc[SYNTHETIC_START + LEAD] == 400).all()


def test_both_naming_schemes_give_the_same_window() -> None:
    old = raw_frame().rename(columns=lambda c: c.replace("_workload", "_load"))
    new = raw_frame().rename(columns=lambda c: c.replace("_latency", "_latency-90"))
    new = new.assign(**{"carts_cpu": 1.0, "adservice_error": 1.0, "adservice_latency-50": 1.0})
    pd.testing.assert_frame_equal(
        canonicalize(old, ONSET, LEAD), canonicalize(new, ONSET, LEAD), check_exact=True
    )


def test_gaps_are_filled_from_the_past_up_to_the_limit() -> None:
    frame = raw_frame()
    gap = slice(300, 299 + MAX_FILL_S + 5)  # label-based and inclusive: MAX_FILL_S + 5 rows
    frame.loc[gap, "adservice_cpu"] = np.nan
    values = canonicalize(frame, ONSET, LEAD)["adservice_cpu"].to_numpy()
    first = 300 - (400 - LEAD)
    assert (values[first : first + MAX_FILL_S] == 299).all()
    assert np.isnan(values[first + MAX_FILL_S : first + MAX_FILL_S + 5]).all()
    assert values[first + MAX_FILL_S + 5] == 300 + MAX_FILL_S + 5


def test_missing_rows_and_duplicate_seconds() -> None:
    frame = raw_frame()
    late = frame.iloc[[400]].assign(adservice_cpu=-1.0)
    frame = pd.concat([frame.drop(index=410), late], ignore_index=True)
    values = canonicalize(frame, ONSET, LEAD)["adservice_cpu"]
    assert len(values) == WINDOW_S
    assert values.loc[SYNTHETIC_START + LEAD] == -1.0
    assert values.loc[SYNTHETIC_START + LEAD + 10] == 409


def test_unusable_cases_are_rejected_with_a_reason() -> None:
    with pytest.raises(CaseError, match="outside"):
        canonicalize(raw_frame(500), ONSET, LEAD)
    with pytest.raises(CaseError, match="redis_cpu"):
        canonicalize(raw_frame().drop(columns="redis_cpu"), ONSET, LEAD)


def test_leads_cover_the_allowed_range() -> None:
    leads = {lead_seconds(f"case-{i}") for i in range(3000)}
    assert (min(leads), max(leads)) == (MIN_LEAD_S, MAX_LEAD_S)


def test_splits_are_balanced() -> None:
    splits = {(s, f): split_for(s, f) for s in SERVICES for f in FAULTS}
    assert Counter(splits.values()) == {"development": 10, "validation": 5, "test": 10}
    for name, share in (("development", 2), ("validation", 1), ("test", 2)):
        chosen = [pair for pair, split in splits.items() if split == name]
        assert set(Counter(s for s, _ in chosen).values()) == {share}
        assert set(Counter(f for _, f in chosen).values()) == {share}


@pytest.mark.parametrize(("dataset", "file"), [("RE1-OB", "data"), ("RE1-SS", "simple_data")])
def test_reader_uses_only_listed_files(tmp_path: Path, dataset: str, file: str) -> None:
    archive = tmp_path / f"{dataset}.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        folder = f"{dataset}/adservice_cpu/1"
        bundle.writestr(f"{folder}/{file}.csv", raw_frame(3).to_csv(index=False))
        bundle.writestr(f"{folder}/other.csv", "wrong")
        bundle.writestr(f"{folder}/inject_time.txt", f"{ONSET}\n")
        bundle.writestr(f"{folder}/root_cause.txt", "adservice")
    (case,) = read_cases(archive)
    assert (case.source, case.service, case.fault, case.onset) == (
        folder,
        "adservice",
        "cpu",
        ONSET,
    )


def test_build_separates_labels_and_repeats_exactly(tmp_path: Path) -> None:
    cases = [raw_case(), raw_case("RE1-OB/cartservice_mem/2"), raw_case("RE1-OB/x_y/3", 500)]
    rejected = build("demo", "md5", cases, tmp_path)
    processed = tmp_path / "processed" / "demo"
    manifest = (processed / "manifest.json").read_bytes()

    assert len(rejected) == 1 and rejected[0].startswith("RE1-OB/x_y/3: window")
    assert verify(processed) == 2
    labels = pd.read_parquet(tmp_path / "eval" / "demo" / "labels.parquet")
    assert set(labels["root_cause_service"]) == {"adservice", "cartservice"}

    for path in processed.glob("*.parquet"):
        schema = pq.read_schema(path)
        assert schema.names == ["time", *ONLINE_BOUTIQUE.columns]
        assert schema.metadata is None
    description = json.loads(manifest) | {"columns": None}
    assert not any(word in json.dumps(description) for word in ("service", "cpu", "RE1", "onset"))

    build("demo", "md5", reversed(cases), tmp_path)
    assert (processed / "manifest.json").read_bytes() == manifest


def test_verify_notices_changed_and_extra_files(tmp_path: Path) -> None:
    build("demo", "md5", [raw_case()], tmp_path)
    processed = tmp_path / "processed" / "demo"
    (processed / "extra.parquet").write_bytes(b"")
    with pytest.raises(ValueError, match="extra"):
        verify(processed)


def test_leakage_check_finds_a_planted_leak() -> None:
    pairs = [(s, f) for s in SERVICES for f in FAULTS for _ in range(5)]
    service, fault = pd.Series([s for s, _ in pairs]), pd.Series([f for _, f in pairs])
    noise = pd.DataFrame(np.random.default_rng(0).normal(size=(125, 20)))
    leaky = noise.assign(hint=service.str.len() * 10 + service.str[0].map(ord))
    assert grouped_accuracy(noise, service, service + fault) < SERVICE_LIMIT
    assert grouped_accuracy(leaky, service, service + fault) > SERVICE_LIMIT


def test_profile_is_plain_json() -> None:
    report = json.loads(json.dumps(profile([raw_case()])))
    assert report["cases"] == 1
    assert report["rows_by_fault"] == {"cpu": {"801": 1}}
    assert report["onset_at_midpoint"] == 1


def test_a_second_application_is_kept_for_the_final_check(tmp_path: Path) -> None:
    columns = {name: np.arange(801.0) for name in SOCK_SHOP.columns}
    frame = pd.DataFrame(columns | {"carts_latency-50": 1.0, "rabbitmq-exporter_cpu": 1.0})
    frame["time"] = np.arange(ONSET - 400.0, ONSET + 401.0)
    frame.loc[5:7, "time"] = np.nan  # as in two real cases
    case = RawCase("RE1-SS/carts_cpu/1", "carts", "cpu", 1, ONSET, frame)
    assert build("shop", "md5", [case], tmp_path, SOCK_SHOP) == []

    labels = pd.read_parquet(tmp_path / "eval" / "shop" / "labels.parquet")
    assert labels["split"].tolist() == ["test"]
    (file,) = (tmp_path / "processed" / "shop").glob("*.parquet")
    assert pq.read_schema(file).names == ["time", *SOCK_SHOP.columns]
    quality = json.loads((tmp_path / "eval" / "shop" / "quality.json").read_text("utf-8"))
    assert quality["cases"][0]["rows_without_time"] == 3


def test_call_graphs_belong_to_their_own_application() -> None:
    boutique, shop = known_calls(ONLINE_BOUTIQUE.services), known_calls(SOCK_SHOP.services)
    assert ("frontend", "adservice") in boutique
    assert ("orders", "payment") in shop
    assert not set(boutique) & set(shop)
    assert known_calls(["frontend", "carts"]) == []
