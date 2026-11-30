"""프롬프트 매니저 - 통신 도메인 특화 프롬프트 템플릿 관리.

도메인별 시스템 프롬프트, few-shot 예제, 프롬프트 체이닝을
관리하고 최적 프롬프트를 구성한다.
"""

from dataclasses import dataclass, field


@dataclass
class PromptTemplate:
    """프롬프트 템플릿."""

    name: str
    system_prompt: str
    user_template: str
    domain: str
    few_shot_examples: list[dict] = field(default_factory=list)


class PromptManager:
    """통신 도메인 특화 프롬프트 템플릿을 관리."""

    def __init__(self, template_dir: str | None = None) -> None:
        """매니저 초기화.

        Args:
            template_dir: 프롬프트 템플릿 디렉토리 경로.
        """
        self._templates: dict[str, PromptTemplate] = {}

    def load_templates(self, directory: str) -> None:
        """디렉토리에서 프롬프트 템플릿을 로드.

        Args:
            directory: 템플릿 파일이 있는 디렉토리.
        """
        ...

    def get_template(self, name: str) -> PromptTemplate:
        """이름으로 템플릿을 조회.

        Args:
            name: 템플릿 이름.

        Returns:
            프롬프트 템플릿.
        """
        ...

    def render(
        self,
        template_name: str,
        *,
        query: str,
        context: str | None = None,
        domain: str | None = None,
    ) -> str:
        """템플릿을 렌더링하여 최종 프롬프트를 생성.

        Args:
            template_name: 사용할 템플릿 이름.
            query: 사용자 질의.
            context: RAG 검색 컨텍스트.
            domain: 통신 도메인.

        Returns:
            렌더링된 프롬프트 문자열.
        """
        ...

    def register_template(self, template: PromptTemplate) -> None:
        """새 프롬프트 템플릿을 등록.

        Args:
            template: 등록할 프롬프트 템플릿.
        """
        ...
