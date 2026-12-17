# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""A profile's venue identity: public name, description and official domains."""

import pytest
import yaml

from nova_core.config.schema import Config
from nova_core.profiles.store import ProfileError, ProfileStore, profile_config

pytestmark = pytest.mark.runtime

EMPTY = {'name': '', 'description': '', 'official_domains': []}


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    monkeypatch.setattr("nova_core.profiles.store.avatar_settings",
                        lambda _: {"enabled": True, "dataset_ids": ["a" * 32]})
    config = Config()
    config.model.avatar_id = "musetalk_angela"
    store = ProfileStore(tmp_path / "profiles.yaml")
    return store, config, store.initialize(config)


def _save(store, data):
    return store.save_profiles(data["profiles"], expected_revision=data["profiles_revision"])


def test_default_is_empty_and_profiles_saved_without_the_block_load(profiles):
    store, config, data = profiles
    assert data['profiles'][0]['venue_identity'] == EMPTY
    for profile in data['profiles']:
        profile.pop('venue_identity')
    store.path.write_text(yaml.safe_dump(data), encoding='utf8')
    loaded = store.load()
    assert all(p['venue_identity'] == EMPTY for p in loaded['profiles'])
    assert profile_config(config, loaded['profiles'][0]).llm.venue_identity.name == ''


def test_identity_is_role_owned_normalized_and_separate_from_allowed_domains(profiles):
    store, config, data = profiles
    data['profiles'][0]['venue_identity'] = {
        'name': ' 示範展館 ', 'description': '公開的展覽場館',
        'official_domains': ['Example.COM', 'example.com', 'news.example.org']}
    data['profiles'][0]['web_search'] = {'enabled': True, 'allowed_domains': ['gov.tw']}
    saved = _save(store, data)
    assert saved['profiles'][0]['venue_identity'] == {
        'name': '示範展館', 'description': '公開的展覽場館',
        'official_domains': ['example.com', 'news.example.org']}
    assert saved['profiles'][0]['web_search']['allowed_domains'] == ['gov.tw']
    assert saved['profiles'][1]['venue_identity'] == EMPTY
    snapshot = profile_config(config, saved['profiles'][0])
    assert snapshot.llm.venue_identity.name == '示範展館'
    assert snapshot.llm.venue_identity.official_domains == ['example.com', 'news.example.org']
    assert snapshot.profile_web_search['allowed_domains'] == ['gov.tw']


@pytest.mark.parametrize('domain', ['localhost', '127.0.0.1', '192.168.1.5', 'https://example.com/a',
                                    'example.com/path', 'intranet', 'user@example.com'])
def test_non_public_domains_are_rejected(profiles, domain):
    store, _, data = profiles
    data['profiles'][0]['venue_identity'] = {'official_domains': [domain]}
    with pytest.raises(ProfileError):
        _save(store, data)


def test_unknown_keys_and_overlong_text_are_rejected(profiles):
    store, _, data = profiles
    data['profiles'][0]['venue_identity'] = {'system_prompt': 'x'}
    with pytest.raises(ProfileError):
        _save(store, data)
    data['profiles'][0]['venue_identity'] = {'description': 'x' * 501}
    with pytest.raises(ProfileError):
        _save(store, data)
