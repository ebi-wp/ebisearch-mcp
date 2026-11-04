"""Problems that can happen when talking to EBI Search.

Contains no MCP code: the tools decide how each problem is explained to the AI.
"""


class EBISearchError(Exception):
    """Something went wrong with an EBI Search request."""


class InvalidQueryError(EBISearchError):
    """The search text is empty, too long, or rejected by EBI Search."""


class EBISearchUnavailableError(EBISearchError):
    """EBI Search could not be reached or had a server error."""


class EBISearchTimeoutError(EBISearchUnavailableError):
    """EBI Search did not answer in time."""


class UnexpectedResponseError(EBISearchError):
    """EBI Search answered, but not in the expected format or size."""


class ResponseTooLargeError(UnexpectedResponseError):
    """EBI Search's answer was larger than allowed."""
