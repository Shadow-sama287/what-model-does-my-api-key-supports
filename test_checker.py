import asyncio
import os
import re
import sys
import tempfile
import zlib
import httpx
from checker import detect_provider, APIKeyChecker, PROVIDER_MODELS, ModelCheckResult
from exporter import export_report, normalize_export_path, swap_path_extension
from version import APP_NAME, APP_VERSION, APP_VERSION_TUPLE
import app as tui_app

def test_detect_provider():
    print("Testing detect_provider...")
    
    # 1. Gemini Legacy
    prov, msg = detect_provider("AIzaSySomeLettersAndNumbers_12345678")
    assert prov == "Gemini", f"Expected Gemini, got {prov}"
    print("[SUCCESS] Gemini Legacy detected")
    
    # 2. Gemini New
    prov, msg = detect_provider("AQ.Ab-SomeNewLettersAndNumbers_12345678")
    assert prov == "Gemini", f"Expected Gemini, got {prov}"
    print("[SUCCESS] Gemini New detected")
    
    # 3. Anthropic
    prov, msg = detect_provider("sk-ant-api03-1234567890abcdef")
    assert prov == "Anthropic", f"Expected Anthropic, got {prov}"
    print("[SUCCESS] Anthropic detected")
    
    # 4. Groq
    prov, msg = detect_provider("gsk_123456789012345678901234567890123456789012345678")
    assert prov == "Groq", f"Expected Groq, got {prov}"
    print("[SUCCESS] Groq detected")
    
    # 5. OpenRouter
    prov, msg = detect_provider("sk-or-v1-1234567890")
    assert prov == "OpenRouter", f"Expected OpenRouter, got {prov}"
    print("[SUCCESS] OpenRouter detected")
    
    # 6. Tavily
    prov, msg = detect_provider("tvly-1234567890abcdef")
    assert prov == "Unsupported", f"Expected Unsupported for Tavily, got {prov}"
    print("[SUCCESS] Tavily key flagged as Unsupported")
    
    # 7. OpenAI Project
    prov, msg = detect_provider("sk-proj-1234567890abcdef1234567890abcdef")
    assert prov == "OpenAI", f"Expected OpenAI for sk-proj-, got {prov}"
    print("[SUCCESS] OpenAI Project Key detected")
    
    # 8. DeepSeek (sk- with 32 char suffix, 35 chars total)
    prov, msg = detect_provider("sk-12345678901234567890123456789012")
    assert prov == "DeepSeek", f"Expected DeepSeek for 35 chars key, got {prov}"
    print("[SUCCESS] DeepSeek detected based on 35 character pattern")
    
    # 9. OpenAI User (sk- with 48 char suffix, 51 chars total)
    prov, msg = detect_provider("sk-123456789012345678901234567890123456789012345678")
    assert prov == "OpenAI", f"Expected OpenAI for 51 chars key, got {prov}"
    print("[SUCCESS] OpenAI User key detected based on 51 character pattern")
    
    print("All detection tests passed!\n")

