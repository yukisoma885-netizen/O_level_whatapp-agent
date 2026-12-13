"""
LLM client module for Ralph agent.
Supports NVIDIA Nemotron via OpenRouter as primary, with Gemini as fallback.
"""

import os
import json
import logging
import asyncio
from typing import Optional, List, Dict, Any
from dataclasses import dataclass
from enum import Enum

import httpx
import google.generativeai as genai

logger = logging.getLogger(__name__)


class ModelProvider(Enum):
    OPENROUTER = "openrouter"
    GEMINI = "gemini"


@dataclass
class LLMResponse:
    content: str
    provider: ModelProvider
    success: bool
    error: Optional[str] = None


class LLMClient:
    """Unified LLM client with primary/fallback model support."""
    
    def __init__(self):
        # OpenRouter (NVIDIA Nemotron) config
        self.openrouter_api_key = os.getenv("OPENROUTER_API_KEY")
        self.openrouter_base_url = "https://openrouter.ai/api/v1"
        self.nemotron_model = os.getenv("NEMOTRON_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
        
        # Gemini config
        self.gemini_api_key = os.getenv("GEMINI_API_KEY")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
        
        # Initialize Gemini if key available
        if self.gemini_api_key:
            genai.configure(api_key=self.gemini_api_key)
            self._gemini_model = genai.GenerativeModel(self.gemini_model)
        else:
            self._gemini_model = None
        
        # HTTP client for OpenRouter
        self._http_client = httpx.AsyncClient(timeout=60.0)
        
        # Track which provider to try first
        self.primary_provider = ModelProvider.OPENROUTER if self.openrouter_api_key else ModelProvider.GEMINI
    
    async def close(self):
        """Close HTTP client."""
        await self._http_client.aclose()
    
    async def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.7,
        max_tokens: int = 500,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> LLMResponse:
        """
        Generate a response using primary model, fallback to secondary on failure.
        """
        # Try primary provider first
        if self.primary_provider == ModelProvider.OPENROUTER and self.openrouter_api_key:
            response = await self._generate_openrouter(
                system_prompt, user_message, temperature, max_tokens, conversation_history
            )
            if response.success:
                return response
            logger.warning(f"OpenRouter failed, trying Gemini fallback: {response.error}")
        
        # Fallback to Gemini
        if self.gemini_api_key and self._gemini_model:
            response = await self._generate_gemini(
                system_prompt, user_message, temperature, max_tokens, conversation_history
            )
            if response.success:
                return response
            logger.error(f"Gemini also failed: {response.error}")
        
        # Both failed
        return LLMResponse(
            content="",
            provider=ModelProvider.OPENROUTER,
            success=False,
            error="All LLM providers failed"
        )
    
    async def _generate_openrouter(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float,
        max_tokens: int,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> LLMResponse:
        """Generate using OpenRouter (NVIDIA Nemotron)."""
        try:
            messages = [{"role": "system", "content": system_prompt}]
            
            if conversation_history:
                messages.extend(conversation_history)
            
            messages.append({"role": "user", "content": user_message})
            
            payload = {
                "model": self.nemotron_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            
            headers = {
                "Authorization": f"Bearer {self.openrouter_api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/yukisoma885-netizen/O_level_whatapp-agent",
                "X-Title": "Ralph GCE Agent"
            }
            
            response = await self._http_client.post(
                f"{self.openrouter_base_url}/chat/completions",
                json=payload,
                headers=headers
            )
            
            if response.status_code != 200:
                error_text = response.text
                logger.error(f"OpenRouter API error {response.status_code}: {error_text}")
                return LLMResponse(
                    content="",
                    provider=ModelProvider.OPENROUTER,
                    success=False,
                    error=f"API error {response.status_code}: {error_text}"
                )
            
            data = response.json()
            content = data["choices"][0]["message"]["content"].strip()
            
            return LLMResponse(
                content=content,
                provider=ModelProvider.OPENROUTER,
                success=True
            )
            
        except httpx.TimeoutException:
            return LLMResponse(
                content="",
                provider=ModelProvider.OPENROUTER,
                success=False,
                error="Request timeout"
            )
        except Exception as e:
            logger.error(f"OpenRouter generation error: {e}")
            return LLMResponse(
                content="",
                provider=ModelProvider.OPENROUTER,
                success=False,
                error=str(e)
            )
    
    async def _generate_gemini(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float,
        max_tokens: int,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> LLMResponse:
        """Generate using Google Gemini."""
        try:
            # Build conversation for Gemini
            # Gemini uses a different format - combine system + history + user
            full_prompt = f"{system_prompt}\n\n"
            
            if conversation_history:
                for msg in conversation_history:
                    role = "User" if msg["role"] == "user" else "Assistant"
                    full_prompt += f"{role}: {msg['content']}\n"
            
            full_prompt += f"User: {user_message}\nAssistant:"
            
            generation_config = genai.types.GenerationConfig(
                temperature=temperature,
                max_output_tokens=max_tokens,
            )
            
            # Run in thread pool since Gemini SDK is synchronous
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self._gemini_model.generate_content(
                    full_prompt,
                    generation_config=generation_config
                )
            )
            
            if response.text:
                return LLMResponse(
                    content=response.text.strip(),
                    provider=ModelProvider.GEMINI,
                    success=True
                )
            else:
                return LLMResponse(
                    content="",
                    provider=ModelProvider.GEMINI,
                    success=False,
                    error="Empty response from Gemini"
                )
                
        except Exception as e:
            logger.error(f"Gemini generation error: {e}")
            return LLMResponse(
                content="",
                provider=ModelProvider.GEMINI,
                success=False,
                error=str(e)
            )
    
    async def generate_simple(self, prompt: str, temperature: float = 0.7) -> LLMResponse:
        """Simple generation without system prompt or history."""
        return await self.generate(
            system_prompt="Tu es Ralph, un mentor camerounais pour le GCE. Réponds naturellement en 1-2 phrases max.",
            user_message=prompt,
            temperature=temperature,
            max_tokens=200
        )


# Singleton instance
_llm_client: Optional[LLMClient] = None

def get_llm_client() -> LLMClient:
    """Get or create the LLM client singleton."""
    global _llm_client
    if _llm_client is None:
        _llm_client = LLMClient()
    return _llm_client