"""The nginx publisher must add the photo-import route without touching anything else.

Everything here runs against temporary files with nginx and systemctl replaced by
recorders; no real server configuration is read or written.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PATH = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "atlas-publish-native-api-routes.py"


@pytest.fixture()
def publisher(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("atlas_nginx_publisher_under_test", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    vhost = tmp_path / "atlas.conf"
    body = "server {\n    listen 443 ssl;\n    include /etc/nginx/snippets/atlas-native-api-routes.conf; # " + module.MARKER + "\n}\n"
    vhost.write_text(body)
    calls: list[list[str]] = []
    state = {"nginx_ok": True, "effective": body}

    def run(args):
        calls.append(list(args))
        if args[:2] == ["nginx", "-T"]:
            return SimpleNamespace(returncode=0, stdout=state["effective"], stderr="")
        if args[:2] == ["nginx", "-t"]:
            return SimpleNamespace(returncode=0 if state["nginx_ok"] else 1, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(module, "SNIPPET", tmp_path / "snippet.conf")
    monkeypatch.setattr(module, "BACKUPS", tmp_path / "backups")
    monkeypatch.setattr(module, "find_vhost", lambda: (vhost, body, body.rindex("}")))
    monkeypatch.setattr(module, "live_route_check", lambda attempts=10: True)
    monkeypatch.setattr(module, "local_request", lambda path: state.get("photo", ("405", "application/json", 0)))
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    return module, state, calls, vhost


def _main(module, monkeypatch, flag):
    monkeypatch.setattr(sys, "argv", ["publisher", flag])
    return module.main()


def test_snippet_adds_one_photo_route_after_the_original_text(publisher):
    module = publisher[0]
    assert module.SNIPPET_TEXT.startswith(module.SNIPPET_TEXT_V1)
    assert module.SNIPPET_TEXT.count("location = /demo/import/image {") == 1
    assert module.SNIPPET_TEXT.count("{") == module.SNIPPET_TEXT.count("}") == 3
    assert "client_max_body_size 8m;" in module.IMAGE_ROUTE_TEXT
    assert "proxy_set_header Authorization $http_authorization;" in module.IMAGE_ROUTE_TEXT


def test_check_reports_a_missing_photo_route_and_changes_nothing(publisher, monkeypatch, capsys):
    module, _, calls, vhost = publisher
    module.SNIPPET.write_text(module.SNIPPET_TEXT_V1)
    before = vhost.read_text()
    assert _main(module, monkeypatch, "--check") == 0
    assert "NGINX_NATIVE_API_ROUTES=PHOTO_ROUTE_MISSING" in capsys.readouterr().out
    assert module.SNIPPET.read_text() == module.SNIPPET_TEXT_V1
    assert vhost.read_text() == before
    assert ["systemctl", "reload", "nginx"] not in calls


def test_apply_upgrades_an_earlier_managed_snippet_with_a_backup(publisher, monkeypatch, capsys):
    module, _, calls, vhost = publisher
    module.SNIPPET.write_text(module.SNIPPET_TEXT_V1)
    before = vhost.read_text()
    assert _main(module, monkeypatch, "--apply") == 0
    assert module.SNIPPET.read_text() == module.SNIPPET_TEXT
    assert vhost.read_text() == before  # the include line was already there
    backups = list(module.BACKUPS.iterdir())
    assert len(backups) == 1 and backups[0].read_text() == module.SNIPPET_TEXT_V1
    assert ["systemctl", "reload", "nginx"] in calls
    assert "NATIVE_PHOTO_ROUTE_PUBLISHED=YES" in capsys.readouterr().out


def test_failed_nginx_test_restores_the_earlier_snippet(publisher, monkeypatch):
    module, state, _, _ = publisher
    module.SNIPPET.write_text(module.SNIPPET_TEXT_V1)
    monkeypatch.setattr(module, "live_route_check", lambda attempts=10: False)
    with pytest.raises(RuntimeError):
        _main(module, monkeypatch, "--apply")
    assert module.SNIPPET.read_text() == module.SNIPPET_TEXT_V1


def test_a_hand_written_photo_route_is_left_for_manual_review(publisher, monkeypatch):
    module, state, _, _ = publisher
    module.SNIPPET.write_text(module.SNIPPET_TEXT_V1)
    state["effective"] += "location = /demo/import/image { return 404; }\n"
    with pytest.raises(RuntimeError, match="manual review"):
        _main(module, monkeypatch, "--apply")
    assert module.SNIPPET.read_text() == module.SNIPPET_TEXT_V1


def test_current_snippet_is_recognised_as_already_managed(publisher, monkeypatch, capsys):
    module = publisher[0]
    module.SNIPPET.write_text(module.SNIPPET_TEXT)
    assert _main(module, monkeypatch, "--apply") == 0
    assert "NGINX_NATIVE_API_ROUTES=ALREADY_MANAGED" in capsys.readouterr().out


def test_photo_route_answered_by_the_website_is_rolled_back(publisher, monkeypatch):
    module, state, _, _ = publisher
    module.SNIPPET.write_text(module.SNIPPET_TEXT_V1)
    state["photo"] = ("200", "text/html", 0)
    with pytest.raises(RuntimeError, match="Photo route"):
        _main(module, monkeypatch, "--apply")
    assert module.SNIPPET.read_text() == module.SNIPPET_TEXT_V1