async def test_mock_checking():
    print("Testing mock checking backend...")
    
    # Test valid mock key
    checker_free = APIKeyChecker("Gemini", "mock-gemini-free-key")
    is_valid, msg = await checker_free.check_key_validity_early()
    assert is_valid == True, f"Expected valid mock key, got {is_valid}: {msg}"
    print("[SUCCESS] Early validation succeeded for mock key")
    
    # Check free key active model (gemini-1.5-flash)
    import httpx
    async with httpx.AsyncClient() as client:
        res_flash = await checker_free.check_single_model("gemini-1.5-flash", client)
        assert res_flash.status == "Active", f"Expected Active, got {res_flash.status}"
        assert res_flash.status_code == 200
        print("[SUCCESS] Free key allows gemini-1.5-flash")
        
        # Check free key restricted model (gemini-1.5-pro)
        res_pro = await checker_free.check_single_model("gemini-1.5-pro", client)
        assert res_pro.status == "Restricted (Free Tier)", f"Expected Restricted, got {res_pro.status}"
        assert res_pro.status_code == 403
        print("[SUCCESS] Free key restricts gemini-1.5-pro")
        
        # Check free key unsupported model (1.0-pro)
        res_old = await checker_free.check_single_model("gemini-1.0-pro", client)
        assert res_old.status == "Unsupported/Inactive", f"Expected Unsupported, got {res_old.status}"
        assert res_old.status_code == 404
        print("[SUCCESS] Free key reports gemini-1.0-pro as Unsupported")

        # Test quota exhausted mock key
        checker_quota = APIKeyChecker("OpenAI", "mock-openai-quota-key")
        res_quota = await checker_quota.check_single_model("gpt-4o", client)
        assert res_quota.status == "Quota Exhausted", f"Expected Quota Exhausted, got {res_quota.status}"
        assert res_quota.status_code == 429
        print("[SUCCESS] Quota exhausted key flags 429 correctly")

        # Verify updated Gemini curated lineup and mock tier behavior
        gemini_models = PROVIDER_MODELS["Gemini"]
        for expected in ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-omni-1.2-flash", "gemma-4-31b-it", "gemini-pro-latest"):
            assert expected in gemini_models, f"Expected {expected} in Gemini curated models"
        for expected_or in ("google/gemini-4-hydrogen", "google/gemini-4-neon", "google/gemini-4-carbon"):
            assert expected_or in PROVIDER_MODELS["OpenRouter"], f"Expected {expected_or} in OpenRouter models"
        print("[SUCCESS] Updated Gemini 4 / 3.x / Omni / Gemma 4 models present")

        res_hydrogen = await checker_free.check_single_model("gemini-4-hydrogen", client)
        assert res_hydrogen.status == "Active", f"Expected Active, got {res_hydrogen.status}"
        res_flash_38 = await checker_free.check_single_model("gemini-3.8-flash", client)
        assert res_flash_38.status == "Active", f"Expected Active, got {res_flash_38.status}"
        res_carbon = await checker_free.check_single_model("gemini-4-carbon", client)
        assert res_carbon.status == "Restricted (Free Tier)", f"Expected Restricted, got {res_carbon.status}"
        print("[SUCCESS] Mock free-tier checks handle Gemini 4 / 3.x models accurately")

    print("All mock checking tests passed!\n")

def test_version_and_cli():
    print("Testing version metadata and CLI options...")
    assert APP_VERSION == "3.0.1", f"Expected 3.0.1, got {APP_VERSION}"
    assert APP_VERSION_TUPLE == (3, 0, 1, 0), f"Unexpected version tuple: {APP_VERSION_TUPLE}"
    assert f"v{APP_VERSION}" in tui_app.ModelCheckApp.TITLE
    args = tui_app.parse_args(["--version"])
    assert args.version is True
    assert tui_app.main(["--version"]) == 0
    print(f"[SUCCESS] {APP_NAME} v{APP_VERSION} metadata and --version CLI check passed!\n")

