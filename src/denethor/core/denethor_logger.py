import os, sys, logging, time


def get_logger(
    execution_tag: str, provider: str, activity: str, env_properties: dict
) -> logging.Logger:

    if not execution_tag or not provider or not activity:
        raise ValueError(
            f"Invalid parameters for get_logger function: execution_tag={execution_tag}, provider={provider}, activity={activity}"
        )

    logger = logging.getLogger(provider + "_" + execution_tag + "_" + activity)

    if not logger.handlers:
        logger.setLevel(logging.DEBUG)

        # Log format
        # formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

        # Custom formatter, with the time in ISO 8601 and in UTC (the "Z"), whatever the time zone of the machine
        formatter = logging.Formatter(
            "[%(levelname)s] %(asctime)s.%(msecs)03dZ %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        formatter.converter = time.gmtime

        log_output_type = env_properties.get(provider).get("log.output_type")

        # The log goes to a file and/or to standard output

        if "file" in log_output_type:
            log_path = env_properties.get("denethor").get("log.path")
            log_file = env_properties.get("denethor").get("log.file")
            log_file_path = os.path.join(log_path, log_file)

            log_file_path = (
                log_file_path.replace("[provider_tag]", provider)
                .replace("[execution_tag]", execution_tag)
                .replace("[activity_name]", activity)
            )
            file_handler = logging.FileHandler(log_file_path)
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)

        if "stdout" in log_output_type:
            # On AWS, the logs go to standard output
            stream_handler = logging.StreamHandler(sys.stdout)
            stream_handler.setFormatter(formatter)
            logger.addHandler(stream_handler)

    return logger


def get_simple_logger(file_name: str, file_path: str) -> tuple[logging.Logger, str]:
    """
    Create a simple logger that writes messages to a file (writing to standard output is commented out).
    """
    logger = logging.getLogger(file_name)
    logger.setLevel(logging.DEBUG)

    # Log format, with the time in UTC (the "Z")
    formatter = logging.Formatter(
        "[%(levelname)s] %(asctime)s.%(msecs)03dZ %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    formatter.converter = time.gmtime

    # Log file
    log_file_path = os.path.join(file_path, file_name)
    file_handler = logging.FileHandler(log_file_path)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Standard output
    # stream_handler = logging.StreamHandler(sys.stdout)
    # stream_handler.setFormatter(formatter)
    # logger.addHandler(stream_handler)

    return logger, log_file_path
