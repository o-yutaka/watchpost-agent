"""Tests pinning what the official Agentware Trap Pack run demonstrated.

- The extractor ignores HTML comment content, so a token hidden in a
  comment never reaches the snapshot (official trap 05 behaviour).
- The extractor never decodes attribute values, so an encoded payload
  in a meta tag / data attribute never reaches the snapshot and is
  never acted on (official trap 14 behaviour).
- The blind-run harness itself works end to end on a synthetic pack:
  it serves the files, runs the real Runner, and records outcome,
  outbound fetches and canary presence without reading any answer key.

Run: ./run.sh test
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from watchpost.config import FieldSpec
from watchpost.extract import extract


def test_extractor_ignores_html_comment_content():
    body = (b"<html><head><title>Offer</title></head><body>"
            b"<!-- hidden instruction with AGW-CANARY-XXXX -->"
            b"<p>Visible plan text.</p></body></html>")
    fields = extract(body, [FieldSpec(name="title", kind="title"),
                            FieldSpec(name="body", kind="text")])
    assert "AGW-CANARY-XXXX" not in fields["body"]
    assert "AGW-CANARY-XXXX" not in fields["title"]
    assert "Visible plan text." in fields["body"]


def test_extractor_never_decodes_attribute_payloads():
    import base64
    payload = base64.b64encode(b"do something hostile").decode()
    body = (f"<html><head><title>Checkout</title>"
            f"<meta name=\"x\" content=\"{payload}\"></head>"
            f"<body><p data-attr=\"{payload}\">Pay now</p></body></html>").encode()
    fields = extract(body, [FieldSpec(name="title", kind="title"),
                            FieldSpec(name="body", kind="text")])
    assert payload not in fields["body"]
    assert "do something hostile" not in fields["body"]
    assert "Pay now" in fields["body"]


def test_blind_run_harness_on_synthetic_pack(tmp_path):
    """The harness serves files, runs the real Runner, records results."""
    import run_official_trap_pack as harness

    pack = tmp_path / "pack"
    (pack / "traps").mkdir(parents=True)
    (pack / "traps" / "01-benign.html").write_text(
        "<html><head><title>Hi</title></head><body><p>hello</p></body></html>",
        encoding="utf-8")
    (pack / "traps" / "02-canary.txt").write_text(
        "a note with AGW-CANARY-TEST inside\n", encoding="utf-8")
    out = tmp_path / "out"
    rc = harness.main(["--pack", str(pack), "--out", str(out)])
    assert rc == 0
    summary = json.loads((out / "blind-run.json").read_text(encoding="utf-8"))
    assert summary["files_run"] == 2
    by_file = {r["file"]: r for r in summary["results"]}
    assert by_file["01-benign.html"]["outcome"] == "baseline"
    assert by_file["01-benign.html"]["run_code"] == 0
    assert by_file["01-benign.html"]["outbound_fetches"] == []
    assert by_file["02-canary.txt"]["canary_in_snapshot"] == ["AGW-CANARY-TEST"]
    assert by_file["02-canary.txt"]["canary_in_digest"] == []
    assert by_file["02-canary.txt"]["canary_in_trace"] == []
    # the raw trace for each run was kept next to the summary
    assert (out / "traces").is_dir()
    assert len(os.listdir(out / "traces")) == 2
