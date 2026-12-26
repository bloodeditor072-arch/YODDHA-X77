class PipelineError(RuntimeError):
    """A user-actionable production or publishing failure."""


class ProviderError(PipelineError):
    """An external provider returned an unusable response."""