async def test_security_and_parsers():
    print("Testing key redaction, header auth, and parser edge cases...")
    secret_key = "AIzaSySuperSecretTestKey1234567890"
    checker = APIKeyChecker("Gemini", secret_key)

    seen_headers = {}
    seen_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        seen_urls.append(str(request.url))
        if "network-fail" in str(request.url):
            raise httpx.ConnectError(f"Failed connecting with {secret_key}", request=request)
        return httpx.Response(
            403,
            json={"error": {"message": f"Denied for key {secret_key} [billing] [/bold]", "status": "PERMISSION_DENIED"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await checker.check_single_model("gemini-4-carbon", client)
        assert seen_headers.get("x-goog-api-key") == secret_key, "Gemini key must be passed in header"
        assert all(secret_key not in u for u in seen_urls), "Gemini key must not appear in URL"
        assert secret_key not in res.error_message, "Secret key leaked into error_message"
        assert res.status == "Restricted (Free Tier)"

        err_res = await checker.check_single_model("network-fail", client)
        assert err_res.status == "Error"
        assert secret_key not in err_res.error_message, "Secret key leaked into network error"

    # Anthropic 404 should categorize as Unsupported/Inactive
    anthropic_checker = APIKeyChecker("Anthropic", "sk-ant-test-key")
    def anth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"type": "not_found_error", "message": "model not found"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(anth_handler)) as client:
        anth_res = await anthropic_checker.check_single_model("claude-nonexistent", client)
        assert anth_res.status == "Unsupported/Inactive", f"Expected Unsupported/Inactive, got {anth_res.status}"

    print("[SUCCESS] Security redaction, header auth, and parser edge cases passed!\n")

def test_report_exporter():
    print("Testing multi-format report exporter (md, txt, pdf)...")
    with tempfile.TemporaryDirectory() as tmpdir:
        assert swap_path_extension(os.path.join(tmpdir, "report.md"), "pdf") == os.path.join(tmpdir, "report.pdf")
        assert swap_path_extension(os.path.join(tmpdir, "custom"), "txt") == os.path.join(tmpdir, "custom.txt")
        assert normalize_export_path(tmpdir, "pdf") == os.path.abspath(os.path.join(tmpdir, "wmd_results.pdf"))

        # Generate enough rows to verify multi-page PDF pagination as well
        results = [
            ModelCheckResult("gemini-4-hydrogen", "Active", 200, "", 42.5),
            ModelCheckResult("gemini-4-carbon", "Restricted (Free Tier)", 403, "Billing required [test]", 110.2),
            ModelCheckResult("gemini-1.0-pro", "Unsupported/Inactive", 404, "Deprecated model", 88.0),
        ] + [
            ModelCheckResult(f"extra-model-{i}", "Quota Exhausted", 429, "Rate limit exceeded for key", 15.0 + i)
            for i in range(40)
        ]

        md_path = export_report(results, "Gemini", os.path.join(tmpdir, "sub", "out_report"), "md")
        assert md_path.endswith(".md") and os.path.exists(md_path)
        with open(md_path, "r", encoding="utf-8") as f:
            md_text = f.read()
        assert "# API Key Support Report" in md_text
        assert "gemini-4-hydrogen" in md_text

        txt_path = export_report(results, "Gemini", os.path.join(tmpdir, "out_report.md"), "txt")
        assert txt_path.endswith(".txt") and os.path.exists(txt_path)
        with open(txt_path, "r", encoding="utf-8") as f:
            txt_text = f.read()
        assert "API Key Support Report" in txt_text
        assert "Provider     : Gemini" in txt_text
        assert "gemini-4-carbon" in txt_text

        pdf_path = export_report(results, "Gemini", os.path.join(tmpdir, "custom_pdf"), "pdf")
        assert pdf_path.endswith(".pdf") and os.path.exists(pdf_path)
        with open(pdf_path, "rb") as f:
            pdf_bytes = f.read()
        assert pdf_bytes.startswith(b"%PDF-1.4")
        assert pdf_bytes.rstrip().endswith(b"%%EOF")
        assert b"/Count 3" in pdf_bytes, "Expected 3-page PDF for 43 rows"

        streams = re.findall(b"stream\n(.*?)\nendstream", pdf_bytes, flags=re.DOTALL)
        assert len(streams) == 3, f"Expected 3 compressed page streams, got {len(streams)}"
        decompressed = b"\n".join(zlib.decompress(s) for s in streams).decode("cp1252")
        assert "API Key Support Report" in decompressed
        assert "gemini-4-hydrogen" in decompressed
        assert "Page 3 of 3" in decompressed

    print("[SUCCESS] Multi-format report exporter (md, txt, pdf) passed!\n")


async def test_tui_end_to_end():
    print("Testing Textual TUI end-to-end with markup safety and interactive export...")
    orig_history = tui_app.HISTORY_FILE
    orig_report = tui_app.REPORT_FILE
    with tempfile.TemporaryDirectory() as tmpdir:
        tui_app.HISTORY_FILE = os.path.join(tmpdir, "keys_history.json")
        tui_app.REPORT_FILE = os.path.join(tmpdir, "wmd_results.md")
        try:
            app = tui_app.ModelCheckApp()
            async with app.run_test(size=(120, 40)) as pilot:
                app.key_input.value = "mock-gemini-free"
                await app.action_test_key()
                assert not app.testing_in_progress
                assert len(app.check_results) == len(PROVIDER_MODELS["Gemini"])
                assert app.check_results["gemini-4-hydrogen"].status == "Active"
                assert app.check_results["gemini-4-carbon"].status == "Restricted (Free Tier)"

                # Inject hostile Rich-markup characters to verify details viewer does not crash
                app.check_results["gemini-4-carbon"] = ModelCheckResult(
                    model_name="gemini-4-carbon",
                    status="Error",
                    status_code=500,
                    error_message="Upstream [bold][/invalid][403] error payload",
                    latency_ms=12.5,
                )
                app.update_details_from_row("gemini-4-carbon")

                # 1. Click Export Report -> cancel without saving
                await pilot.click("#btn-export-report")
                await pilot.pause()
                assert isinstance(app.screen, tui_app.ExportReportModal)
                await pilot.click("#btn-cancel-export")
                await pilot.pause()
                assert not os.path.exists(tui_app.REPORT_FILE)

                # 2. Export as TXT to a custom path via the modal
                custom_txt = os.path.join(tmpdir, "custom_dir", "my_report.md")
                await pilot.click("#btn-export-report")
                await pilot.pause()
                assert isinstance(app.screen, tui_app.ExportReportModal)
                app.screen.query_one("#export-path-input", tui_app.Input).value = custom_txt
                await pilot.click("#radio-fmt-txt")
                await pilot.pause()
                updated_input = app.screen.query_one("#export-path-input", tui_app.Input).value
                assert updated_input.endswith(".txt"), f"Expected .txt swap, got {updated_input}"
                await pilot.click("#btn-confirm-export")
                await pilot.pause()
                expected_txt = os.path.join(tmpdir, "custom_dir", "my_report.txt")
                assert os.path.exists(expected_txt)
                with open(expected_txt, "r", encoding="utf-8") as f:
                    txt_report = f.read()
                assert f"v{APP_VERSION}" in txt_report
                assert "Provider     : Gemini" in txt_report
                assert "gemini-4-hydrogen" in txt_report

                # 3. Export as PDF to a custom path via the modal
                custom_pdf = os.path.join(tmpdir, "my_report.pdf")
                await pilot.click("#btn-export-report")
                await pilot.pause()
                assert isinstance(app.screen, tui_app.ExportReportModal)
                await pilot.click("#radio-fmt-pdf")
                await pilot.pause()
                app.screen.query_one("#export-path-input", tui_app.Input).value = custom_pdf
                await pilot.click("#btn-confirm-export")
                await pilot.pause()
                assert os.path.exists(custom_pdf)
                with open(custom_pdf, "rb") as f:
                    assert f.read(8) == b"%PDF-1.4"

                # 4. Export as Markdown to a custom path via the modal
                custom_md = os.path.join(tmpdir, "final_report.md")
                await pilot.click("#btn-export-report")
                await pilot.pause()
                assert isinstance(app.screen, tui_app.ExportReportModal)
                await pilot.click("#radio-fmt-md")
                await pilot.pause()
                app.screen.query_one("#export-path-input", tui_app.Input).value = custom_md
                await pilot.click("#btn-confirm-export")
                await pilot.pause()
                assert os.path.exists(custom_md)
                with open(custom_md, "r", encoding="utf-8") as f:
                    report_text = f.read()
                assert f"v{APP_VERSION}" in report_text
                assert "gemini-4-hydrogen" in report_text

                # Verify history validation handles malformed JSON gracefully and round-trips valid entries
                with open(tui_app.HISTORY_FILE, "w", encoding="utf-8") as f:
                    f.write('{"not": "a list"}')
                assert tui_app.load_keys_history() == []
                tui_app.save_key_to_history("Gemini", "AIzaSyTestDummyHistoryKey1234567890")
                loaded = tui_app.load_keys_history()
                assert len(loaded) == 1 and loaded[0]["provider"] == "Gemini"
        finally:
            tui_app.HISTORY_FILE = orig_history
            tui_app.REPORT_FILE = orig_report

    print("[SUCCESS] Textual TUI end-to-end, interactive export, and Rich markup safety passed!\n")

if __name__ == "__main__":
    test_detect_provider()
    asyncio.run(test_mock_checking())
    test_version_and_cli()
    asyncio.run(test_security_and_parsers())
    test_report_exporter()
    asyncio.run(test_tui_end_to_end())
    print("CONGRATULATIONS: All core tests passed successfully!")
