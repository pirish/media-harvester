from __future__ import annotations

from collections.abc import Callable

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.tasks.contracts import TaskQueueBackend
from media_harvester.core.tasks.database_queue import DatabaseTaskQueue
from media_harvester.core.tasks.redis_queue import RedisTaskQueueBackend

TaskQueueFactory = Callable[[InstanceConfig, DatabaseManager], TaskQueueBackend]


class TaskQueueRegistry:
    """Pluggable registry resolving configured TaskQueueBackend implementations."""

    def __init__(self) -> None:
        self._factories: dict[str, TaskQueueFactory] = {
            "database": lambda _cfg, db: DatabaseTaskQueue(db),
            "redis": lambda cfg, db: RedisTaskQueueBackend(config=cfg, db=db),
        }

    def register(self, name: str, factory: TaskQueueFactory) -> None:
        self._factories[name] = factory

    def create(self, config: InstanceConfig, db: DatabaseManager) -> TaskQueueBackend:
        factory = self._factories.get(config.task_queue_backend)
        if factory is None:
            available = ", ".join(sorted(self._factories))
            raise ValueError(
                f"Unknown task_queue_backend '{config.task_queue_backend}'. "
                f"Registered backends: {available}"
            )
        return factory(config, db)


_DEFAULT_REGISTRY = TaskQueueRegistry()


def get_task_queue_registry() -> TaskQueueRegistry:
    return _DEFAULT_REGISTRY
