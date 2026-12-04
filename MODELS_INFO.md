# 📚 Provider API Specifications, Rate Limits & Free Tiers Guide (`MODELS_INFO.md`)

This guide provides a comprehensive breakdown of rate limits, free tier criteria, billing requirements, key formats, and testing methods across all LLM API providers supported by **wmd-my-API-ks**.

---

## 📋 Summary Overview Matrix

| Provider | Key Prefix | Free Tier Availability | Rate Limits (Free / Standard) | Data Privacy on Free Tier |
|---|---|---|---|---|
| **Google Gemini** | `AIzaSy...`, `AQ.Ab-...` | ✅ Generous Free Tier | Project-scoped RPM / TPM / RPD (Flash, Flash-Lite, Hydrogen, Gemma 4) | ⚠️ Inputs/Outputs used for model improvement unless paid |
| **OpenAI** | `sk-...`, `sk-proj-...` | ⚠️ Trial credits ($5) only | Tier-based (Free: 3 RPM / 40k TPM; Tier 1: 500 RPM) | 🔒 Zero Data Retention on paid API calls |
| **Anthropic** | `sk-ant-api03-...` | ❌ No free API tier (Trial on Console) | Start Tier: 50 RPM / 40,000 ITPM | 🔒 API data not used for training |
| **OpenRouter** | `sk-or-v1-...` | ✅ 26+ `:free` models | 20 RPM / 50 RPD (Free), 1,000 RPD ($10+ deposit) | ⚠️ Depends on model hoster policies |
| **Groq** | `gsk_...` | ✅ Generous Dev Tier | 30 RPM / 14,400 RPD (Llama 3.1 8B), 1,000 RPD (70B) | 🔒 Enterprise privacy controls available |
| **DeepSeek** | `sk-...` (35 chars) | ⚠️ Trial credits on sign-up | Dynamic concurrency (500–2,500 connections) | 🔒 API data strictly isolated |

---

## 🌐 1. Google Gemini API (Google AI Studio)

### 🔑 Key Format
- **Legacy Format**: Starts with `AIzaSy...` (39 characters).
- **New AI Studio Format**: Starts with `AQ.Ab-...` (approx. 40–50 characters).

### 🏷️ Current Model Lineup & Free Tier Criteria
- **Gemini 4 Family**:
  - `gemini-4-hydrogen`: Fast, cost-efficient model for everyday coding and agentic tasks (available on free and paid tiers).
  - `gemini-4-neon` & `gemini-4-carbon`: Frontier-tier reasoning models (typically require billing / paid tiers).
  - `gemini-4-argon` *(Deprecated)*: Scheduled for AI Studio removal on Dec 15, 2026; API calls route to `gemini-4-carbon`.
- **Gemini 3.x & Omni Family**:
  - `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash`: Workhorse Flash models for high-intelligence, low-latency workloads.
  - `gemini-3.5-flash-lite` & `gemini-3.1-flash-lite`: Ultra-fast, lightweight models available on both free and paid tiers.
  - `gemini-omni-1.2-flash` (and `gemini-omni-1.1-flash`, which routes to 1.2): Multimodal streaming & media generation endpoints.
- **Hosted Gemma 4 & Rolling Aliases**:
  - `gemma-4-31b-it`, `gemma-4-26b-a4b-it`, `gemini-flash-latest`, `gemini-flash-lite-latest`.
- **Deprecated / Legacy Models**:
  - `gemini-2.5-pro`, `gemini-2.5-flash`, `gemini-2.0-*`, `gemini-1.5-*`, and `gemini-1.0-pro` have been deprecated or shut down in favor of the Gemini 3.x and Gemini 4 families.
- **Privacy Notice**: On the free tier, prompts and responses may be logged and used by Google to improve products.

### ⚡ Rate Limits (Project-Scoped)
- **Evaluated Dimensions**: Measured **per Google Cloud Project** across **RPM** (rolling 60s), **TPM** (rolling 60s), and **RPD** (resetting at Midnight Pacific Time / `00:00 PT`).
- **Paid Tiers (Tier 1–3)**: Scale automatically based on billing status and cumulative Google Cloud spend.
- **Exact Quotas**: Google publishes live per-model tier thresholds in **Google AI Studio > Dashboard > Rate Limit**.

> [!IMPORTANT]
> Google Gemini quotas are enforced **per Google Cloud Project**. Creating multiple API keys in the same project shares the exact same rate limit pool.

---

## 🤖 2. OpenAI API

### 🔑 Key Format
- **User Key**: Starts with `sk-...` (51 characters).
- **Project Key**: Starts with `sk-proj-...` (approx. 156 characters).

### 🏷️ Tiers & Qualifications
OpenAI uses automatic usage tiers based on lifetime credit purchases:

| Usage Tier | Qualification | RPM | TPM (GPT-4o / GPT-4o-mini) |
|---|---|---|---|
| **Free** | New Account (Expired trial) | 3 RPM | 40,000 TPM / 200,000 TPM |
| **Tier 1** | $5 Paid Deposit | 500 RPM | 30,000 TPM / 200,000 TPM |
| **Tier 2** | $50 Paid + 7 Days | 5,000 RPM | 450,000 TPM / 2,000,000 TPM |
| **Tier 3** | $100 Paid + 7 Days | 5,000 RPM | 800,000 TPM / 4,000,000 TPM |
| **Tier 4** | $250 Paid + 14 Days | 10,000 RPM | 2,000,000 TPM / 10,000,000 TPM |

### ⚠️ Common Errors
- **HTTP 429 (`insufficient_quota`)**: API key has no credit balance or prepaid credits expired.
- **HTTP 401 (`invalid_api_key`)**: API key revoked or incorrectly pasted.

---

## 🧠 3. Anthropic (Claude API)

### 🔑 Key Format
- Starts with `sk-ant-api03-...` (approx. 108 characters).

### 🏷️ Tiers & Rate Limits
Anthropic structures API access into **Start, Build, and Scale** tiers:

| Tier | Deposit Required | RPM | Input TPM (ITPM) | Output TPM (OTPM) |
|---|---|---|---|---|
| **Start** | $5 Initial Credit | 50 RPM | 40,000 ITPM | 8,000 OTPM |
| **Build** | $40 Paid | 1,000 RPM | 80,000 ITPM | 16,000 OTPM |
| **Scale** | $1,000 Paid | 4,000 RPM | 400,000 ITPM | 80,000 OTPM |

### 💡 Notes
- Limits reset on a **rolling 60-second window**.
- Rate limits are applied **per API key**.

---

## 🔀 4. OpenRouter API

### 🔑 Key Format
- Starts with `sk-or-v1-...` (approx. 73 characters).

### 🏷️ Free Tier & Criteria
- **Free Models**: Identified by the `:free` suffix (e.g. `google/gemma-4-31b-it:free`, `meta-llama/llama-3.3-70b-instruct:free`, `qwen/qwen3-coder:free`).
- **Token Cost**: $0 prompt and $0 completion token price.

### ⚡ Rate Limits (Free Models)
- **RPM**: 20 requests per minute across all free endpoints.
- **RPD (Standard Free)**: 50 requests per day.
- **RPD (Upgraded Account)**: **1,000 requests per day** if your account has a lifetime credit deposit of **$10 or more**.

> [!NOTE]
> `wmd-my-API-ks` dynamically queries `https://openrouter.ai/api/v1/models` to discover all active free models in real time.

---

## ⚡ 5. Groq Cloud API

### 🔑 Key Format
- Starts with `gsk_...` (approx. 56 characters).

### 🏷️ Free Developer Tier
Groq provides high-speed inference for open-weights models on LPU hardware with zero cost on the Dev Tier.

| Model | RPM | TPM | RPD |
|---|---|---|---|
| **Llama 3.1 8B Instant** | 30 RPM | 30,000 TPM | 14,400 RPD |
| **Llama 3.3 70B Versatile** | 30 RPM | 12,000 TPM | 1,000 RPD |
| **Whisper Large v3** | 20 RPM | N/A | 2,000 RPD |

---

## 🐋 6. DeepSeek API

### 🔑 Key Format
- OpenAI-compatible key starting with `sk-...` (35 characters).

### 🏷️ Pricing & Concurrency
- **Model Endpoints**: `deepseek-chat` (DeepSeek-V3) and `deepseek-reasoner` (DeepSeek-R1).
- **Concurrency-Based Limits**:
  - Standard connections allow up to **500 to 2,500 concurrent HTTP requests**.
  - New sign-ups receive initial promotional trial credits for testing.

---

## 🔍 How `wmd-my-API-ks` Verifies API Keys

1. **Auto-Detection**: Matches prefix and length patterns upon typing/pasting.
2. **Early Pre-Validation**: Makes a fast lightweight metadata query (`/v1/models` or `/auth/key`) to confirm key validity before running full model sweeps.
3. **Async Concurrent Testing**: Tests candidate models in small concurrent batches (`httpx` with `asyncio.Semaphore`) to avoid exceeding per-minute rate limits during diagnostics.
4. **Status Categorization**:
   - 🟢 **Active**: Model returned a valid response (`HTTP 200/201`).
   - 🟠 **Quota Exhausted**: Key is valid, but billing/credit is empty (`HTTP 429` / `insufficient_quota`).
   - 🟡 **Restricted (Free Tier)**: Model requires billing enabled or upgraded subscription (`HTTP 403`).
   - ⚪ **Unsupported/Inactive**: Model deprecated or key lacks permission (`HTTP 400/404`).
