"""Errors that inbound adapters can translate into CLI or HTTP responses."""


class StudioError(Exception):
    """Base application error."""


class ProviderNotAllowedError(StudioError):
    """A provider is not explicitly classified as free."""


class ProviderNotFoundError(StudioError):
    """The requested provider has not been registered."""


class DuplicateProviderError(StudioError):
    """A provider ID is already registered."""


class ConversationNotFoundError(StudioError):
    """The requested conversation does not exist."""


class ConversationConflictError(StudioError):
    """Another turn changed a conversation before this turn could be saved."""


class ProviderResponseError(StudioError):
    """A provider failed or returned an invalid response."""
