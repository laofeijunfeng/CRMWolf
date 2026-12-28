"""The approved proposal-policy revision stays on the linear Alembic chain."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_revision_151_is_present_and_descends_from_150() -> None:
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    script = ScriptDirectory.from_config(config)

    revision = script.get_revision("151_assistant_proposal_policy")

    assert revision.down_revision == "151_customer_license_authorized_users"
    assert script.get_revision("02352b41bcb6").down_revision == "153_remove_customer_profile_complete"
    assert script.get_revision("154_assistant_conversations").down_revision == "153_remove_customer_profile_complete"
    assert script.get_revision("155_assistant_message_identity").down_revision == "154_assistant_conversations"
    assert script.get_revision("156_assistant_historical_messages").down_revision == "155_assistant_message_identity"
    assert script.get_revision("157_merge_assistant_conversation_paths").down_revision == (
        "02352b41bcb6",
        "156_assistant_historical_messages",
    )
    assert script.get_revision("158_assistant_model_failure_feedback").down_revision == (
        "157_merge_assistant_conversation_paths"
    )


def test_revision_199_descends_from_198_and_migrates_legacy_json_schema() -> None:
    import importlib.util
    from datetime import datetime

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    script = ScriptDirectory.from_config(config)

    rev = script.get_revision("199_ai_config_thinking_policy_and_json_object")
    assert rev is not None
    assert rev.down_revision == "198_team_shared_view_permission"
    assert script.get_heads() == ["199_ai_config_thinking_policy_and_json_object"]

    mig_path = root / "migrations" / "versions" / "199_ai_config_thinking_policy_and_json_object.py"
    spec = importlib.util.spec_from_file_location("mig199", mig_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                """
                CREATE TABLE crm_ai_config (
                    id INTEGER PRIMARY KEY,
                    team_id INTEGER NOT NULL,
                    api_host VARCHAR(255) NOT NULL,
                    api_key_encrypted VARCHAR(255) NOT NULL,
                    model_name VARCHAR(100) NOT NULL,
                    temperature FLOAT NOT NULL,
                    max_tokens INTEGER NOT NULL,
                    structured_output_mode VARCHAR(16) NOT NULL,
                    assistant_verified_fingerprint VARCHAR(64),
                    assistant_verified_at DATETIME
                )
                """
            )
        )
        conn.execute(
            sa.text(
                """
                INSERT INTO crm_ai_config
                    (id, team_id, api_host, api_key_encrypted, model_name, temperature, max_tokens,
                     structured_output_mode, assistant_verified_fingerprint, assistant_verified_at)
                VALUES
                    (1, 1, 'https://a.example/v1', 'enc1', 'gpt-4o', 0.1, 1024, 'json_schema', 'fp1', :ts),
                    (2, 2, 'https://b.example/v1', 'enc2', 'deepseek-chat', 0.1, 1024, 'json_object', 'fp2', :ts)
                """
            ),
            {"ts": datetime(2026, 12, 20, 12, 0)},
        )
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mod.upgrade()
        rows = conn.execute(
            sa.text(
                "SELECT id, structured_output_mode, thinking_policy, assistant_verified_fingerprint, "
                "assistant_verified_at FROM crm_ai_config ORDER BY id"
            )
        ).fetchall()
        assert rows == [
            (1, "json_object", "compatible", None, None),
            (2, "json_object", "compatible", None, None),
        ]
        with Operations.context(ctx):
            mod.downgrade()
        cols = [c["name"] for c in sa.inspect(conn).get_columns("crm_ai_config")]
        assert "thinking_policy" not in cols
    engine.dispose()
