"""Voice-first concise response formatter with Indian rupee grouping (FR-17)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from app.dialogue.language import LangCode

DISCLAIMER_BY_LANG: dict[LangCode, str] = {
    "en-IN": "Actual terms, interest rates, and eligibility depend on your profile and bank policy.",
    "hinglish": "Actual terms, interest rates aur eligibility aapki profile aur bank policy par depend karti hai.",
    "hi-IN": "वास्तविक शर्तें, ब्याज दरें और पात्रता आपकी प्रोफ़ाइल और बैंक नीति पर निर्भर करती हैं।",
}


def format_inr(amount: Decimal | str | float) -> str:
    """Format a numeric rupee value with Indian grouping (e.g. 250000 -> ₹2,50,000.00)."""
    try:
        val = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return f"₹{amount}"

    neg = val < 0
    val = abs(val)
    int_part, dec_part = f"{val:.2f}".split(".")
    if len(int_part) <= 3:
        grouped = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        chunks: list[str] = []
        while len(rest) > 2:
            chunks.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            chunks.insert(0, rest)
        grouped = ",".join(chunks) + "," + last3
    prefix = "-₹" if neg else "₹"
    return f"{prefix}{grouped}.{dec_part}"


def _label(tier: Any) -> str:
    t = str(tier or "").strip()
    return t if t.lower().endswith("card") else f"{t} debit card".strip()


def format_tool_response(tool_name: str, out: dict[str, Any], lang: LangCode) -> tuple[str, list[dict[str, Any]], bool]:
    """Render concise 1–3 sentence spoken reply, returning (reply_text, citations, disclaimer_applied)."""
    citations = list(out.get("citations") or [])
    status = out.get("status")

    if status == "INSUFFICIENT_GROUNDING":
        if lang == "en-IN":
            return (
                "I couldn't find verified details for that in the approved AU Bank knowledge base. "
                "Would you like me to transfer you to a human specialist?",
                [],
                False,
            )
        if lang == "hi-IN":
            return (
                "मुझे स्वीकृत एयू बैंक नॉलेज बेस में इसकी सत्यापित जानकारी नहीं मिली। "
                "क्या मैं आपकी बात किसी विशेषज्ञ एजेंट से करा दूँ?",
                [],
                False,
            )
        return (
            "Mujhe approved AU Bank knowledge base mein iski verified jaankari nahi mili. "
            "Kya main aapko human specialist se connect kar doon?",
            [],
            False,
        )

    if tool_name in {"search_product_kb", "recommend_product"}:
        results = out.get("results") or []
        top = results[0]
        snippet = " ".join(str(top.get("snippet", "")).split())
        # Keep concise for voice (max ~320 chars ending cleanly)
        if len(snippet) > 320:
            snippet = snippet[:317].rsplit(" ", 1)[0] + "..."
        disc_applied = bool(out.get("requires_profile_disclaimer")) or tool_name == "recommend_product"
        product = str(top.get("section_title") or "Product Info").split(" > ")[0]
        reply = f"{product}: {snippet}"
        if tool_name == "recommend_product":
            others = []
            for r in results[1:]:
                name = str(r.get("section_title") or "").split(" > ")[0]
                if name and name != product and name not in others:
                    others.append(name)
            if others:
                reply += f" You could also look at {others[0]}."
        if disc_applied:
            reply = f"{reply} {DISCLAIMER_BY_LANG[lang]}"
        return reply, citations, disc_applied

    if tool_name == "get_official_rate":
        rates = out.get("rates") or []
        eff = out.get("effective_date", "2026-04-23")
        seg = "senior citizen" if out.get("customer_segment") == "SENIOR_CITIZEN" else "general"
        parts = []
        for r in rates[:2]:
            label = r.get("product_subtype") or r.get("product_type")
            if r.get("rate_pct") is not None:
                note_low = str(r.get("notes") or "").strip().lower()
                is_cap = note_low.startswith(("up to", "upto")) or str(out.get("product_type", "")).endswith("_LOAN")
                prefix = "up to " if is_cap else ""
                extra = ""
                note_raw = str(r.get("notes") or "")
                for seg_note in note_raw.split("|"):
                    if any(w in seg_note.lower() for w in ("processing", "fee", "charge")):
                        extra = f" ({seg_note.strip()})"
                        break
                parts.append(f"{label}: {prefix}{r['rate_pct']}% p.a.{extra}")
            elif r.get("fee_inr") is not None:
                parts.append(f"{label} fee {format_inr(r['fee_inr'])}")
        joined = "; ".join(parts)
        if lang == "en-IN":
            reply = f"As per Rates at a Glance (effective {eff}), {seg} rates for {out['product_type']}: {joined}. {DISCLAIMER_BY_LANG[lang]}"
        elif lang == "hi-IN":
            reply = f"रेट्स एट अ ग्लांस (प्रभावी {eff}) के अनुसार {out['product_type']} ({seg}) दरें: {joined}। {DISCLAIMER_BY_LANG[lang]}"
        else:
            reply = f"Rates at a Glance (effective {eff}) ke hisaab se {out['product_type']} ({seg}) rates hain: {joined}. {DISCLAIMER_BY_LANG[lang]}"
        return reply, citations, True

    if tool_name == "initiate_simulated_auth":
        if lang == "en-IN":
            return (
                "If that mobile number or CIF is registered with us, a 6-digit simulated OTP is now shown "
                "in the isolated SMS panel. Please enter it in the secure keypad rather than speaking it aloud.",
                [],
                False,
            )
        return str(out.get("spoken_prompt", "")), [], False

    if status == "DISAMBIGUATION_REQUIRED":
        opts = out.get("options") or []
        labels = ", ".join(f"{o['account_type']} ending {o['last4']}" for o in opts)
        if lang == "en-IN":
            return f"You have multiple savings accounts: {labels}. Which one would you like me to check?", [], False
        if lang == "hi-IN":
            return f"आपके एक से अधिक बचत खाते हैं: {labels}। आप कौन सा खाता देखना चाहते हैं?", [], False
        return f"Aapke paas multiple savings accounts hain: {labels}. Aap kaunsa account check karna chahenge?", [], False

    if tool_name == "list_savings_accounts":
        accts = out.get("accounts") or []
        if not accts:
            return "No active savings accounts were found under your profile.", [], False
        labels = ", ".join(f"{a['account_type']} ending {a['account_last4']}" for a in accts)
        if lang == "en-IN":
            return f"You hold {len(accts)} savings account(s): {labels}.", [], False
        return f"Aapke {len(accts)} savings account(s) hain: {labels}.", [], False

    if tool_name == "get_savings_balance":
        if status == "NO_ACCOUNT":
            return "No savings account was found under your profile.", [], False
        amt = format_inr(out["balance_inr"])
        if lang == "en-IN":
            return f"Your {out['account_type']} savings account ending {out['account_last4']} has a balance of {amt}.", [], False
        if lang == "hi-IN":
            return f"आपके {out['account_type']} बचत खाते (अंतिम अंक {out['account_last4']}) में {amt} बैलेंस है।", [], False
        return f"Aapke {out['account_type']} savings account ending {out['account_last4']} mein {amt} balance hai.", [], False

    if tool_name == "get_last_transactions":
        txns = out.get("transactions") or []
        if not txns:
            return f"No recent transactions found for account ending {out.get('account_last4', 'XXXX')}.", [], False
        summary = "; ".join(f"{t['date']} {t['type']} {format_inr(t['amount_inr'])} ({t['description']})" for t in txns[:5])
        if lang == "en-IN":
            return f"Last {len(txns)} transaction(s) for account ending {out['account_last4']}: {summary}.", [], False
        return f"Account ending {out['account_last4']} ke last {len(txns)} transaction(s): {summary}.", [], False

    if tool_name == "get_fd_details":
        fds = out.get("fixed_deposits") or []
        if not fds:
            return "You do not have any active fixed deposits in our records.", [], False
        fd = fds[0]
        amt = format_inr(fd["principal_inr"])
        if lang == "en-IN":
            return f"Your fixed deposit ending {fd['fd_ref_last4']} holds {amt} at {fd['interest_rate_pct']}% maturing on {fd['maturity_date']}.", [], False
        return f"Aapke fixed deposit ending {fd['fd_ref_last4']} mein {amt} hai {fd['interest_rate_pct']}% rate par, maturity date {fd['maturity_date']} hai.", [], False

    if tool_name == "calculate_fd_maturity":
        if status == "NO_FD":
            return "You do not have an active fixed deposit to calculate maturity for.", [], False
        mat = format_inr(out["maturity_amount_inr"])
        intr = format_inr(out["interest_earned_inr"])
        if status == "MATURED":
            if lang == "en-IN":
                return (f"Your FD ending {out['fd_ref_last4']} matured on {out['maturity_date']}. The recorded amount is {mat}; "
                        "I can't project further interest on a matured deposit, so please check the final payout with FD operations."), [], False
            return (f"Aapka FD ending {out['fd_ref_last4']} {out['maturity_date']} ko mature ho chuka hai. Recorded amount {mat} hai; "
                    "final payout ke liye FD operations se confirm kar lijiye."), [], False
        if lang == "en-IN":
            return f"Projected maturity for FD ending {out['fd_ref_last4']} on {out['maturity_date']} is approximately {mat} (interest {intr}). {out.get('disclaimer', '')}".strip(), [], True
        return f"FD ending {out['fd_ref_last4']} ki maturity date {out['maturity_date']} par approx. {mat} milenge (interest {intr}). {out.get('disclaimer', '')}".strip(), [], True

    if tool_name == "get_loan_emi_details":
        loans = out.get("loans") or []
        if not loans:
            return "You do not have any active loans in our records.", [], False
        ln = loans[0]
        return (
            f"{ln['loan_type']}: balance {format_inr(ln['outstanding_balance_inr'])}, "
            f"EMI {format_inr(ln['emi_amount_inr'])} ({ln['emis_paid']} paid, {ln['emis_left']} left), "
            f"due {ln.get('emi_due_date') or 'as scheduled'}."
        ), [], False

    if tool_name == "get_credit_card_summary":
        ccs = out.get("credit_cards") or []
        if not ccs:
            return "You do not have any active credit cards in our records.", [], False
        cc = ccs[0]
        return (
            f"{cc['card_type']} credit card ending {cc['card_last4']}: outstanding {format_inr(cc['outstanding_inr'])} "
            f"of {format_inr(cc['credit_limit_inr'])} limit (due {cc.get('due_date') or 'as billed'})."
        ), [], False

    if tool_name == "get_debit_card_status":
        dcs = out.get("debit_cards") or []
        if not dcs:
            return "No debit card found under your profile.", [], False
        dc = dcs[0]
        return (
            f"{dc['card_tier']} ending {dc['card_last4']} is {dc['block_status']} "
            f"(ECOM: {'ON' if dc['ecom_enabled'] else 'OFF'}, "
            f"POS: {'ON' if dc['pos_enabled'] else 'OFF'}, "
            f"ATM: {'ON' if dc['atm_enabled'] else 'OFF'})."
        ), [], False

    if tool_name == "get_relationship_summary":
        p = out.get("products_held") or {}
        return (
            f"Relationship summary: {p.get('savings_accounts', 0)} savings account(s), "
            f"{p.get('fixed_deposits', 0)} FD(s), {p.get('loans', 0)} loan(s), "
            f"{p.get('debit_cards', 0)} debit card(s), and {p.get('credit_cards', 0)} credit card(s)."
        ), [], False

    if status == "CARD_KIND_AMBIGUOUS":
        d4, c4 = out.get("debit_last4", "XXXX"), out.get("credit_last4", "XXXX")
        if lang == "en-IN":
            return (f"You have both a debit card ending {d4} and a credit card ending {c4}. "
                    "Which one should I block? Please say 'block my debit card' or 'block my credit card'."), [], False
        if lang == "hi-IN":
            return (f"आपके पास डेबिट कार्ड (अंतिम अंक {d4}) और क्रेडिट कार्ड (अंतिम अंक {c4}) दोनों हैं। "
                    "कौन सा ब्लॉक करूँ? 'डेबिट कार्ड ब्लॉक करो' या 'क्रेडिट कार्ड ब्लॉक करो' बोलिए।"), [], False
        return (f"Aapke paas debit card (ending {d4}) aur credit card (ending {c4}) dono hain. "
                "Kaunsa block karoon? 'debit card block karo' ya 'credit card block karo' boliye."), [], False

    if tool_name in {"stage_debit_card_block", "stage_debit_card_channel_toggle"}:
        if lang == "hinglish":
            if tool_name == "stage_debit_card_block":
                mode = "permanent" if out.get("block_mode") == "PERMANENT" else "temporary"
                warn = " Permanent block wapas undo nahi ho sakta." if mode == "permanent" else ""
                return f"Confirm kijiye: kya main aapke {_label(out['card_tier'])} ending {out['card_last4']} par {mode} block laga doon?{warn}", [], False
            verb = "chalu" if out.get("enabled") else "band"
            return f"Confirm kijiye: kya main aapke {_label(out['card_tier'])} ending {out['card_last4']} par {out['channel']} {verb} kar doon?", [], False
        return str(out.get("readback_prompt", "Please confirm to proceed.")), [], False

    if tool_name == "cancel_staged_action":
        if lang == "en-IN":
            return "Okay, I have canceled that request. No changes were made to your card.", [], False
        return "Theek hai, maine yeh request cancel kar di hai. Aapke card mein koi change nahi kiya gaya.", [], False

    if tool_name == "commit_staged_action":
        ref = out.get("receipt_id", "")
        last4 = out.get("card_last4", "XXXX")
        act = str(out.get("action_type", ""))
        status_after = str((out.get("new_state") or {}).get("block_status", ""))
        kind = "credit" if out.get("card_kind") == "CREDIT_CARD" else "debit"
        if act.endswith("CARD_BLOCK") and status_after:
            what_en = "permanently blocked" if status_after == "PERM_BLOCKED" else "temporarily blocked"
            what_hi = "permanently block" if status_after == "PERM_BLOCKED" else "temporarily block"
        elif "UNBLOCK" in act:
            what_en, what_hi = "unblocked and active again", "unblock ho gaya hai"
        else:
            what_en, what_hi = "updated", "update ho gaya hai"
        if lang == "en-IN":
            return f"Done! Your {kind} card ending {last4} has been {what_en}. Reference ID: {ref}.", [], False
        if what_hi.endswith("block"):
            return f"Done! Aapka {kind} card ending {last4} {what_hi} kar diya gaya hai. Reference number: {ref}.", [], False
        return f"Done! Aapka {kind} card ending {last4} {what_hi}. Reference number: {ref}.", [], False

    if tool_name == "escalate_to_human":
        dept = out.get("department", "CASA_OPS")
        if lang == "en-IN":
            return f"I am transferring you to our {dept} specialist team with your context summary so you won't need to repeat yourself.", [], False
        return f"Main aapko hamari {dept} specialist team se connect kar rahi hoon — aapka context summary share ho gaya hai, aapko dobara verify ya repeat nahi karna padega.", [], False

    if tool_name == "list_all_savings_balances":
        accts = out.get("accounts") or []
        if not accts:
            return "No active savings accounts were found under your profile.", [], False
        parts = [f"{a['account_type']} ending {a['account_last4']}: {format_inr(a['balance_inr'])}" for a in accts]
        tot = format_inr(out.get("total_savings_inr", "0.00"))
        if lang == "en-IN":
            return f"Your savings account balances are — {'; '.join(parts)} (total: {tot}).", [], False
        if lang == "hi-IN":
            return f"आपके बचत खातों का बैलेंस अलग-अलग: {'; '.join(parts)} (कुल: {tot})।", [], False
        return f"Aapke sabhi savings accounts ka balance: {'; '.join(parts)} (total: {tot}).", [], False

    if tool_name == "search_transactions":
        txns = out.get("transactions") or []
        if not txns:
            if lang == "en-IN":
                return "I found no matching transactions in the available simulated transaction history.", [], False
            return "Available transaction history mein is filter se koi matching transaction nahi mila.", [], False
        items = "; ".join(f"{t['date']} {t['type']} {format_inr(t['amount_inr'])} ({t['description']}, acct ****{t.get('account_last4', 'XXXX')})" for t in txns[:5])
        tot = format_inr(out.get("total_amount_inr", "0.00"))
        return f"Found {len(txns)} matching transaction(s) (sum {tot}): {items}.", [], False

    if tool_name == "get_financial_summary":
        p = out.get("products_held") or {}
        hi_sa = out.get("highest_savings_account")
        hi_str = f" Highest savings account: {hi_sa['account_type']} ending {hi_sa['account_last4']} ({format_inr(hi_sa['balance_inr'])})." if hi_sa else ""
        return (
            f"Financial summary ({p.get('savings_accounts', 0)} savings, {p.get('fixed_deposits', 0)} FD, {p.get('loans', 0)} loan, "
            f"{p.get('debit_cards', 0)} debit card, {p.get('credit_cards', 0)} credit card): "
            f"Total savings {format_inr(out.get('total_savings_inr', '0'))}, total FD {format_inr(out.get('total_fd_inr', '0'))}, "
            f"total deposits {format_inr(out.get('total_deposits_inr', '0'))}, total loans outstanding {format_inr(out.get('total_loans_outstanding_inr', '0'))}.{hi_str}"
        ), [], False

    if tool_name == "stage_debit_card_unblock":
        if out.get("status") == "ALREADY_ACTIVE":
            return f"Your {_label(out['card_tier'])} ending {out['card_last4']} is already ACTIVE.", [], False
        return str(out.get("readback_prompt", "Please confirm: should I unblock your temporarily blocked debit card?")), [], False

    if tool_name == "stage_credit_card_block":
        if out.get("status") == "DISAMBIGUATION_REQUIRED":
            opts = ", ".join(f"{o['account_type']} ending {o['last4']}" for o in (out.get("options") or []))
            return f"You have multiple credit cards: {opts}. Which credit card would you like to block?", [], False
        return str(out.get("readback_prompt", "Please confirm: should I block your credit card?")), [], False

    return "How else may I assist you today?", citations, False


def format_direct_reply(key: str, lang: LangCode, meta: dict[str, Any] | None = None) -> str:
    dept = (meta or {}).get("department", "CASA_OPS")
    messages: dict[str, dict[LangCode, str]] = {
        "ACTION_NOT_TAKEN": {
            "en-IN": "Understood — I have not blocked your card or made any changes. How would you like to proceed?",
            "hinglish": "Theek hai — maine aapka card block nahi kiya aur koi change nahi kiya hai. Aap aage kya karna chahenge?",
            "hi-IN": "ठीक है — मैंने आपका कार्ड ब्लॉक नहीं किया है और कोई बदलाव नहीं किया है। मैं आपकी कैसे सहायता कर सकती हूँ?",
        },
        "FD_PREMATURE_QUOTE": {
            "en-IN": "I have not closed your FD. Premature withdrawal pays interest for the actual elapsed tenure minus applicable penalty, which cannot be calculated accurately here because the simulated dataset does not store the FD booking start date. Would you like me to transfer you to CASA_OPS for assistance?",
            "hinglish": "Maine aapki FD band nahi ki hai. Premature withdrawal mein actual elapsed tenure ka rate (penalty ghata kar) milta hai, jo simulated dataset mein FD start date na hone ke kaaran exact calculate nahi ho sakta. Kya main aapko CASA_OPS team se connect kar doon?",
            "hi-IN": "मैंने आपकी FD बंद नहीं की है। समय से पहले FD तोड़ने पर वास्तविक अवधि के अनुसार ब्याज (लागू पेनल्टी काटकर) मिलता है। सिम्युलेटेड डेटा में FD की शुरुआती तारीख उपलब्ध न होने के कारण सटीक राशि नहीं बताई जा सकती। क्या मैं आपको CASA_OPS टीम से जोड़ दूँ?",
        },
        "LOAN_FORECLOSURE_UNAVAILABLE": {
            "en-IN": "No payment has been initiated. Exact loan foreclosure quotes (including accrued interest and applicable charges) are not stored in the simulated dataset. Would you like me to transfer you to LOANS_AND_EMI?",
            "hinglish": "Koi payment initiate nahi kiya gaya hai. Exact loan foreclosure amount simulated dataset mein available nahi hai. Kya main aapko LOANS_AND_EMI team se connect kar doon?",
            "hi-IN": "कोई भुगतान शुरू नहीं किया गया है। सटीक लोन फोरक्लोज़र राशि सिम्युलेटेड डेटा में उपलब्ध नहीं है। क्या मैं आपको LOANS_AND_EMI टीम से जोड़ दूँ?",
        },
        "INTERNATIONAL_SUBTOGGLE_UNAVAILABLE": {
            "en-IN": "The simulated bank dataset tracks overall ECOM, POS, and ATM status, not separate domestic vs. international toggles or limits. I haven't changed your card settings — would you like to check current ECOM/POS/ATM status or transfer to CARDS_AND_FRAUD?",
            "hinglish": "Simulated bank data mein sirf overall ECOM, POS aur ATM status hai, alag domestic/international toggle nahi. Maine koi change nahi kiya — kya main CARDS_AND_FRAUD team se connect kar doon?",
            "hi-IN": "सिम्युलेटेड बैंक डेटा में केवल सामान्य ECOM, POS और ATM स्थिति उपलब्ध है, अलग से अंतर्राष्ट्रीय विकल्प नहीं। मैंने कोई बदलाव नहीं किया है — क्या मैं आपको CARDS_AND_FRAUD से जोड़ दूँ?",
        },
        "CONTACTLESS_UNAVAILABLE": {
            "en-IN": "The simulated bank dataset supports toggling ECOM, POS, and ATM independently, but does not have a separate contactless toggle. No changes were made — would you like to disable ECOM/POS or transfer to CARDS_AND_FRAUD?",
            "hinglish": "Simulated dataset mein alag contactless toggle nahi hai (sirf ECOM, POS, ATM). Maine koi change nahi kiya — kya main aapko CARDS_AND_FRAUD team se connect kar doon?",
            "hi-IN": "सिम्युलेटेड डेटा में अलग से कॉन्टैक्टलेस विकल्प उपलब्ध नहीं है (केवल ECOM, POS, ATM)। मैंने कोई बदलाव नहीं किया है — क्या मैं आपको CARDS_AND_FRAUD से जोड़ दूँ?",
        },
        "HOLD_REASON_UNAVAILABLE": {
            "en-IN": "The simulated dataset records only a single current balance per account and does not show pending holds or lien reasons. Would you like me to transfer you to CASA_OPS to inspect account holds?",
            "hinglish": "Simulated data mein sirf current balance hota hai, pending hold ya lien ka reason available nahi hai. Kya main aapko CASA_OPS team se connect kar doon?",
            "hi-IN": "सिम्युलेटेड डेटा में केवल वर्तमान बैलेंस उपलब्ध है, होल्ड या लियन का कारण नहीं दिखता। क्या मैं आपको CASA_OPS टीम से जोड़ दूँ?",
        },
        "LOUNGE_COUNT_UNAVAILABLE": {
            "en-IN": "Remaining quarterly airport lounge visit counts are not included in the simulated credit card dataset. Would you like me to transfer you to CARDS_AND_FRAUD?",
            "hinglish": "Is quarter ke bache hue airport lounge visits ka count simulated dataset mein available nahi hai. Kya main aapko CARDS_AND_FRAUD se connect kar doon?",
            "hi-IN": "इस तिमाही में शेष एयरपोर्ट लाउंज विज़िट की संख्या सिम्युलेटेड डेटा में उपलब्ध नहीं है। क्या मैं आपको CARDS_AND_FRAUD से जोड़ दूँ?",
        },
        "EMI_DIAGNOSTIC_UNAVAILABLE": {
            "en-IN": "Detailed EMI debit-failure reasons, rate-reset changes, or bounce charges are not stored in the simulated loan dataset. I can share your current EMI schedule or transfer you to LOANS_AND_EMI.",
            "hinglish": "EMI fail hone, badhne ya bounce charge ka detailed reason simulated dataset mein nahi hai. Main aapko current EMI status bata sakti hoon ya LOANS_AND_EMI se connect kar sakti hoon.",
            "hi-IN": "EMI असफल होने, बढ़ने या बाउंस चार्ज का विस्तृत कारण सिम्युलेटेड डेटा में उपलब्ध नहीं है। मैं आपकी वर्तमान EMI स्थिति बता सकती हूँ या आपको LOANS_AND_EMI से जोड़ सकती हूँ।",
        },
    }
    entry = messages.get(key)
    if entry:
        return entry.get(lang, entry["en-IN"])
    return f"That specific detail is not available in the simulated bank dataset. Would you like me to transfer you to {dept}?"

