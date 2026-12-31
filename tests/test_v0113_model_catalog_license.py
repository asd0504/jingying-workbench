"""v0.11.3：模型目录字段（family/variant/backend/distribution/license_tier）与许可复核修正测试。"""

from __future__ import annotations

import pytest

from app.engines import model_catalog as mc


def test_catalog_validates_and_unique() -> None:
    mc.validate_catalog()
    models = mc.all_models()
    assert len(models) >= 25
    ids = [m["id"] for m in models]
    assert len(ids) == len(set(ids))
    fv = [(m["family"], m["variant"]) for m in models]
    assert len(fv) == len(set(fv))
    for m in models:
        assert m["license_tier"] in mc.LICENSE_TIERS
        assert m["distribution"] in mc.DISTRIBUTIONS
        assert m["family"] and m["variant"] and m["backend"] and m["license"]


def test_catalog_license_metadata_fixes() -> None:
    qwen = mc.model_by_id("qwen-image-2.1")
    assert "Qwen Research License" in qwen["license"]
    assert qwen["license_tier"] == "non_commercial"
    assert mc.is_restricted_license(qwen) is True

    ltx = mc.model_by_id("ltx-video-2b")
    assert "LTXV Open Weights License" in ltx["license"]
    assert ltx["license_tier"] == "conditional"

    migan = mc.model_by_id("mi-gan")
    assert "非商用" in migan["license"] or "non" in migan["license"].lower()
    assert migan["license_tier"] == "non_commercial"

    mat = mc.model_by_id("mat")
    assert mat["license_tier"] == "unknown"

    hy = mc.model_by_id("hunyuanvideo-1.5")
    assert hy["license_tier"] == "conditional"
    assert "欧盟" in hy["notes"] or "地域" in hy["notes"]

    klein = mc.model_by_id("flux2-klein-4b")
    assert klein["license_tier"] == "permissive"
    assert "4B" in klein["notes"]
    assert mc.is_restricted_license(klein) is False


def test_catalog_distribution_consistency() -> None:
    models = mc.all_models()
    for m in models:
        if m["status"] == "integrated":
            assert m["distribution"] == "app_managed", m["id"]
            assert m["backend"] == "builtin", m["id"]
        elif m["backend"] in ("ollama", "stable-diffusion.cpp", "external"):
            assert m["distribution"] == "external_backend", m["id"]
        else:
            assert m["distribution"] == "catalog_only", m["id"]


def test_license_tier_helpers() -> None:
    assert mc.is_restricted_license("permissive") is False
    assert mc.is_restricted_license("openrail") is False
    assert mc.is_restricted_license("conditional") is True
    assert mc.is_restricted_license("non_commercial") is True
    assert mc.is_restricted_license("unknown") is True
    assert mc.is_restricted_license("bogus") is True
    assert "非商用" in mc.license_tier_label("non_commercial")
    assert "待核" in mc.license_tier_label("unknown")
    assert mc.license_tier_label({"license_tier": "permissive"}).startswith("宽松开源")


def test_deploy_page_shows_license_warning(qtbot, monkeypatch) -> None:
    from app.runtime import gpu_profile

    monkeypatch.setenv(gpu_profile.ENV_PROFILE, "v24")
    monkeypatch.setenv("JINGYING_OLLAMA_URL", "http://127.0.0.1:9")
    from app.ui.pages.deploy_page import DeployPage

    dp = DeployPage()
    qtbot.addWidget(dp)
    rec_text = dp.recommend_label.text()
    assert "⚠有条件许可" in rec_text
    assert "LTX-Video 2B" in rec_text
    warn = dp.license_label.text()
    assert "许可提示" in warn
    assert "Qwen-Image 2.1" in warn and "Qwen Research License" in warn
    assert "LTX-Video 2B" in warn and "HunyuanVideo 1.5 8.3B" in warn
