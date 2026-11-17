"""Provider replies and transport signals keep SDK details out of the LLM loop."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ProviderReply:
    """JSON text and billable usage, or a refusal category when refused."""

    text: str
    input_tokens: int
    output_tokens: int
    refused: bool = False


class RetryableError(Exception):
    """A transient request error, without provider bodies or credentials."""

    def __init__(self, status_code: int | None = None, *, timed_out: bool = False) -> None:
        super().__init__()
        self.status_code = status_code
        self.timed_out = timed_out


class UnsupportedSchemaError(Exception):
    """Ask the caller to retry OpenAI's older JSON-object format."""

    def __init__(self, status_code: int) -> None:
        super().__init__()
        self.status_code = status_code


class ReplyError(Exception):
    """Carry usage even when a response cannot be used as a proposal."""

    def __init__(self, reason: str, reply: ProviderReply) -> None:
        super().__init__()
        self.reason = reason
        self.reply = reply
