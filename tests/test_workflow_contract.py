from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "daily.yml"
POLICY = ROOT / "founder_policies.yaml"


def main() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")

    # NVIDIA is the primary LLM. A blank NVIDIA_MODEL secret must not be
    # required; the code default applies when the env value is empty.
    assert "NVIDIA_API_KEY: ${{ secrets.NVIDIA_API_KEY }}" in text
    assert "NVIDIA_MODEL: ${{ secrets.NVIDIA_MODEL }}" in text

    # Canonical production windows.
    assert "cron: '43 0 * * *'" in text
    assert "cron: '23 4 * * *'" in text
    assert "cron: '23 16 * * *'" in text

    # Manual execution must select a slot instead of inferring it from wall time.
    assert "Manual slot to execute — never infer from wall-clock time" in text
    assert "required: true" in text
    assert "- generate" in text and "- morning" in text and "- evening" in text

    # Generate is not a publication slot.
    assert "no publication expected at 06:00 IST" in text
    assert "GENERATE verified" in text

    # Publishing slots have an actual Meta preflight, before the pipeline runs.
    # The scope check lives in meta_token_health so generate and publish share it.
    assert "Verify Meta publishing access" in text
    assert "python -m content_generator.ops.meta_token_health" in text
    assert "env.FORCE_SLOT != 'generate'" in text
    health = (ROOT / "content_generator" / "ops" / "meta_token_health.py").read_text(encoding="utf-8")
    assert "instagram_basic" in health and "instagram_content_publish" in health
    assert "debug_token" in health and "id,username" in health
    from config.api_versions import META_GRAPH_BASE
    assert META_GRAPH_BASE == "https://graph.facebook.com/v24.0"
    assert "META_GRAPH_BASE" in health

    # Soft Meta notice on generate (does not fail the generate slot).
    assert "Soft Meta token notice" in text or "Meta token soft-check" in text

    # Repository synchronization failures must never be swallowed. State is
    # saved to the engine-state branch (main is protected); a failed save
    # fails the step.
    assert "git pull --rebase --autostash || true" not in text
    assert "engine_state save || true" not in text
    assert re.search(r"engine_state save -m [^\n]*\\\n\s*\|\| \{ echo \"::error::[^\n]*exit 1; \}", text)

    # No stale production-window references.
    assert "08:00 / 20:00" not in text
    assert "08:00/20:00" not in text

    # Extended content is a founder-policy decision, not a workflow hardcode.
    # Emergency env override is still allowed in the run step if present, but
    # the workflow must not force ENABLE_EXTENDED_CONTENT: "true".
    assert 'ENABLE_EXTENDED_CONTENT: "true"' not in text
    policy = POLICY.read_text(encoding="utf-8")
    assert "enable_extended_content:" in policy

    # Persist step must force-add learning + daily content so Git alone can
    # reconstruct state if the Actions cache disappears.
    assert "git add -f output/learning/" in text
    assert "output/content_" in text

    # EVERY TEST THE GATE INVOKES MUST EXIST.
    #
    # The gate runs before the pipeline, so a missing file fails every run
    # before anything generates or publishes — a total outage wearing the
    # costume of a safety check. This shipped once: the workflow called
    # test_workflow_contract.py and test_persistence_invariant.py while neither
    # had been written yet.
    runs_pytest = re.search(r"pytest\s[^\n]*\btests/", text)
    invoked = re.findall(r"python (tests/\w+\.py)", text)

    missing = [t for t in invoked if not (ROOT / t).is_file()]
    assert not missing, f"the gate invokes tests that do not exist: {missing}"

    # A suite nobody runs protects nothing. `pytest tests/` collects the whole
    # directory, so it satisfies this; naming files individually does not,
    # unless every file is named.
    if not runs_pytest:
        on_disk = {f"tests/{p.name}" for p in (ROOT / "tests").glob("test_*.py")}
        unwired = sorted(on_disk - set(invoked))
        assert not unwired, f"test suites exist but are never run: {unwired}"

    # Whichever runner is used, every suite must actually EXECUTE something.
    # Ten suites were pytest-style (test_* functions, no main()); running those
    # as `python tests/x.py` merely imports them and exits 0, so they passed
    # while asserting nothing. Script-style suites therefore expose test_main()
    # and the gate uses pytest, which collects both shapes.
    for path in (ROOT / "tests").glob("test_*.py"):
        body = path.read_text(encoding="utf-8")
        collectable = ("def test_" in body)
        assert collectable, (
            f"{path.name} defines no test_* function, so pytest collects nothing "
            "from it — add test_main() if it is script-style"
        )

    print("workflow contract: PASS")


