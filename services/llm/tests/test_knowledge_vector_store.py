# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

import pytest

from nova_llm.knowledge.vector_store import VectorIndex, scope_filter

pytestmark = pytest.mark.llm


def test_scope_filter_uses_equality_for_ids_and_in_for_lists():
    assert scope_filter("d1", "x") == {
        "operator": "AND",
        "conditions": [
            {"field": "meta.dataset_id", "operator": "==", "value": "d1"},
            {"field": "meta.document_id", "operator": "==", "value": "x"},
        ],
    }
    many = scope_filter(["a", "b"])
    assert many["conditions"] == [
        {"field": "meta.dataset_id", "operator": "in", "value": ["a", "b"]}
    ]


def test_has_dim_probes_disk_without_creating_a_store(tmp_path):
    index = VectorIndex(tmp_path)
    assert not index.has_dim(0)
    assert not index.has_dim(8)
    assert index.existing_store(8) is None
    assert not (tmp_path / "d8").exists()
    (tmp_path / "d8").mkdir()
    assert index.has_dim(8)
