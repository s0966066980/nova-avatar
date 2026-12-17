# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nova_core.server import app

pytestmark = pytest.mark.runtime


@pytest.mark.parametrize("engine", ["musetalk", "feathertalk"])
def test_prewarm_status_reports_the_avatar_of_every_real_time_engine(engine):
    config = SimpleNamespace(model=SimpleNamespace(type=engine))
    with patch.object(app, "state", SimpleNamespace(config=config, model_ready=True)):
        assert app._avatar_prewarm_status(True) is True
        assert app._avatar_prewarm_status(False) is None


def test_prewarm_status_ignores_unknown_engines():
    config = SimpleNamespace(model=SimpleNamespace(type="other"))
    with patch.object(app, "state", SimpleNamespace(config=config, model_ready=True)):
        assert app._avatar_prewarm_status(True) is None