def test_main():
    """Let pytest collect this suite too — one runner sees both styles."""
    rc = main()
    assert rc in (0, None), f"suite reported failures (rc={rc})"


_PUBLISHING_STEPS = (
    "Clear run lock (if force_run)",
    "Meta token soft-check (generate)",
    "Verify Meta publishing access",
    "Verify failure alert channel",
    "Run autonomous pipeline",
    "Verify slot result",
    "Persist validated state to Git",
    "Alert on failure",
)

_LLM_PROBE_ENV = {
    # xAI (Grok), the main writer and scorer since 17 Nov 2026.
    "XAI_API_KEY": "${{ secrets.XAI_API_KEY }}",
    "GROK_API_KEY": "${{ secrets.GROK_API_KEY }}",
    "NVIDIA_API_KEY": "${{ secrets.NVIDIA_API_KEY }}",
    "NVIDIA_MODEL": "${{ secrets.NVIDIA_MODEL }}",
    "GEMINI_API_KEY": "${{ secrets.GEMINI_API_KEY }}",
    "GROQ_API_KEY": "${{ secrets.GROQ_API_KEY }}",
    "OPENROUTER_API_KEY": "${{ secrets.OPENROUTER_API_TOKEN }}",
    "DEEPSEEK_API_KEY": "${{ secrets.DEEPSEEK_API_KEY }}",
    "CEREBRAS_API_KEY": "${{ secrets.CEREBRAS_API_KEY }}",
    "GITHUB_MODELS_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
    "MISTRAL_API_KEY": "${{ secrets.MISTRAL_API_KEY }}",
    "CLOUDFLARE_API_TOKEN": "${{ secrets.CLOUDFLARE_API_TOKEN }}",
    "CLOUDFLARE_ACCOUNT_ID": "${{ secrets.CLOUDFLARE_ACCOUNT_ID }}",
    "HF_TOKEN": "${{ secrets.HF_TOKEN }}",
}


def _workflow_document() -> dict:
    import yaml

    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML 1.1 treats the bare key `on` as boolean true.
    if True in data and "on" not in data:
        data["on"] = data.pop(True)
    return data


def test_dry_run_gates_publishing_steps():
    """Scheduled runs keep their conditions. Dry-run skips publish and commit."""
    data = _workflow_document()
    dry = data["on"]["workflow_dispatch"]["inputs"]["dry_run"]
    assert dry["type"] == "boolean"
    assert dry["required"] is False
    assert dry["default"] is False

    steps = data["jobs"]["run-pipeline"]["steps"]
    by_name = {step["name"]: step for step in steps}

    for name in _PUBLISHING_STEPS:
        condition = str(by_name[name].get("if") or "")
        if name == "Run autonomous pipeline":
            # Runs in a dry run too (generation only); DRY_RUN forces publishing
            # off in Python. Publishing is on by default otherwise (16 Nov 2026).
            assert "DRY_RUN: ${{ github.event.inputs.dry_run }}" in WORKFLOW.read_text(encoding="utf-8")
            continue
        assert "github.event.inputs.dry_run != 'true'" in condition, name

    assert "success()" in by_name["Run autonomous pipeline"]["if"]
    assert "success()" in by_name["Verify slot result"]["if"]
    assert "always()" in by_name["Persist validated state to Git"]["if"]
    assert "github.event.inputs.dry_run != 'true'" in by_name["Persist validated state to Git"]["if"]
    assert "failure()" in by_name["Alert on failure"]["if"]
    assert "github.event.inputs.force_run == 'true'" in by_name["Clear run lock (if force_run)"]["if"]
    assert "env.FORCE_SLOT == 'generate'" in by_name["Meta token soft-check (generate)"]["if"]
    assert "env.FORCE_SLOT != 'generate'" in by_name["Verify Meta publishing access"]["if"]

    probe = by_name["Probe LLM providers"]
    assert "github.event.inputs.dry_run == 'true'" in probe["if"]
    assert probe["env"] == _LLM_PROBE_ENV
    assert "python -m content_generator.providers.llm_probe" in probe["run"]
    assert "/models" not in probe["run"]

    pytest_steps = [step for step in steps if "pytest -q tests/" in str(step.get("run") or "")]
    assert pytest_steps
    for step in pytest_steps:
        assert "dry_run" not in str(step.get("if") or "")


