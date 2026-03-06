"""LLM Service – powered by Google AI Studio (Gemini)."""
import os
import time
import warnings

# Suppress the deprecation warning from the legacy google.generativeai package
warnings.filterwarnings("ignore", category=FutureWarning, module="google.generativeai")

import google.generativeai as genai
from dotenv import load_dotenv

load_dotenv()

GOOGLE_AI_STUDIO_API_KEY = os.getenv("GOOGLE_AI_STUDIO_API_KEY", "")

# Configure the Gemini client once at module load
if GOOGLE_AI_STUDIO_API_KEY:
    genai.configure(api_key=GOOGLE_AI_STUDIO_API_KEY)

# Use Gemini 2.0 Flash – latest fast model available on AI Studio
GEMINI_MODEL = "gemini-2.5-flash"

# Retry settings for free-tier rate limiting
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 16   # free-tier resets in ~15s


def call_llm(system_prompt: str, user_prompt: str) -> str:
    """Send a prompt to Gemini via Google AI Studio and return the response text."""
    if not GOOGLE_AI_STUDIO_API_KEY:
        return "AI analysis unavailable (no API key configured)."

    model = genai.GenerativeModel(
        model_name=GEMINI_MODEL,
        system_instruction=system_prompt,
    )

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = model.generate_content(
                user_prompt,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=200,
                    temperature=0.4,
                ),
            )
            result = response.text.strip()
            if result:
                print(f"✓ Gemini AI Studio response received [{GEMINI_MODEL}]")
                return result
            print("✗ Gemini returned an empty response.")
            return "AI analysis temporarily unavailable. Please review manually."

        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg or "rate" in err_msg.lower():
                if attempt < MAX_RETRIES:
                    print(f"⚠ Gemini rate-limited (attempt {attempt}/{MAX_RETRIES}), retrying in {RETRY_DELAY_SECONDS}s…")
                    time.sleep(RETRY_DELAY_SECONDS)
                else:
                    print("✗ Gemini rate limit hit – all retries exhausted.")
            else:
                print(f"✗ Gemini API error: {e}")
                break

    return "AI analysis temporarily unavailable. Please review manually."


def root_agent_summary(snippets: list) -> str:
    sys_p = (
        "You are the Root AI Agent of NexaForge Industries ERP monitoring system. "
        "Synthesize department reports into a strategic executive briefing."
    )
    joined = "\n".join(snippets[:10])
    usr_p = f"Department reports:\n{joined}\n\nWrite a 3-sentence executive summary for the Root Dashboard."
    return call_llm(sys_p, usr_p)
