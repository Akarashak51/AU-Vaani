"""Context-aware multilingual dialogue manager (EN / HI / Hinglish)."""
from app.dialogue.formatter import format_inr
from app.dialogue.language import detect_language
from app.dialogue.manager import DialogueManager, DialogueTurnResponse
from app.dialogue.nlu import ParsedIntent, parse_utterance

__all__ = [
    "DialogueManager",
    "DialogueTurnResponse",
    "ParsedIntent",
    "detect_language",
    "format_inr",
    "parse_utterance",
]
