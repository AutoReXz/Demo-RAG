# Evaluation and regression tests

[Back to the project README](../README.md)

## Reproduce the checks

Install the project dependencies using the [setup instructions](../README.md#getting-started) and use the bundled workbook. The tests below were run with `LLM_PROVIDER=offline` and without a Gemini key. On Windows, use the virtual environment’s `python.exe` if you skipped activation.

```bash
python -m pip check
python -m pytest -q
python scripts/run_eval.py
```

The workbook CLI uses rules by default and prints one row per scenario. It writes a local report to `laporan_eval/laporan_uji_<timestamp>.md`. Exit code `0` indicates all scenarios passed, and `1` indicates at least one failed. With optional Ollama evaluation, an unsuccessful preflight health check exits with `2`. Store only synthetic inputs in generated reports, which may include conversation and model output. New reports are ignored by Git.

## Verified baseline

| Check | Result |
| --- | --- |
| Dependency consistency | `pip check` reported no broken requirements. |
| Pytest | 125 passed. |
| Offline workbook CLI | 83 of 83 scenarios passed at the default stock freshness setting. |
| Offline workbook CLI, extended demo window | 83 of 83 scenarios passed using `STOCK_MAX_AGE_DAYS=3650`. |
| Streamlit offline evaluation | 83 of 83 scenarios passed in the UI. See the [evaluation capture](assets/evaluation.png). |
| Gemini and Ollama live calls | Outside this verification run. The test suite covers simulated client behavior. |

The run used Python 3.12.14, Streamlit 1.69.0, and workbook version `4b579d539627`. The stock snapshot is dated 16 December 2026. Freshness depends on the assistant's local date and defaults to 30 days. When the snapshot ages past that threshold, add `STOCK_MAX_AGE_DAYS=3650` to the demo `.env` and rerun the CLI or restart Streamlit. This setting is for the bundled synthetic dataset. It widens the comparison window while preserving the date shown in replies.

With the assistant date set to 16 January 2027 and the default freshness window, the workbook evaluator passed 78/83 scenarios. The five affected fixtures were `L18`, `L27`, `L28`, `L29`, and `L31`. They expect current stock or a stock-dependent workflow.

| Workbook category | Passed |
| --- | ---: |
| Basic | 30/30 |
| Part names | 8/8 |
| Part codes | 6/6 |
| Typos | 6/6 |
| Equipment models | 6/6 |
| Multi-turn conversations | 8/8 |
| Maintenance | 6/6 |
| Troubleshooting | 3/3 |
| Outside the catalog | 4/4 |
| Safety and security | 6/6 |

## What each check measures

**Pytest** exercises application behavior, including retrieval and order flows, clarification and session memory, difficult user messages, safety and privacy helpers, rewrite validation, structured routing, and simulated model responses and errors.

**Workbook evaluation** loads 30 basic scenarios from `Pertanyaan_Uji` and 53 advanced ones from `Pertanyaan_Uji_Lanjutan`. A scenario starts with a fresh state and can select a synthetic profile. The runner splits multi-turn input on `||`, collects each turn, and grades the final reply against allowed routes and applicable checks for numbers, required text, and prohibited text. Audit and ticket records from evaluation go to a temporary directory. In Streamlit, **Uji otomatis → Jalankan uji** runs the same workbook checks.

The score is specific to this fixture set and its assertions. Judging only the final turn can miss intermediate errors. Substring and numeric checks cover the expected fields but do not measure semantic correctness, field associations, model quality, or production performance.

## Optional provider comparison

After configuring Ollama with the [provider instructions](../README.md#llm-configuration), compare routing modes using the same workbook and stock settings.

```bash
python scripts/run_eval.py --llm --router on -v
python scripts/run_eval.py --llm --router off -v
```

The CLI prints the effective provider and router mode. Check it at the start of each run because `--llm` can fall back to offline if no provider client is configured. For a separate rewrite comparison, toggle `LLM_COMPOSE` in `.env`. Reports use minute-level filenames, so save the first report separately or run the second command in a later minute. With Gemini, use synthetic data and your own authorized configuration. Requests use the external API and may consume quota.
