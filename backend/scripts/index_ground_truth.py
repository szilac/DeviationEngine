#!/usr/bin/env python3
"""
CLI script to bring the ground truth index up to date.

The same rebuild as Settings > Rebuild index: it indexes new and changed source files, deletes
the chunks of removed ones, and records each finished file in the index manifest, so an
interrupted run resumes where it stopped. Progress is printed as it goes.

Usage:
    python scripts/index_ground_truth.py [--force] [--debug]

Options:
    --force     Start over: clear the index and embed every file again
    --debug     Enable debug logging
"""

import asyncio
import sys
import os
import argparse
import logging
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.paths import GROUND_TRUTH_DIR
from app.services import rag_index
from app.services.vector_store_service import get_vector_store_service
from dotenv import load_dotenv


def setup_logging(debug: bool = False):
    """Configure logging."""
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )


async def main(force: bool = False, debug: bool = False):
    """
    Main indexing function.

    Args:
        force: Force re-indexing
        debug: Enable debug mode
    """
    setup_logging(debug)
    logger = logging.getLogger(__name__)

    # Load environment variables
    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        logger.info(f"Loaded .env from {env_path}")
    else:
        logger.warning(f"No .env file found at {env_path}")

    # Check for required API key
    if not os.getenv("GEMINI_API_KEY"):
        logger.error("GEMINI_API_KEY not set in environment")
        logger.error("Please create a .env file with your GEMINI_API_KEY")
        return 1

    # Check if vector store is enabled
    if os.getenv("VECTOR_STORE_ENABLED", "true").lower() != "true":
        logger.error("Vector store is disabled (VECTOR_STORE_ENABLED=false)")
        logger.error("Set VECTOR_STORE_ENABLED=true in .env to continue")
        return 1

    logger.info("=" * 80)
    logger.info("Ground Truth Indexing Script")
    logger.info("=" * 80)
    logger.info(f"Force re-index: {force}")
    logger.info(f"Debug mode: {debug}")
    logger.info("")

    try:
        # Get vector store service
        vector_service = get_vector_store_service()

        if not vector_service.enabled:
            logger.error("Vector store service failed to initialize")
            return 1

        logger.info(f"Vector store initialized:")
        logger.info(f"  - Model: {vector_service.embedding_model_name}")
        logger.info(f"  - Dimensions: {vector_service.embedding_dimensions}")
        logger.info(f"  - Persistence: {vector_service.persist_directory}")
        logger.info("")

        # Path to ground truth data
        ground_truth_dir = GROUND_TRUTH_DIR

        if not ground_truth_dir.exists():
            logger.error(f"Ground truth directory not found: {ground_truth_dir}")
            return 1

        # Count markdown files
        md_files = list(ground_truth_dir.glob("*.md"))
        logger.info(f"Found {len(md_files)} markdown files in {ground_truth_dir}")
        logger.info("")

        if not md_files:
            logger.warning("No markdown files to index")
            return 0

        def show_progress(done: int, total: int, current):
            if current:
                logger.info(f"[{done + 1}/{total}] Indexing {current}")

        try:
            result = await rag_index.run_rebuild(
                vector_service, force=force, ground_truth_dir=ground_truth_dir, on_progress=show_progress
            )
        except rag_index.RebuildInProgress:
            logger.error("A rebuild is already running")
            return 1

        logger.info("")
        logger.info("=" * 80)
        logger.info("Indexing Complete")
        logger.info("=" * 80)
        logger.info(f"Files indexed: {result.files_indexed}")
        logger.info(f"Files removed: {result.files_removed}")
        logger.info(f"Chunks indexed: {result.chunks_indexed}")
        logger.info(f"Index state: {rag_index.check_freshness(ground_truth_dir).state}")

        if result.error:
            logger.error(f"Stopped: {result.error}")
            logger.error("Finished files are kept; run the script again to resume.")
            return 1
        logger.info("No errors encountered ✓")

        logger.info("")
        logger.info("=" * 80)
        logger.info("✓ Ground truth indexing completed successfully")
        logger.info("=" * 80)

        return 0

    except Exception as e:
        logger.exception(f"Fatal error during indexing: {e}")
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Index ground truth historical data into vector store"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-indexing even if files already indexed"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )

    args = parser.parse_args()

    exit_code = asyncio.run(main(force=args.force, debug=args.debug))
    sys.exit(exit_code)
