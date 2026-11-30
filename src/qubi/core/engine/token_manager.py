"""토큰 매니저 - 토큰 사용량 추적 및 컨텍스트 윈도우 관리.

LLM 컨텍스트 윈도우 내에서 토큰 예산을 관리하고,
프롬프트 + 컨텍스트 + 출력의 토큰 할당을 최적화한다.
"""

from dataclasses import dataclass


@dataclass
class TokenBudget:
    """토큰 예산 할당."""

    total: int
    system_prompt: int
    context: int
    query: int
    output: int
    remaining: int


class TokenManager:
    """토큰 예산 관리 및 컨텍스트 윈도우 최적화."""

    def __init__(self, max_model_len: int = 32768) -> None:
        """매니저 초기화.

        Args:
            max_model_len: 모델 최대 컨텍스트 길이.
        """
        self._max_model_len = max_model_len
        self._tokenizer = None

    def count_tokens(self, text: str) -> int:
        """텍스트의 토큰 수를 계산.

        Args:
            text: 토큰 수를 계산할 텍스트.

        Returns:
            토큰 수.
        """
        ...

    def allocate_budget(
        self,
        system_prompt: str,
        query: str,
        *,
        max_output_tokens: int = 4096,
    ) -> TokenBudget:
        """시스템 프롬프트와 쿼리를 기반으로 토큰 예산을 할당.

        Args:
            system_prompt: 시스템 프롬프트.
            query: 사용자 쿼리.
            max_output_tokens: 출력에 할당할 최대 토큰 수.

        Returns:
            토큰 예산 할당 결과.
        """
        ...

    def truncate_context(self, context: str, max_tokens: int) -> str:
        """컨텍스트를 주어진 토큰 한도 내로 자름.

        Args:
            context: 자를 컨텍스트 텍스트.
            max_tokens: 최대 허용 토큰 수.

        Returns:
            잘린 컨텍스트.
        """
        ...
