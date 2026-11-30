"""Domain errors. The API layer maps each one to an HTTP status."""


class DocAgentError(Exception):
    """Base class for errors that are safe to report to the client."""


class NotFoundError(DocAgentError):
    """A session, file, version or blob does not exist."""


class FileTooLargeError(DocAgentError):
    """The upload exceeds the configured size limit."""


class UnsupportedFileError(DocAgentError):
    """The file type is not on the allowlist."""


class SessionBusyError(DocAgentError):
    """A reply is already being generated for this chat session."""


class UnsafeFileError(DocAgentError):
    """The file failed a safety check (macros, zip bomb, encrypted, oversized image, ...)."""


class SchemaMissingError(RuntimeError):
    """The database has not been prepared. Raised at start-up, never reported to a client."""
