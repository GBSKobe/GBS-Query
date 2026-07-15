import os
import time
from google import genai
from google.genai import types

_client = None
_MODEL_PRIMARY  = "gemini-2.5-flash-lite"
_MODEL_FALLBACK = "gemini-2.5-flash"


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY is not set. Add it to your .env file.\n"
                "Get a free key at https://aistudio.google.com"
            )
        _client = genai.Client(api_key=api_key)
    return _client


def generate(
    system_prompt: str,
    user_prompt: str,
    history=None,
    seed: int = 42,
    json_mode: bool = False,
    model=None,
    max_tokens=None,
) -> str:
    client = _get_client()

    contents = []
    if history:
        for msg in history[:-1]:
            role = "model" if msg["role"] == "assistant" else "user"
            contents.append(types.Content(role=role, parts=[types.Part(text=msg["content"])]))
        contents.append(types.Content(role="user", parts=[types.Part(text=history[-1]["content"])]))
    else:
        contents.append(types.Content(role="user", parts=[types.Part(text=user_prompt)]))

    default_tokens = 2000 if not json_mode else 4096
    config_kwargs = dict(
        system_instruction=system_prompt,
        temperature=0.7 if model and "pro" in model else 0.1,
        max_output_tokens=max_tokens or default_tokens,
    )
    if json_mode:
        config_kwargs["response_mime_type"] = "application/json"
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    config = types.GenerateContentConfig(**config_kwargs)

    # If a specific model is requested, use only that model (no fallback)
    if model:
        models_to_try = [model]
    else:
        models_to_try = [_MODEL_PRIMARY, _MODEL_FALLBACK]

    for m in models_to_try:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=m,
                    contents=contents,
                    config=config,
                )
                try:
                    from usage_tracker import log_usage
                    log_usage(m, getattr(response, "usage_metadata", None))
                except Exception:
                    pass
                return response.text
            except Exception as e:
                err = str(e).lower()
                is_rate    = "quota" in err or "rate" in err or "429" in err
                is_unavail = "503" in err or "unavailable" in err or "overloaded" in err
                if is_rate or is_unavail:
                    if attempt == 2:
                        break
                    time.sleep(2 ** (attempt + 1))
                else:
                    raise RuntimeError(f"AI error: {e}") from e

    raise RuntimeError("AI is temporarily unavailable. Please try again in a moment.")


def gemini_available() -> tuple:
    try:
        key = os.getenv("GOOGLE_API_KEY", "")
        if not key:
            return False, "GOOGLE_API_KEY not set in .env"
        _get_client()
        return True, f"AI ready (Google · {_MODEL_PRIMARY})"
    except Exception as e:
        return False, str(e)
