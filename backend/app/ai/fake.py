from app.ai.contracts import ProviderResponse
from app.ai.errors import AIProviderError


class FakeProvider:
    name = "fake"
    model = "offline-fake"

    def __init__(self, response: ProviderResponse | AIProviderError = ProviderResponse('{"destination":"Synthetic Kyoto"}')):
        self.response = response

    def generate(self, prompt: str, schema: dict, max_output_tokens: int) -> ProviderResponse:
        if isinstance(self.response, AIProviderError):
            raise self.response
        return self.response
