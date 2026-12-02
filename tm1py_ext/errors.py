from pathlib import Path

from TM1py import TM1Service, Process
from TM1py.Exceptions import TM1pyWritePartialFailureException, TM1pyWriteFailureException

WRITE_FAILURES = (TM1pyWritePartialFailureException, TM1pyWriteFailureException)


def read_process_error_log(tm1: TM1Service, err_file: str):
    logs_dir = Path(tm1.server.get_active_configuration()['Administration']['DebugLog']['LoggingDirectory'])
    data_dir = Path(tm1.server.get_data_directory())
    file_name = tm1.server.suggest_unique_object_name()

    new_process = Process(
        name=tm1.server.suggest_unique_object_name(),
        datasource_type="ASCII",
        datasource_ascii_delimiter_char="~",
        datasource_ascii_delimiter_type="Character",
        datasource_ascii_quote_character="|",
        datasource_ascii_header_records=0,
        datasource_data_source_name_for_server=str(logs_dir/err_file),
        prolog_procedure="DatasourceASCIIQuoteCharacter = '';",
        data_procedure=f"ASCIIOUTPUT('{str(data_dir/file_name)}.blb',error_line);",
    )
    new_process.add_variable('error_line', 'String')

    try:
        tm1.files.update_or_create(file_name, b'')
        tm1.processes.execute_process_with_return(process=new_process)
        return tm1.files.get(file_name=file_name).decode('ascii')
    finally:
        tm1.files.delete(file_name=file_name)


def add_error_logs(tm1: TM1Service, error, error_log_limit: int | None = None):
    """Append the process error logs named by a TM1 write failure to its message.

    :param tm1: Signed-in service used to read the logs.
    :param error: A TM1pyWriteFailureException or TM1pyWritePartialFailureException; changed in place.
    :param error_log_limit: Maximum lines to include from each error log, or None for all.
    """
    files = getattr(error, "error_log_files", None) or []
    messages = [error.message, '\n']
    for err_file in files:
        try:
            error_log_msg = read_process_error_log(tm1, err_file)
            if error_log_limit is not None:
                error_log_msg = '\n'.join(error_log_msg.splitlines()[:error_log_limit])
            messages.extend((f'\n{err_file}:\n', error_log_msg))
        except Exception as read_err:
            messages.append(f"<could not read {err_file}: {read_err}>")
    error.message = ''.join(messages)
