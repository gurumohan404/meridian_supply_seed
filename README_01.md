# Meridian Desk — Challenge 1: One Call

A minimal CLI tool (`desk ask`) that sends a single request to an LLM, prints the answer with a usage/cost footer, and handles timeouts/rate-limits with exponential backoff.

## Setup

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

2. Install in editable mode:
   ```bash
   pip install -e .
   ```

3. Configure your API key:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and fill in `LLM_API_KEY` and `LLM_MODEL` (and `LLM_BASE_URL` if using Gemini/Groq/OpenRouter).

4. Move your Meridian seed dataset (`catalog.csv`, `orders.db`, `policies/`, `emails/`) into the `data/` folder so it is ready for later challenges.

## Run & Verify

```bash
# General question + usage footer
desk ask "What is the difference between a gate valve and a ball valve?"

# Forced 429 failure -> retries 3 times with backoff, then exits cleanly
desk ask "Hello" --simulate-429

# Stretch: override model and temperature
desk ask "Give me a 1-sentence tagline for Meridian Supply Co." --temperature 0
desk ask "Give me a 1-sentence tagline for Meridian Supply Co." --temperature 1
```

## Break It (Setting up Challenges 2 & 4)

```bash
desk ask "My name is Ravi"
desk ask "What is my name?"
desk ask "Write a detailed 600-word maintenance checklist for industrial centrifugal pumps."
desk ask "What is Meridian's return window for opened items?"
```
