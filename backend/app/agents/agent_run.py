"""Prompt execution and error reporting shared by agent modules."""

from collections.abc import Callable
from logging import Logger

from pydantic_ai import Agent

from app.exceptions import AIGenerationError


async def run_agent(agent: Agent, prompt: str | Callable[[], str], **run_options):
    """Run a prepared prompt or render it on demand, then unwrap the output."""
    if callable(prompt):
        prompt = prompt()
    return (await agent.run(prompt, **run_options)).output


def generation_error(
    logger: Logger,
    exc: Exception,
    log_message: str,
    message: str,
    *,
    log_extra: dict | None = None,
    error_details: dict | None = None,
) -> AIGenerationError:
    """Log a generation failure and preserve its original error details."""
    logger.error("%s: %s", log_message, exc, exc_info=True, extra=log_extra)
    return AIGenerationError(
        message,
        details={"error": str(exc), "error_type": type(exc).__name__, **(error_details or {})},
    )
