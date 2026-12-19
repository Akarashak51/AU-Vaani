"""Regression tests for the v1.1.1 fixes (KB chunking, snippets, language, card ambiguity, wording)."""
from __future__ import annotations

from pathlib import Path

from data.ingestion.ingest_kb import chunk_docx_blocks

from app.dialogue.formatter import format_tool_response
from app.dialogue.language import detect_language
from app.dialogue.nlu import parse_utterance
from app.kb.repository import best_snippet

ROOT = Path(__file__).resolve().parents[3]


def test_chunker_splits_by_product_and_section() -> None:
    blocks = [
        ("h", "AU Royale Savings Account"),
        ("h", "Key Benefits"),
        ("p", "8 complimentary domestic airport lounge accesses per year."),
        ("h", "Charges"),
        ("p", "Balance Requirement: Rs 1 lakh AMB."),
        ("h", "AU Kids Savings Account"),
        ("h", "Key Benefits"),
        ("p", "Visa Gold debit card for children."),
    ]
    chunks = chunk_docx_blocks(blocks, "doc")
    titles = [t for t, _ in chunks]
    assert any(t.startswith("AU Royale Savings Account") for t in titles)
    assert any(t.startswith("AU Kids Savings Account") for t in titles)
    royale = next(c for t, c in chunks if t.startswith("AU Royale"))
    assert "lounge" in royale and "Kids" not in royale


def test_chunker_dedupes_and_bounds_size() -> None:
    blocks = [("h", "AU Value Savings Account"), ("h", "Key Benefits"), ("p", "x" * 40 + ".")] * 2
    assert len(chunk_docx_blocks(blocks, "doc")) == 1
    long_blocks = [("h", "AU Big Loan"), ("h", "Details")] + [("p", f"Sentence number {i} is here.") for i in range(200)]
    assert all(len(c) < 1300 for _, c in chunk_docx_blocks(long_blocks, "doc"))


def test_best_snippet_prefers_query_sentences() -> None:
    content = "AU Royale Savings Account. Interest up to 6.75%. Eight lounge visits per year. Locker discount of 50%."
    assert "lounge" in best_snippet(content, "does it give lounge access", max_chars=60)


def test_digit_only_turn_does_not_flip_to_hinglish() -> None:
    assert detect_language("7107420369", previous="auto") == "en-IN"
    assert detect_language("7107420369", previous="hi-IN") == "hi-IN"


def test_generic_card_block_is_flagged_ambiguous_but_explicit_is_not() -> None:
    p = parse_utterance("My card is missing. Please block it immediately.", state="AUTH_VERIFIED")
    assert p.tool_name == "stage_debit_card_block" and p.args.get("card_kind_unspecified") is True
    p2 = parse_utterance("block my debit card", state="AUTH_VERIFIED")
    assert not p2.args.get("card_kind_unspecified")
    p3 = parse_utterance("block my credit card", state="AUTH_VERIFIED")
    assert p3.tool_name == "stage_credit_card_block"


def test_ambiguity_and_commit_replies() -> None:
    txt, _, _ = format_tool_response(
        "stage_debit_card_block", {"status": "CARD_KIND_AMBIGUOUS", "debit_last4": "6201", "credit_last4": "1139"}, "en-IN"
    )
    assert "debit card ending 6201" in txt and "credit card ending 1139" in txt
    done, _, _ = format_tool_response(
        "commit_staged_action",
        {"receipt_id": "R1", "card_last4": "3257", "action_type": "DEBIT_CARD_BLOCK", "new_state": {"block_status": "TEMP_BLOCKED"}},
        "en-IN",
    )
    assert "temporarily blocked" in done and "R1" in done


def test_product_question_never_dead_ends() -> None:
    for q in ("What are the charges for AU Value savings account?", "Which account is best for kids?"):
        assert parse_utterance(q, state="UNVERIFIED").tool_name == "search_product_kb"


def test_card_label_has_no_duplicate_word() -> None:
    txt, _, _ = format_tool_response(
        "stage_debit_card_block",
        {"staged": True, "card_tier": "Platinum Debit Card", "card_last4": "1", "block_mode": "TEMPORARY",
         "readback_prompt": "Please confirm: should I place a temporary block on your Platinum Debit Card ending 1?"},
        "hinglish",
    )
    assert "debit card debit card" not in txt.lower()
