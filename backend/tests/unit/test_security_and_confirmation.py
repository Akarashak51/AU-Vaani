"""Unit tests for PII masking middleware, confirmation classifier & disambiguation."""
import unittest

from app.mock_bank.disambiguation import AccountOption, resolve_savings_account
from app.security.confirmation import evaluate_confirmation
from app.security.redactor import (
    mask_account,
    mask_card,
    mask_cif,
    mask_mobile,
    mask_name_for_audit,
    redact_text,
)


class TestSecurityAndConfirmation(unittest.TestCase):
    def test_masking_helpers(self) -> None:
        self.assertEqual(mask_account("26011234564821"), "XXXX4821")
        self.assertEqual(mask_card("4111-1111-1111-9104"), "XXXX-XXXX-XXXX-9104")
        self.assertEqual(mask_mobile("+91 9876543210"), "XXXXXX3210")
        self.assertEqual(mask_cif("CIF100492"), "CIF***492")
        self.assertEqual(mask_name_for_audit("Rohan Sharma"), "R. Sharma")

    def test_redact_text_preserves_refs_and_dates(self) -> None:
        sample = "Ref AUV-TXN-849201 on 2026-04-23 for CIF100492 mobile 9876543210"
        res = redact_text(sample)
        self.assertIn("AUV-TXN-849201", res.text)
        self.assertIn("2026-04-23", res.text)
        self.assertIn("CIF***492", res.text)
        self.assertIn("XXXXXX3210", res.text)
        self.assertNotIn("9876543210", res.text)

    def test_confirmation_affirmatives_and_vetoes(self) -> None:
        for ok_phrase in ("Yes, confirm", "Haan band kar do", "जी हाँ", "ब्लॉक कर दो", "bilkul"):
            self.assertTrue(evaluate_confirmation(ok_phrase).confirmed, f"Should confirm: {ok_phrase}")
        for bad_phrase in ("Haan, shayad baad mein kar do", "Yes wait cancel", "नहीं मत करो", "maybe later", "ok hmm"):
            self.assertFalse(evaluate_confirmation(bad_phrase).confirmed, f"Should reject: {bad_phrase}")

    def test_multi_account_disambiguation(self) -> None:
        accts = [
            AccountOption("1", "Value", "1234"),
            AccountOption("2", "Royale", "5678"),
            AccountOption("3", "Digital", "9012"),
        ]
        self.assertEqual(resolve_savings_account(accts).status, "DISAMBIGUATION_REQUIRED")
        self.assertEqual(resolve_savings_account(accts, hint_type="Royale").account.account_last4, "5678")
        self.assertEqual(resolve_savings_account(accts, hint_last4="9012").account.account_type, "Digital")


    def test_redact_text_preserves_rupee_amounts_during_otp_pending(self) -> None:
        for phrase in ("My balance is ₹250000 right now", "Rs 150000 transfer", "Rs. 120000 FD", "INR 500000 limit"):
            res = redact_text(phrase, otp_pending=True)
            self.assertEqual(res.text, phrase, f"Currency amount was wrongly redacted: {res.text}")
            self.assertFalse(res.otp_detected)
        bare = redact_text("482913", otp_pending=True)
        self.assertEqual(bare.text, "[REDACTED_OTP]")
        self.assertTrue(bare.otp_detected)


class TestRateLimiterFailClosed(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limiter_enforces_limit_and_fails_closed(self) -> None:
        from app.control_plane.errors import ControlPlaneUnavailableError
        from app.security.rate_limiter import RedisRateLimiter
        from tests.fakes import FakeAsyncRedis

        fake = FakeAsyncRedis()
        rl = RedisRateLimiter(fake)
        for _ in range(5):
            self.assertTrue(await rl.allow_ws_connection("127.0.0.1", limit=5))
        self.assertFalse(await rl.allow_ws_connection("127.0.0.1", limit=5))

        fake.offline = True
        with self.assertRaises(ControlPlaneUnavailableError) as exc:
            await rl.allow_ws_connection("127.0.0.1")
        self.assertEqual(exc.exception.http_status, 503)

if __name__ == "__main__":
    unittest.main()
