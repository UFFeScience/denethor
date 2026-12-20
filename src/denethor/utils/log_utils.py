import re


# Filters and organizes log records by RequestId
# Each set represents a complete execution of the activity for a set of input files
def group_logs_by_request(logs: dict) -> dict:

    # Filtered logs
    logs_by_request = {}

    # Loop over the logs
    for log in logs:
        # Get the RequestId of the log
        request_id = get_request_id(log["message"])

        # If the RequestId is not None, add the log to the dictionary
        if request_id is not None:
            if request_id not in logs_by_request:
                logs_by_request[request_id] = []
            logs_by_request[request_id].append(log)

    return logs_by_request


def get_request_id(log_message):
    match = re.search("RequestId: (\\S+)", log_message)
    request_id = match.group(1) if match else None
    return request_id


# "<time> <request id> Task timed out after 900.14 seconds", written by AWS Lambda when the function times out
_TIMEOUT = re.compile(r"^\S+\s+([0-9a-fA-F-]{36})\s+(Task timed out after .*)$")
# "[ERROR]\t<time>\t<request id>\t<record>", from the handler that the Lambda runtime attaches to the root logger
_RUNTIME_ERROR = re.compile(r"^\[ERROR\]\t\S+\t([0-9a-fA-F-]{36})\t(.*)$", re.DOTALL)
# "[ERROR] <time> <record>", from the stream handler of the Denethor logger
_LOGGER_ERROR = re.compile(r"^\[ERROR\] \d{4}-\d{2}-\d{2}T\S+ (.*)$", re.DOTALL)


def error_messages_by_request(logs: list) -> dict:
    """The error lines of each activation, by request id: ``{request_id: [message, ...]}``.

    An activation of a log stream runs between its ``START RequestId`` and ``END RequestId`` lines, one at a time,
    so an error line with no request id belongs to the activation open in its stream. Error lines are the ones
    with the ``[ERROR]`` level (the Python runtime writes an unhandled exception as ``[ERROR] <type>: <message>``
    followed by the traceback; in the log of a VM the level is the ``logLevel`` of the event) and the timeout
    line of AWS Lambda. Only the first line of each message is kept, once per activation.
    """
    open_request = {}
    errors = {}

    def add(request_id, text):
        text = text.strip().splitlines()[0].strip() if text.strip() else ""
        if request_id and text and text not in errors.setdefault(request_id, []):
            errors[request_id].append(text)

    for log in logs:
        message = log.get("message", "")
        stream = log.get("logStreamName")
        stripped = message.strip()
        if stripped.startswith("START RequestId:"):
            open_request[stream] = get_request_id(stripped)
            continue
        if stripped.startswith("END RequestId:"):
            open_request.pop(stream, None)
            continue
        first_line = stripped.splitlines()[0] if stripped else ""
        timeout = _TIMEOUT.match(first_line)
        if timeout:
            add(timeout.group(1), timeout.group(2))
            continue
        runtime = _RUNTIME_ERROR.match(stripped)
        if runtime:
            add(runtime.group(1), runtime.group(2))
            continue
        logger = _LOGGER_ERROR.match(stripped)
        if logger:
            add(open_request.get(stream), logger.group(1))
        elif stripped.startswith("[ERROR]"):
            add(open_request.get(stream), stripped[len("[ERROR]"):])
        elif log.get("logLevel") == "ERROR":
            add(get_request_id(stripped) or open_request.get(stream), stripped)

    return errors
