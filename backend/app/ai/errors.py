from app.ai.contracts import Outcome, TokenUsage

MESSAGES = {
    Outcome.TIMEOUT: "The AI provider timed out.",
    Outcome.CONNECTION: "The AI provider could not be reached.",
    Outcome.PROVIDER_QUOTA: "The AI provider's quota is temporarily exhausted.",
    Outcome.CREDENTIALS: "The AI provider rejected its credentials or permissions.",
    Outcome.REFUSED: "The AI provider could not fulfill this request.",
    Outcome.EMPTY: "The AI provider returned no content.",
    Outcome.INVALID_OUTPUT: "The AI provider returned invalid structured output.",
    Outcome.TRUNCATED_OUTPUT: "The AI provider reached its output token limit.",
    Outcome.REQUEST_REJECTED: "The AI provider rejected the request.",
    Outcome.SDK_ERROR: "The AI SDK could not send or decode the request.",
    Outcome.PROVIDER_ERROR: "The AI provider request failed.",
}


class AIError(Exception):
    pass


class AIConfigurationError(AIError):
    pass


class AIInputError(AIError):
    pass


class AIAccountError(AIError):
    pass


class AIQuotaError(AIError):
    def __init__(self, scope: str):
        self.scope = scope
        super().__init__(f"The {scope} daily AI request limit was reached.")


class AIProviderError(AIError):
    def __init__(self, outcome: Outcome, usage: TokenUsage = TokenUsage()):
        self.outcome = outcome
        self.usage = usage
        super().__init__(MESSAGES[outcome])