def test_llm_probe_is_one_chat_call_per_provider(monkeypatch, capsys):
    from content_generator.providers import llm_probe

    keys = {
        "NVIDIA_API_KEY": "nvapi-secretvalue",
        "NVIDIA_MODEL": "meta/llama-3.3-70b-instruct",
        "GROQ_API_KEY": "gsk_testkeyvalue",
        "GEMINI_API_KEY": "AIza-secretvalue",
        "CEREBRAS_API_KEY": "csk-secretvalue",
        "DEEPSEEK_API_KEY": "sk-secretvalue",
        "OPENROUTER_API_KEY": "sk-or-secretvalue",
    }
    for name, value in keys.items():
        monkeypatch.setenv(name, value)

    calls = []

    class _Resp:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.text = text

    def post(url, headers=None, json=None, params=None, timeout=None):
        calls.append({
            "url": url,
            "json": json,
            "params": params,
            "timeout": timeout,
            "auth": (headers or {}).get("Authorization", ""),
        })
        if "api.groq.com" in url:
            return _Resp(429, "slow down gsk_testkeyvalue")
        return _Resp(200, '{"choices":[{"message":{"content":"OK"}}]}')

    monkeypatch.setattr(llm_probe.requests, "post", post)
    assert llm_probe.main() == 0

    urls = [call["url"] for call in calls]
    assert urls[0] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert calls[0]["json"]["model"] == "meta/llama-3.3-70b-instruct"
    assert calls[0]["json"]["max_tokens"] == 16
    assert calls[0]["auth"] == "Bearer nvapi-secretvalue"
    assert all(not url.rstrip("/").endswith("/models") for url in urls)
    assert any(url.endswith(":generateContent") for url in urls)
    assert len(calls) == 6
    for call in calls:
        assert call["timeout"] == 20
        body = call["json"]
        if "generationConfig" in body:
            assert body["generationConfig"]["maxOutputTokens"] == 16
        else:
            assert body["max_tokens"] == 16
        assert "nvapi-secretvalue" not in call["url"]

    out = capsys.readouterr().out
    assert "providers with keys: nvidia, groq, gemini, cerebras, deepseek, openrouter" in out
    assert "nvidia: OK" in out
    assert "groq: HTTP 429" in out
    assert "gsk_testkeyvalue" not in out
    for secret in keys.values():
        assert secret not in out

    monkeypatch.delenv("NVIDIA_API_KEY")
    calls.clear()
    skipped = dict(llm_probe.probe_results())
    assert skipped["nvidia"] == "skipped"
    assert all("api.nvidia.com" not in call["url"] for call in calls)


