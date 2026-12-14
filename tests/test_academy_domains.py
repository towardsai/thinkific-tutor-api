from dataclasses import replace

import pytest

from thinkific_tutor import helper_catalog
from thinkific_tutor.academy_hosts import ACADEMY_HOSTS, browser_url_is_allowed
from thinkific_tutor.course_mapper import resolve_lesson_context
from thinkific_tutor.helper_settings import HelperSettings
from thinkific_tutor.schemas import ThinkificEntity, ThinkificLessonContext, ThinkificUser
from thinkific_tutor.settings import Settings


def player_context(host):
    return ThinkificLessonContext(
        url=f"https://{host}/courses/take/agent-engineering/lessons/intro",
        course=ThinkificEntity(title="Agent Engineering"),
        lesson=ThinkificEntity(id="123", title="Intro"),
        user=ThinkificUser(id="learner"),
    )


@pytest.mark.parametrize("host", ACADEMY_HOSTS)
def test_default_tutor_and_helper_accept_both_academy_domains(monkeypatch, host):
    for prefix in ("THINKIFIC", "HELPER"):
        for setting in ("ALLOWED_ORIGINS", "ALLOWED_HOSTS"):
            monkeypatch.delenv(f"{prefix}_{setting}", raising=False)

    tutor = Settings()
    for app in (tutor, HelperSettings()):
        assert f"https://{host}" in app.cors_origins()
        assert browser_url_is_allowed(f"https://{host}/", app.allowed_hosts, app.allowed_origins)
        for lookalike in (f"{host}.example", f"other.{host}", "fakeacademy.towardsai.com"):
            assert not browser_url_is_allowed(f"https://{lookalike}/", app.allowed_hosts, app.allowed_origins)

    context = player_context(host)
    resolved = resolve_lesson_context(context, configured=tutor)
    assert resolved.source_key == "agentic_ai_engineering"
    assert resolved.course_url.startswith(f"https://{host}/courses/")
    assert resolve_lesson_context(context.model_copy(update={"user": None}), configured=tutor) is None
    assert resolve_lesson_context(player_context(f"other.{host}"), configured=tutor) is None


@pytest.mark.parametrize("catalog_host", ACADEMY_HOSTS)
def test_public_helper_routes_the_same_catalog_paths_on_both_hosts(monkeypatch, catalog_host):
    path = "/courses/agent-engineering"
    monkeypatch.setattr(helper_catalog, "all_pages", lambda: [{"host": catalog_host, "path": path}])
    for host in ACADEMY_HOSTS:
        assert helper_catalog.page_is_allowed(f"https://{host}{path}")
        assert not helper_catalog.page_is_allowed(f"https://{host}/unlisted")
        assert not helper_catalog.page_is_allowed(f"https://{host}/courses/take/agent-engineering")
    assert not helper_catalog.page_is_allowed(f"https://fakeacademy.towardsai.com{path}")


def test_explicit_runtime_settings_limit_each_service(monkeypatch):
    old, new = ACADEMY_HOSTS
    for prefix in ("THINKIFIC", "HELPER"):
        monkeypatch.setenv(f"{prefix}_ALLOWED_HOSTS", f"towardsai.com,{old}")
        monkeypatch.setenv(f"{prefix}_ALLOWED_ORIGINS", f"https://towardsai.com,https://{old}")

    tutor, helper = Settings(), HelperSettings()
    for app in (tutor, helper):
        assert f"https://{new}" not in app.cors_origins()
        assert not browser_url_is_allowed(f"https://{new}/", app.allowed_hosts, app.allowed_origins)
        assert not browser_url_is_allowed(f"http://{old}/", app.allowed_hosts, app.allowed_origins)
        assert not browser_url_is_allowed(f"https://{old}:8080/", app.allowed_hosts, app.allowed_origins)
    assert resolve_lesson_context(player_context(new), configured=tutor) is None

    # During cutover a restricted .net deployment may get an all-.com catalog.
    monkeypatch.setattr(helper_catalog, "helper_settings", replace(helper, site_wide_hosts=(new,)))
    monkeypatch.setattr(helper_catalog, "all_pages", lambda: [{"host": new, "path": "/one-course"}])
    assert helper_catalog.page_is_allowed(f"https://{old}/one-course")
    assert new not in helper_catalog.allowed_paths_by_host()
    assert not helper_catalog.page_is_allowed(f"https://{new}/one-course")

    monkeypatch.setenv("THINKIFIC_ALLOWED_ORIGINS", "")
    assert Settings().cors_origins() == []
