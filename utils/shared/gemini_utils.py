"""
Shared utilities for Google Gemini API interactions.

This module provides a common interface for working with the Google Gemini API.
"""

import json
import os
import time
from pathlib import Path
from typing import Protocol

from .google_credentials import GEMINI_API_KEY_PATH, GOOGLE_CREDENTIALS_PATH, setup_google_credentials

DEFAULT_VERTEX_LOCATION = "global"
"""Default Vertex AI location when GOOGLE_GENAI_USE_VERTEXAI is enabled."""

_GEMINI_DEVELOPER_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_CLOUD_PLATFORM_SCOPES = ("https://www.googleapis.com/auth/cloud-platform",)

_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes"})

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
"""Fast, cheap model used by default (POS tagging, example sentences, translation)."""

STRONG_GEMINI_MODEL = "gemini-3.8-flash"
"""
Slower reasoning model, for the tasks where the default's quality falls short.

Contrasting near-synonyms is one: in a side-by-side trial the default model
skipped the words a learner actually confuses (學習 vs 讀書) in favour of rare
ones, while this model contrasted them.
"""


# The google-genai package ships no type information, so the parts of its client
# that this module uses are described here instead of being imported as `Any`.
class GeminiResponse(Protocol):
    """Result of sending a message to a chat."""

    @property
    def text(self) -> str | None: ...

    @property
    def candidates(self) -> object: ...


class GeminiChat(Protocol):
    """A chat session created from `GeminiClient.chats`."""

    def send_message(self, message: str) -> GeminiResponse: ...


class GeminiChats(Protocol):
    """The `chats` namespace of a Gemini client."""

    def create(self, *, model: str, config: dict[str, str] | None = None) -> GeminiChat: ...


class GeminiClient(Protocol):
    """A `genai.Client`, narrowed to what this module needs."""

    @property
    def chats(self) -> GeminiChats: ...


def get_gemini_api_key(credentials_path: str | Path | None = None) -> str:
    """
    Get Gemini API key from various sources.

    Attempts to find the API key in the following order:
    1. API key file (utils/tts/gcloud_api_key.txt)
    2. Credentials JSON file (gemini_api_key field)
    3. GEMINI_API_KEY environment variable

    Args:
        credentials_path: Optional path to credentials JSON file.
                         If not provided, uses utils/tts/gcloud_account.json

    Returns:
        The Gemini API key

    Raises:
        Exception: If no API key is found
    """
    api_key = None

    # Try to get from API key file first
    if GEMINI_API_KEY_PATH.exists():
        with GEMINI_API_KEY_PATH.open() as f:
            api_key = f.read().strip()
            if api_key:
                return api_key

    # Try credentials JSON file
    credentials_path = GOOGLE_CREDENTIALS_PATH if credentials_path is None else Path(credentials_path)

    if credentials_path.exists():
        with credentials_path.open() as f:
            creds = json.load(f)
            api_key = creds.get("gemini_api_key")
            if api_key:
                return api_key

    # Try environment variable
    api_key = os.environ.get("GEMINI_API_KEY")
    if api_key:
        return api_key

    raise Exception(
        "Gemini API key not found. Please either:\n"
        "1. Create utils/tts/gcloud_api_key.txt with your API key\n"
        "2. Add 'gemini_api_key' field to utils/tts/gcloud_account.json\n"
        "3. Set GEMINI_API_KEY environment variable\n\n"
        "Get an API key at: https://aistudio.google.com/apikey"
    )


def _use_vertex_ai() -> bool:
    """Return True when GOOGLE_GENAI_USE_VERTEXAI is set to a truthy value."""
    return os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in _TRUTHY_ENV_VALUES


def _get_vertex_project(credentials_path: Path | None = None) -> str:
    """Resolve the GCP project ID from GOOGLE_CLOUD_PROJECT or the service-account JSON."""
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    if project:
        return project

    path = credentials_path
    if path is None:
        env_creds = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        path = Path(env_creds) if env_creds else GOOGLE_CREDENTIALS_PATH

    if path.exists():
        with path.open() as f:
            creds = json.load(f)
        project_id = creds.get("project_id")
        if isinstance(project_id, str) and project_id.strip():
            return project_id.strip()

    raise ValueError(
        "Vertex AI enabled (GOOGLE_GENAI_USE_VERTEXAI) but no GCP project found. "
        "Set GOOGLE_CLOUD_PROJECT or provide a service-account JSON with 'project_id' "
        f"at {GOOGLE_CREDENTIALS_PATH}."
    )


def _resolve_vertex_config() -> tuple[str, str]:
    """Ensure credentials are configured and return (project, location) for Vertex AI."""
    if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and GOOGLE_CREDENTIALS_PATH.exists():
        setup_google_credentials()
    project = _get_vertex_project()
    location = os.environ.get("GOOGLE_CLOUD_LOCATION", "").strip() or DEFAULT_VERTEX_LOCATION
    return project, location


def _get_vertex_access_token() -> str:
    """Fetch an OAuth2 access token for Vertex AI using Application Default Credentials."""
    import google.auth
    import google.auth.transport.requests

    credentials, _ = google.auth.default(scopes=_CLOUD_PLATFORM_SCOPES)
    credentials.refresh(google.auth.transport.requests.Request())
    token = credentials.token
    if not isinstance(token, str) or not token:
        raise ValueError("Failed to obtain a Vertex AI OAuth2 access token from Google credentials.")
    return token


