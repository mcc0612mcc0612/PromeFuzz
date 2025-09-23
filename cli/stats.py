"""
Show statistics of a generation.
"""

import click
from pathlib import Path
from loguru import logger
import sys

from src.stats.statistics import StatsReport
from src.preprocessor.api import APICollection
from src.generator.worker import GenerationState
from src.utils import setup_default_config
from src import vars as global_vars


@click.command(help="Show statistics of a generation.")
@click.option(
    "-L",
    "--library",
    "library_name",
    default=None,
    help="The name of the library for statistics. You should have it configured in the libraries.toml. \
If the libraries.toml contains only one library, you can omit this option.",
    show_default=True,
)
@click.option(
    "-O",
    "--output",
    "output_path",
    default=None,
    help="The path to save the statistics report. If not specified, \
the statistics will be saved to the configured output path of the library.",
    type=click.Path(exists=False, dir_okay=True, path_type=Path),
)
@click.option(
    "--use-custom-api",
    "use_custom_api",
    is_flag=True,
    help="Filter statistics to show only custom APIs used during generation.",
)
def stats(
    library_name: str | None,
    output_path: Path | None,
    use_custom_api: bool,
):
    """
    PromeFuzz Stats CLI
    """
    # setup the default configuration
    setup_default_config(library_name)

    # set save file
    lib_output_path = Path(global_vars.library_config["output_path"])
    filename_suffix = "_custom" if use_custom_api else ""
    if output_path is None:
        save_file = lib_output_path / f"statistics_for_{global_vars.library_name}{filename_suffix}.xlsx"
    else:
        save_file = output_path / f"statistics_for_{global_vars.library_name}{filename_suffix}.xlsx"
    save_file.parent.mkdir(parents=True, exist_ok=True)

    # load api collection
    try:
        if use_custom_api:
            # Load both custom and full API collections for custom API mode
            custom_pkl = lib_output_path / "preprocessor" / "custom_api.pkl"
            if not custom_pkl.exists():
                logger.critical(f"Custom API file not found: {custom_pkl}. Please run generation with --use-custom-api first.")
                sys.exit(1)

            target_api_collection = APICollection.load(custom_pkl)
            full_api_collection = APICollection.load(lib_output_path / "preprocessor" / "api.pkl")
            logger.info(f"Loaded {target_api_collection.count} custom APIs and {full_api_collection.count} total APIs")
        else:
            # Normal mode: use full API collection
            target_api_collection = APICollection.load(lib_output_path / "preprocessor" / "api.pkl")
            full_api_collection = None

    except Exception as e:
        logger.critical(f"Failed to load the API collection: {e}")
        sys.exit(1)

    # load the generation state
    if not (state_path := lib_output_path / "generator" / "state.pkl").is_file():
        logger.critical(
            f"The generation state file is not found in {state_path}, please run the generator first."
        )
        sys.exit(1)
    state = GenerationState.load(state_path)

    # synthesize the report
    report = StatsReport(state, target_api_collection, lib_output_path / "fuzz_driver")

    # save the report
    report.save_report(save_file)
    logger.success(f"Statistics report saved to {save_file}")
