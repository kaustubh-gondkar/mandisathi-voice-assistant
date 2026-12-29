"""Domain-level failures, independent of HTTP route handling."""


class MandiAssistantError(Exception):
    """Base error for the assistant's services."""


class AgmarknetError(MandiAssistantError):
    """Agmarknet returned an invalid response or could not be reached."""