def get_gemini_generate_content_endpoint(model: str) -> tuple[str, dict[str, str]]:
    """
    Return the (url, headers) for a REST generateContent call to `model`.

    Uses the Gemini Developer API by default, or Vertex AI when
    ``GOOGLE_GENAI_USE_VERTEXAI`` is set to a truthy value.
    """
    if _use_vertex_ai():
        project, location = _resolve_vertex_config()
        host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
        url = f"https://{host}/v1/projects/{project}/locations/{location}/publishers/google/models/{model}:generateContent"
        return url, {"Authorization": f"Bearer {_get_vertex_access_token()}"}

    return _GEMINI_DEVELOPER_API_URL.format(model=model), {"x-goog-api-key": get_gemini_api_key()}


def create_gemini_client(api_key: str | None = None) -> GeminiClient:
    """
    Create a Google Gemini client.

    Uses the Gemini Developer API by default. When ``GOOGLE_GENAI_USE_VERTEXAI``
    is set to a truthy value (``1``, ``true``, ``yes``) and no explicit
    ``api_key`` is passed, authenticates against Vertex AI using
    ``GOOGLE_APPLICATION_CREDENTIALS`` (falling back to
    ``utils/tts/gcloud_account.json``), ``GOOGLE_CLOUD_PROJECT`` (falling back
    to ``project_id`` in the credentials JSON), and ``GOOGLE_CLOUD_LOCATION``
    (defaulting to ``global``).

    Args:
        api_key: Optional API key. If not provided, will be retrieved
                 using get_gemini_api_key() (or Vertex AI when enabled).

    Returns:
        A genai.Client instance

    Raises:
        Exception: If credentials/API key are not found or client creation fails
    """
    from google import genai  # type: ignore[attr-defined]

    if api_key is None and _use_vertex_ai():
        project, location = _resolve_vertex_config()
        return genai.Client(vertexai=True, project=project, location=location)

    if api_key is None:
        api_key = get_gemini_api_key()

    return genai.Client(api_key=api_key)


def gemini_generate(
    prompt: str,
    client: GeminiClient | None = None,
    model_name: str = DEFAULT_GEMINI_MODEL,
    max_retries: int = 3,
    retry_delay: float = 2.0,
    json_output: bool = False,
) -> str:
    """
    Generate content using Google Gemini API.

    Args:
        prompt: The prompt to send to the model
        client: Optional genai.Client instance. If not provided, one will be created.
        model_name: Model name to use (default: DEFAULT_GEMINI_MODEL)
        max_retries: Maximum number of retry attempts
        retry_delay: Delay in seconds between retries
        json_output: Ask the model to reply with JSON only (no markdown fences)

    Returns:
        Generated text response

    Raises:
        ValueError: If prompt is empty
        Exception: If generation fails after all retries
    """
    if not prompt or not prompt.strip():
        raise ValueError("Prompt cannot be empty")

    active_client: GeminiClient = client if client is not None else create_gemini_client()
    config = {"response_mime_type": "application/json"} if json_output else None

    for attempt in range(max_retries):
        try:
            # Use Chat.send_message instead of Models.generate_content:
            # direct automatic function calling (AFC) on Models.generate_content
            # is deprecated and the recommended entry point is the Chat API.
            chat = active_client.chats.create(model=model_name, config=config)
            response = chat.send_message(prompt)
            if response.text is None:
                raise ValueError(f"Gemini returned empty response (possibly blocked by safety filters). Candidates: {response.candidates}")
            return response.text.strip()
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"Generation attempt {attempt + 1} failed: {e}. Retrying...")
                time.sleep(retry_delay)
            else:
                raise Exception(f"Generation failed after {max_retries} attempts: {e}") from e

    # This should never be reached, but satisfies type checker
    raise Exception("Unexpected error in gemini_generate")


def gemini_generate_json(prompt: str, client: GeminiClient | None = None, model_name: str = DEFAULT_GEMINI_MODEL) -> object:
    """
    Generate a JSON reply with Google Gemini and parse it.

    Args:
        prompt: The prompt to send to the model; it should describe the JSON shape
        client: Optional genai.Client instance. If not provided, one will be created.
        model_name: Model name to use (default: DEFAULT_GEMINI_MODEL)

    Returns:
        The parsed JSON value; callers validate its shape

    Raises:
        Exception: If generation fails, or the reply is not valid JSON
    """
    response = gemini_generate(prompt, client=client, model_name=model_name, json_output=True)
    try:
        parsed: object = json.loads(response)
    except json.JSONDecodeError as e:
        raise ValueError(f"Gemini reply is not valid JSON: {e}\nReply: {response}") from e
    return parsed


def translate_with_gemini(
    traditional_text: str, client: GeminiClient | None = None, model_name: str = DEFAULT_GEMINI_MODEL, max_retries: int = 3
) -> str:
    """
    Use Google Gemini API to translate Chinese text to English.
    Better at understanding idioms and colloquial expressions.

    Args:
        traditional_text: Traditional Chinese text
        client: Optional genai.Client instance. If not provided, one will be created.
        model_name: Model name to use
        max_retries: Maximum number of retry attempts

    Returns:
        English translation

    Raises:
        ValueError: If text is empty
        Exception: If translation fails after all retries
    """
    if not traditional_text or not traditional_text.strip():
        raise ValueError("Text cannot be empty")

    prompt = f"""Translate this Traditional Chinese text to English. If it contains
idioms or colloquial expressions, translate the meaning, not literally.

Traditional Chinese: {traditional_text}

Provide only the English translation, nothing else."""

    return gemini_generate(prompt=prompt, client=client, model_name=model_name, max_retries=max_retries)
