from app.ai.config import load_config, DEFAULT_URL


def test_the_ai_config_has_safe_defaults_and_reads_overrides():
    default = load_config({})
    assert (default.enabled, default.provider, default.configured, default.failure) == (False, 'real', False, 'missing_api_key')
    assert (default.base_url, default.model, default.planning_timeout, default.answering_timeout) == (DEFAULT_URL, 'chat', 15, 30)
    blank = load_config({key: '' for key in ('FITOS_AI_ASSISTANT_ENABLED', 'FITOS_AI_PROVIDER', 'DEVEXPERT_API_KEY', 'DEVEXPERT_BASE_URL', 'DEVEXPERT_CHAT_MODEL', 'FITOS_AI_PLANNING_TIMEOUT_SECONDS', 'FITOS_AI_ANSWERING_TIMEOUT_SECONDS')})
    assert blank.failure == 'invalid_configuration'
    full = load_config({'FITOS_AI_ASSISTANT_ENABLED': ' True ', 'FITOS_AI_PROVIDER': 'real', 'DEVEXPERT_API_KEY': 'secret\n', 'DEVEXPERT_BASE_URL': ' https://host/v1/\n', 'DEVEXPERT_CHAT_MODEL': 'other', 'FITOS_AI_PLANNING_TIMEOUT_SECONDS': '2', 'FITOS_AI_ANSWERING_TIMEOUT_SECONDS': '4'})
    assert full.enabled and full.configured and full.has_api_key
    assert (full.base_url, full.model, full.planning_timeout, full.answering_timeout) == ('https://host/v1', 'other', 2, 4)
    assert 'secret' not in repr(full) and 'secret' not in str(full)
    for value in ('yes', '1'):
        assert not load_config({'FITOS_AI_ASSISTANT_ENABLED': value}).enabled
    fake = load_config({'FITOS_AI_PROVIDER': 'fake', 'DEVEXPERT_CHAT_MODEL': '', 'DEVEXPERT_BASE_URL': 'bad', 'FITOS_AI_PLANNING_TIMEOUT_SECONDS': 'bad'})
    assert fake.configured and fake.failure is None and not fake.has_api_key


def test_a_malformed_configuration_is_reported_without_echoing_values():
    bad = {
        'DEVEXPERT_BASE_URL': ['relative', 'ftp://host', 'https://u:p@host', 'http://@host/v1', 'http://:@host/v1', 'https://host?x', 'https://host#x', 'https://host?', 'https://host#', 'https://ho st', 'https://ho\tst', 'https://ho\nst', 'http://host:abc'],
        'DEVEXPERT_CHAT_MODEL': ['', 'bad model', 'bad\x01model'],
        'DEVEXPERT_API_KEY': ['bad key', 'bad\x01key', 'olé'],
        'FITOS_AI_PLANNING_TIMEOUT_SECONDS': ['abc', 'nan', 'inf', '0', '-1', '121'],
        'FITOS_AI_ANSWERING_TIMEOUT_SECONDS': ['abc', 'nan', 'inf', '0', '-1', '121'],
        'FITOS_AI_PROVIDER': ['unknown'],
    }
    for key, values in bad.items():
        for value in values:
            config = load_config({'DEVEXPERT_API_KEY': 'valid', key: value})
            assert not config.configured and config.failure == 'invalid_configuration', (key, value)
            if key in ('DEVEXPERT_BASE_URL', 'DEVEXPERT_CHAT_MODEL', 'DEVEXPERT_API_KEY') and value:
                assert value not in repr(config) and value not in str(config)
