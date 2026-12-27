import logging


def setup_logging(level=logging.INFO):
    """Configure logging once, from the entry point (main.py or the DAG).

    Modules never configure logging themselves; they only call
    logging.getLogger(__name__) and write messages.
    """
    logging.basicConfig(
        level=level,
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )
