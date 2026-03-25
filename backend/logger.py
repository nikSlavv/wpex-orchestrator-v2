import logging
import sys
from pythonjsonlogger import jsonlogger

def setup_logging():
    """Configures structured JSON logging for the entire application."""
    logger = logging.getLogger()
    
    # Remove existing handlers to avoid duplicate logs or mixed formats
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)

    log_handler = logging.StreamHandler(sys.stdout)
    
    # Customize JSON format - useful for K8s logs (Fluentd/Loki/CloudWatch)
    formatter = jsonlogger.JsonFormatter(
        fmt='%(asctime)s %(levelname)s %(name)s %(message)s',
        json_ensure_ascii=False
    )
    
    log_handler.setFormatter(formatter)
    logger.addHandler(log_handler)
    logger.setLevel(logging.INFO)

    # Silence noisy loggers from libraries
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)

    logging.info("Structured JSON logging initialized")
