"""Registry integrity tests: every card is wired correctly."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.operations.registry import CATEGORIES, ops_by_category, registry  # noqa: E402

EXPECTED_IDS = {
    "convert", "video_to_audio", "volume", "normalize", "pitch", "tempo", "precount", "bpm",
    "cut", "fade", "loop", "concat", "sequence", "vocals", "accompaniment", "guide",
    "ktv", "video_cut", "ppt", "photo_video", "kugou", "links", "denoise", "lyrics",
}


def test_expected_operations_present():
    assert {op.id for op in registry()} == EXPECTED_IDS


def test_every_op_has_handler_and_metadata():
    for op in registry():
        assert op.title and op.subtitle and op.icon
        assert op.mode in ("instant", "panel")
        assert op.category in {key for key, _ in CATEGORIES}
        if op.panel == "download":
            assert op.query_only and op.handler is not None
        else:
            assert op.accepts
            assert op.handler is not None


def test_parameters_have_valid_defaults():
    for op in registry():
        for param in op.params:
            if param.kind == "choice":
                values = [value for value, _ in param.options]
                assert param.default in values, f"{op.id}.{param.key}"
            elif param.kind in ("int", "float"):
                assert param.default is not None
        # Every default is JSON-serialisable (stored in config.json).
        import json

        json.dumps(op.default_params())


def test_panels_are_known():
    for op in registry():
        assert op.panel in (None, "cut", "concat", "photos", "download")


def test_categories_non_empty():
    groups = ops_by_category()
    assert len(groups) == len(CATEGORIES)
    for label, ops in groups:
        assert label and ops
