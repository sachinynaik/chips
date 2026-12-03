from unittest.mock import MagicMock, patch

from chips.ops.reembed_memories import reembed_memories


def test_reembed_memories_constructs_the_explicit_operator_pipeline() -> None:
    connection = MagicMock()
    provider = MagicMock()
    runner = MagicMock()
    runner.run.return_value = 7

    with (
        patch("chips.ops.reembed_memories.psycopg.connect", return_value=connection) as connect,
        patch("chips.ops.reembed_memories.create_embedding_provider", return_value=provider),
        patch("chips.ops.reembed_memories.MemoryRepository") as repository_class,
        patch("chips.ops.reembed_memories.MemoryReembedder", return_value=runner) as reembedder_class,
    ):
        assert reembed_memories("postgresql://chips", batch_size=32) == 7

    connect.assert_called_once_with("postgresql://chips")
    repository_class.assert_called_once_with(connection)
    reembedder_class.assert_called_once_with(repository_class.return_value, provider)
    runner.run.assert_called_once_with(batch_size=32)
    connection.close.assert_called_once_with()
