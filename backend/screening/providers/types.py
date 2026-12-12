from dataclasses import dataclass, field


@dataclass
class ProviderResponse:
    result: dict
    request_id: str = ""
    response_id: str = ""
    model: str = ""
    usage: dict = field(default_factory=dict)


class ProviderError(Exception):
    """Only sanitized messages/metadata may be stored or shown by the worker."""
    def __init__(self, code, message, *, uncertain=False, metadata=None):
        super().__init__(message)
        self.code = code
        self.uncertain = uncertain
        self.metadata = metadata or {}
