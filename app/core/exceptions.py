"""Domain-level failures, independent of HTTP route handling."""


class MandiAssistantError(Exception):
    """Base error for the assistant's services."""


class AgmarknetError(MandiAssistantError):
    """Agmarknet returned an invalid response or could not be reached."""


class LLMServiceError(MandiAssistantError):
    """The language provider failed; provider details must not reach clients or logs."""


class QueryAgmarknetError(AgmarknetError):
    """A market failure with the already-selected reply language."""

    def __init__(self, reason: str, language: str) -> None:
        super().__init__(reason)
        self.language = language
