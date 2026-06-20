from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class LLMConfig:
    provider: str = "mock"
    model_name: str = "stub-model"
    api_key: str = ""
    base_url: str = ""
    temperature: float = 0.1
    max_tokens: int = 4000
    timeout: int = 60
    retry_count: int = 3
    retry_delay: float = 1.0


@dataclass
class LLMResponse:
    content: str
    raw_response: Dict[str, Any] = field(default_factory=dict)
    tokens_used: int = 0
    completion_time: float = 0.0
    success: bool = True
    error_message: str = ""


class BaseLLMProvider(ABC):
    def __init__(self, config: LLMConfig):
        self.config = config

    @abstractmethod
    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> LLMResponse:
        pass

    @abstractmethod
    def generate_with_structured_output(
        self, prompt: str, system_prompt: Optional[str] = None
    ) -> Dict[str, Any]:
        pass


class MockLLMProvider(BaseLLMProvider):
    def __init__(self, config: Optional[LLMConfig] = None):
        super().__init__(config or LLMConfig())
        self._call_count = 0
        self._simulate_delay = True

    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> LLMResponse:
        start_time = time.time()

        if self._simulate_delay:
            time.sleep(0.1)

        self._call_count += 1

        mock_response = f"""
基于提供的文书内容，抽取结果如下：

这是模拟的LLM响应。
实际使用时请配置真实的LLM provider。
        """

        return LLMResponse(
            content=mock_response.strip(),
            raw_response={"mock": True, "call_count": self._call_count},
            tokens_used=len(prompt) // 4,
            completion_time=time.time() - start_time,
            success=True,
        )

    def generate_with_structured_output(
        self, prompt: str, system_prompt: Optional[str] = None
    ) -> Dict[str, Any]:
        response = self.generate(prompt, system_prompt)
        try:
            return json.loads(response.content)
        except json.JSONDecodeError:
            return {
                "_raw": response.content,
                "_note": "LLM返回格式不是有效的JSON，已返回原始内容",
            }


class LLMClient:
    _instance: Optional["LLMClient"] = None
    _initialized: bool = False

    def __new__(cls) -> "LLMClient":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if not self._initialized:
            self._initialized = True
            self._provider: Optional[BaseLLMProvider] = None
            self._config: Optional[LLMConfig] = None

    def initialize(self, config: Optional[LLMConfig] = None) -> None:
        self._config = config or LLMConfig()
        self._provider = self._create_provider(self._config)

    def _create_provider(self, config: LLMConfig) -> BaseLLMProvider:
        provider_map = {
            "mock": MockLLMProvider,
            "openai": MockLLMProvider,
            "anthropic": MockLLMProvider,
            "azure": MockLLMProvider,
            "qwen": MockLLMProvider,
            "deepseek": MockLLMProvider,
        }
        provider_class = provider_map.get(config.provider, MockLLMProvider)
        return provider_class(config)

    @property
    def provider(self) -> BaseLLMProvider:
        if self._provider is None:
            self.initialize()
        assert self._provider is not None
        return self._provider

    def generate(self, prompt: str, system_prompt: Optional[str] = None) -> LLMResponse:
        return self.provider.generate(prompt, system_prompt)

    def generate_with_structured_output(
        self, prompt: str, system_prompt: Optional[str] = None
    ) -> Dict[str, Any]:
        return self.provider.generate_with_structured_output(prompt, system_prompt)

    def extract_fields(self, prompt: str) -> Dict[str, Any]:
        system_prompt = """
你是一个专业的法律文书要素抽取助手。请从给定的法律文书中抽取出结构化的字段。
要求：
1. 严格按照JSON格式返回
2. 只返回抽取到的字段值，不要返回解释性文字
3. 对于未抽取到的字段，返回null
4. 确保字段值的格式正确，特别是日期、金额等类型
        """

        try:
            result = self.generate_with_structured_output(prompt, system_prompt)
            return result
        except Exception as e:
            return {"_error": str(e)}


def get_llm_client() -> LLMClient:
    return LLMClient()
