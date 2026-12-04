"""Phase 2 startup and configuration tests."""

from core.runtime_config import BASE_DIR, load_config


def test_base_directory_exists():
    assert BASE_DIR.exists()


def test_config_loads_without_credentials():
    config = load_config()
    assert config.base_dir == BASE_DIR
    assert isinstance(config.pexels_api_key, str)
    assert isinstance(config.pexels_enabled, bool)
    assert isinstance(config.youtube_client_id, str)
    assert isinstance(config.youtube_client_secret, str)
