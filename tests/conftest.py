import pytest


@pytest.fixture(autouse=True)
def enable_database_access_for_each_test(transactional_db):
    pass