def test_llm_probe_fails_nvidia_on_empty_content(monkeypatch, capsys):
    from content_generator.providers import llm_probe

    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-secretvalue")
    monkeypatch.setenv("NVIDIA_MODEL", "google/gemma-4-31b-it")
    for name in (
        "GROQ_API_KEY", "GEMINI_API_KEY", "CEREBRAS_API_KEY",
        "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    class _Resp:
        def __init__(self, status_code, text):
            self.status_code = status_code
            self.text = text

    def post(url, headers=None, json=None, params=None, timeout=None):
        assert "nvapi-secretvalue" not in url
        return _Resp(200, '{"choices":[{"message":{"content":"  \\n"}}]}')

    monkeypatch.setattr(llm_probe.requests, "post", post)
    assert llm_probe.main() == 1
    out = capsys.readouterr().out
    assert "nvidia: empty content" in out
    assert "nvidia: OK" not in out
    assert "nvapi-secretvalue" not in out


def test_meta_preflight_checks_instagram_publish_scopes():
    data = _workflow_document()
    steps = {step["name"]: step for step in data["jobs"]["run-pipeline"]["steps"]}
    soft = steps["Meta token soft-check (generate)"]
    hard = steps["Verify Meta publishing access"]
    assert "content_generator.ops.meta_token_health" in soft["run"]
    assert "content_generator.ops.meta_token_health" in hard["run"]
    assert soft["env"]["META_TOKEN_MODE"] == "soft"
    assert hard["env"]["META_TOKEN_MODE"] == "strict"
    assert hard["env"]["META_PUBLISH_PREFLIGHT"] == "true"
    assert "THREADS_ACCESS_TOKEN" in hard["env"]
    assert "THREADS_USER_ID" in hard["env"]
    assert "INSTAGRAM_ACCESS_TOKEN" in soft["env"]
    assert "INSTAGRAM_ACCESS_TOKEN" in hard["env"]
    verify = steps["Verify slot result"]["run"]
    assert 'verdict.get("warnings")' in verify


if __name__ == "__main__":
    main()


def test_daily_prune_preserves_jar_provenance_registry():
    """Provenance is durable safety state, not an undated scratch artifact."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert 'os.path.basename(path) == "jar_provenance.json"' in text
    assert "Deleting it makes verified images appear unregistered" in text



def test_llm_probe_rejects_empty_http_200_for_all_openai_compatible_providers(monkeypatch):
    from content_generator.providers import llm_probe

    class Response:
        status_code = 200
        text = '{"choices":[{"message":{"content":"   "}}]}'

    monkeypatch.setattr(llm_probe.requests, "post", lambda *a, **k: Response())
    assert llm_probe._openai_chat("https://example.test/chat", "test-key", "test-model") == "empty content"


def test_gemini_probe_rejects_http_200_without_candidate_text(monkeypatch):
    from content_generator.providers import llm_probe

    class Response:
        status_code = 200
        text = '{"candidates":[{"content":{"parts":[{"text":"   "}]}}]}'

    monkeypatch.setattr(llm_probe.gemini, "_MODEL", "test-model")
    monkeypatch.setattr(llm_probe.gemini, "_BASE", "https://example.test")
    monkeypatch.setattr(llm_probe.requests, "post", lambda *a, **k: Response())
    assert llm_probe._gemini_chat("test-key") == "empty content"



def test_unattended_publishing_requires_a_configured_failure_alert_channel():
    data = _workflow_document()
    steps = {step["name"]: step for step in data["jobs"]["run-pipeline"]["steps"]}
    step = steps["Verify failure alert channel"]
    assert "env.FORCE_SLOT != 'generate'" in step["if"]
    assert "github.event.inputs.dry_run != 'true'" in step["if"]
    assert "ALERT_WEBHOOK_URL" in step["env"]
    assert "ALERT_EMAIL_TO" in step["env"]
    assert "SMTP_PASS" in step["env"]
    assert "parsed_webhook.scheme == \"https\"" in step["run"]
    assert "Publishing blocked" in step["run"]
    assert "os.environ.get(\"ALERT_WEBHOOK_URL\")" not in step["run"]


def test_threads_preflight_failure_does_not_skip_later_publish_steps():
    """Publish steps run when preflight exits 0. Threads auth must not be a separate gate."""
    import yaml

    root = ROOT / ".github" / "workflows"
    specs = (
        ("daily.yml", "run-pipeline", "Verify Meta publishing access", "Run autonomous pipeline"),
        ("publish-recovery.yml", "recover", "Resolve Meta publishing account", "Retry due publishing failures"),
        ("retry-unposted.yml", "recover", "Resolve Meta publishing account", "Retry unposted platforms/types"),
    )
    for name, job, preflight_name, publish_name in specs:
        data = yaml.safe_load((root / name).read_text(encoding="utf-8"))
        steps = data["jobs"][job]["steps"]
        names = [step["name"] for step in steps]
        assert names.index(preflight_name) < names.index(publish_name), name
        preflight = steps[names.index(preflight_name)]
        publish = steps[names.index(publish_name)]
        assert preflight["env"]["META_TOKEN_MODE"] == "strict"
        assert preflight["env"]["META_PUBLISH_PREFLIGHT"] == "true"
        assert "ALERT_WEBHOOK_URL" in preflight["env"], name
        condition = str(publish.get("if") or "success()")
        assert "success()" in condition, name
        assert "threads" not in condition.lower(), name
    retry = yaml.safe_load((root / "retry-unposted.yml").read_text(encoding="utf-8"))
    resume = {step["name"]: step for step in retry["jobs"]["recover"]["steps"]}
    resume_if = str(resume["Self-resume if today still has unposted pieces (cron backstop)"]["if"])
    assert "steps.meta_preflight.conclusion == 'success'" in resume_if


def test_recovery_workflows_enforce_strict_meta_preflight_and_alert_channel():
    import yaml

    for wf_path in (
        ROOT / ".github" / "workflows" / "retry-unposted.yml",
        ROOT / ".github" / "workflows" / "publish-recovery.yml",
    ):
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        job = data["jobs"]["recover"]
        steps = {step["name"]: step for step in job["steps"]}

        # Strict Meta preflight
        meta_step = steps["Resolve Meta publishing account"]
        assert meta_step["env"]["META_TOKEN_MODE"] == "strict", f"{wf_path.name} must use strict Meta mode"
        assert meta_step["env"]["META_PUBLISH_PREFLIGHT"] == "true", f"{wf_path.name} must enable preflight"
        assert "FACEBOOK_PAGE_ID" in meta_step["env"], f"{wf_path.name} must pass FACEBOOK_PAGE_ID"

        # Failure alert channel check
        assert "Verify failure alert channel" in steps, f"{wf_path.name} must verify failure alert channel"
        alert_step = steps["Verify failure alert channel"]
        assert "ALERT_WEBHOOK_URL" in alert_step["env"]
        assert "ALERT_EMAIL_TO" in alert_step["env"]
        assert "SMTP_PASS" in alert_step["env"]
        assert "parsed_webhook.scheme == \"https\"" in alert_step["run"]
        assert "Publishing blocked" in alert_step["run"]



def test_publish_recovery_has_failure_alert_step():
    import yaml

    for wf_path in (
        ROOT / ".github" / "workflows" / "publish-recovery.yml",
        ROOT / ".github" / "workflows" / "retry-unposted.yml",
    ):
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        steps = data["jobs"]["recover"]["steps"]
        by_name = {step["name"]: step for step in steps}

        assert "Alert on recovery failure" in by_name, f"{wf_path.name} missing failure alert step"
        alert = by_name["Alert on recovery failure"]
        assert "failure()" in str(alert.get("if", ""))
        assert "ALERT_WEBHOOK_URL" in alert["env"]
        assert "SMTP_PASS" in alert["env"]
        assert "alert_failure(msg)" in alert["run"]


def test_alert_failure_reports_remote_delivery(monkeypatch):
    from content_generator.scheduler import watchdog

    monkeypatch.setattr(watchdog, "_alert_console", lambda _message: None)
    monkeypatch.setattr(watchdog, "_alert_webhook", lambda _message: False)
    monkeypatch.setattr(watchdog, "_alert_email", lambda _message: True)
    assert watchdog.alert_failure("test alert") is True

    monkeypatch.setattr(watchdog, "_alert_email", lambda _message: False)
    assert watchdog.alert_failure("test alert") is False


def test_recovery_alert_steps_fail_when_remote_delivery_fails():
    import yaml

    for wf_path in (
        ROOT / ".github" / "workflows" / "publish-recovery.yml",
        ROOT / ".github" / "workflows" / "retry-unposted.yml",
    ):
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        steps = {step["name"]: step for step in data["jobs"]["recover"]["steps"]}
        run = steps["Alert on recovery failure"]["run"]
        assert "delivered = alert_failure(msg)" in run
        assert "if not delivered:" in run
        assert "could not be delivered" in run


def test_daily_failure_alert_requires_remote_delivery():
    data = _workflow_document()
    steps = {step["name"]: step for step in data["jobs"]["run-pipeline"]["steps"]}
    run = steps["Alert on failure"]["run"]
    assert "delivered = alert_failure(msg)" in run
    assert "if not delivered:" in run
    assert "could not be delivered" in run


def test_retry_unposted_self_resume_requires_preflight_success():
    import yaml

    for wf_name in ("retry-unposted.yml", "publish-recovery.yml"):
        wf_path = ROOT / ".github" / "workflows" / wf_name
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        steps = {step["name"]: step for step in data["jobs"]["recover"]["steps"]}
        assert steps["Verify failure alert channel"].get("id") == "alert_preflight"

    wf_path = ROOT / ".github" / "workflows" / "retry-unposted.yml"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    steps = {step["name"]: step for step in data["jobs"]["recover"]["steps"]}
    self_resume = steps["Self-resume if today still has unposted pieces (cron backstop)"]
    cond = str(self_resume.get("if", ""))
    assert "steps.meta_preflight.conclusion == 'success'" in cond
    assert "steps.alert_preflight.conclusion == 'success'" in cond


def test_recovery_workflows_persist_creative_output():
    for wf_name in ("retry-unposted.yml", "publish-recovery.yml"):
        wf_path = ROOT / ".github" / "workflows" / wf_name
        text = wf_path.read_text(encoding="utf-8")
        # engine_state save persists every changed state file, including the
        # ledger, published posts and re-rendered creatives + provenance.
        assert "content_generator.ops.engine_state save" in text
        assert "|| { echo \"::error::Could not push ledger\"; exit 1; }" in text
    from content_generator.ops import engine_state
    for rel in ("output/learning/publishing_ledger.json", "output/learning/published_posts.json",
                "output/creative/reel_1_2026-11-16.jpg", "output/creative/jar_provenance.json",
                "output/publish_log.json", "output/learning/publish_diagnostics.json",
                "output/content_2026-11-16.json"):
        assert engine_state.is_state_path(rel), rel



def test_recovery_workflows_receive_configured_vision_and_background_providers():
    """Retries must render with the same configured providers as the daily workflow."""
    import yaml

    contracts = {
        ".github/workflows/publish-recovery.yml": "Retry due publishing failures",
        ".github/workflows/retry-unposted.yml": "Retry unposted platforms/types",
        ".github/workflows/owner-override-publish.yml": "Publish the named stored pieces",
    }
    expected = {
        "GEMINI_API_KEY": "${{ secrets.GEMINI_API_KEY }}",
        "GROQ_API_KEY": "${{ secrets.GROQ_API_KEY }}",
        "OPENROUTER_API_KEY": "${{ secrets.OPENROUTER_API_TOKEN }}",
        "HF_TOKEN": "${{ secrets.HF_TOKEN }}",
        "NVIDIA_API_KEY": "${{ secrets.NVIDIA_API_KEY }}",
        "NVIDIA_MODEL": "${{ secrets.NVIDIA_MODEL }}",
        "PIXAZO_API_KEY": "${{ secrets.PIXAZO_API_KEY }}",
        "FAL_KEY": "${{ secrets.FLUX_API_KEY }}",
        "RUNWAY_API_KEY": "${{ secrets.RUNWAY_API_KEY }}",
        "PEXELS_API_KEY": "${{ secrets.PEXELS_API_KEY }}",
        "PIXABAY_API_KEY": "${{ secrets.PIXABAY_API_KEY }}",
        "KAGGLE_API_TOKEN": "${{ secrets.KAGGLE_API_TOKEN }}",
        "KAGGLE_TOKEN": "${{ secrets.KAGGLE_TOKEN }}",
        "KAGGLE_API_KEY": "${{ secrets.KAGGLE_API_KEY }}",
        "KAGGLE_USERNAME": "${{ secrets.KAGGLE_USERNAME }}",
        "KAGGLE_KEY": "${{ secrets.KAGGLE_KEY }}",
    }
    for relative_path, step_name in contracts.items():
        data = yaml.safe_load((ROOT / relative_path).read_text(encoding="utf-8"))
        steps = next(iter(data["jobs"].values()))["steps"]
        step = next(item for item in steps if item.get("name") == step_name)
        env = step.get("env") or {}
        for name, value in expected.items():
            assert env.get(name) == value, f"{relative_path} is missing {name}"
    # GitHub Models inference is retired; never wire it into the vision fallback.
    recovery = yaml.safe_load((ROOT / ".github/workflows/publish-recovery.yml").read_text(encoding="utf-8"))
    recovery_step = next(
        item for item in next(iter(recovery["jobs"].values()))["steps"]
        if item.get("name") == "Retry due publishing failures"
    )
    assert "GITHUB_MODELS_TOKEN" not in (recovery_step.get("env") or {})


def test_retry_workflow_generates_missing_daily_pack_from_07_ist():
    """A missed 06:13 IST cron must not wait another hour for the next retry."""
    import yaml

    path = ROOT / ".github" / "workflows" / "retry-unposted.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps = next(iter(data["jobs"].values()))["steps"]
    step = next(item for item in steps if item.get("name") == "Self-resume if today still has unposted pieces (cron backstop)")
    script = step["run"]
    assert 'if [ "$PENDING" = "no_pack" ] && [ "$HOUR_IST" -ge 7 ]; then' in script
    assert "DAILY_ACTIVE" in script and "DAILY_DISPATCHED" in script
    assert "dispatch_with_retry gh workflow run daily.yml" in script
    assert "no pack by 07:00 IST" in script
