from contextlib import contextmanager
from pathlib import Path

from TM1py import TM1Service, Process
from TM1py.Exceptions import TM1pyWritePartialFailureException, TM1pyWriteFailureException

from .tm1_service import PawTM1Service


def read_process_error_log(tm1:TM1Service, err_file: str):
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


@contextmanager
def PawTM1ServiceWithErrors(error_log_limit: int | None = None, **kwargs):
    """Open a PawTM1Service; on a TM1 write failure, append the process error logs to the exception message.

    :param error_log_limit: Maximum lines to include from each error log, or None for all.

    Supported kwargs arguments:

    - **address** (str): Address of the TM1 instance.
    - **port** (int): HTTPPortNumber as specified in the tm1s.cfg.
    - **ssl** (bool): Whether to use SSL, as specified in the tm1s.cfg.
    - **instance** (str): Planning Analytics engine (v12) instance name.
    - **database** (str): Planning Analytics engine (v12) database name.
    - **base_url** (str): Base URL for the REST API.
    - **auth_url** (str): Authentication URL for Planning Analytics engine (v12).
    - **user** (str): Name of the user.
    - **password** (str): Password of the user.
    - **decode_b64** (bool): Whether the password argument is Base64 encoded.
    - **namespace** (str): Optional CAM namespace.
    - **cam_passport** (str): The CAM passport.
    - **session_id** (str): TM1SessionId, e.g., "q7O6e1w49AixeuLVxJ1GZg".
    - **access_token** (str|callable): Bearer token, or a zero-argument callable returning one, called on every request.
    - **application_client_id** (str): Planning Analytics engine (v12) named application client ID.
    - **application_client_secret** (str): Planning Analytics engine (v12) named application secret.
    - **api_key** (str): Planning Analytics engine (v12) API Key.
    - **iam_url** (str): IBM Cloud IAM URL. Default: "https://iam.cloud.ibm.com".
    - **pa_url** (str): Planning Analytics engine (v12) PA URL.
    - **cpd_url** (str): Cloud Pak for Data URL (aka ZEN).
    - **tenant** (str): Planning Analytics engine (v12) tenant.
    - **session_context** (str): Name of the application. Controls "Context" column in Arc/TM1top.
    - **verify** (bool or str): Path to .cer file or boolean for SSL verification.
    - **logging** (bool): Enable or disable verbose HTTP logging.
    - **timeout** (float): Number of seconds to wait for a response.
    - **cancel_at_timeout** (bool): Abort operation in TM1 when timeout is reached.
    - **async_requests_mode** (bool): Enable asynchronous request mode.
    - **connection_pool_size** (int): Maximum number of connections in the pool.
    - **pool_connections** (int): Number of connection pools to cache.
    - **integrated_login** (bool): True for IntegratedSecurityMode3.
    - **integrated_login_domain** (str): NT Domain name.
    - **integrated_login_service** (str): Kerberos Service type for remote Service Principal Name.
    - **integrated_login_host** (str): Host name for Service Principal Name.
    - **integrated_login_delegate** (bool): Delegate user credentials to the server.
    - **impersonate** (str): Name of the user to impersonate.
    - **re_connect_on_session_timeout** (bool): Attempt to reconnect once if session is timed out.
    - **re_connect_on_remote_disconnect** (bool): Attempt to reconnect once if connection is aborted by remote end.
    - **remote_disconnect_max_retries** (int): Maximum number of retry attempts after remote disconnect (default: 5).
    - **remote_disconnect_retry_delay** (float): Initial delay in seconds before first retry attempt (default: 1).
    - **remote_disconnect_max_delay** (float): Maximum delay cap in seconds between retry attempts (default: 30).
    - **remote_disconnect_backoff_factor** (float): Multiplier for exponential backoff between retry attempts (default: 2).
    - **async_polling_initial_delay** (float): Initial polling delay in seconds for async operations (default: 0.1).
    - **async_polling_max_delay** (float): Maximum polling delay cap in seconds for async operations (default: 1.0).
    - **async_polling_backoff_factor** (float): Multiplier for exponential backoff in async polling (default: 2).
    - **proxies** (dict): Dictionary of proxies, e.g., {'http': 'http://proxy.example.com:8080'}.
    - **ssl_context**: User-defined SSL context.
    - **cert** (str or tuple): Path to SSL client cert file or ('cert', 'key') pair.
    - **compress_request_body** (bool): Gzip-compress request bodies at the transport seam. Opt-in. Default: False.
    - **gzip_min_bytes** (int): Minimum (encoded) request body size in bytes to compress. Default: 1024.
    - **gzip_compress_level** (int): Gzip compression level, 1 (fastest) to 9 (smallest). Default: 6.
    - **use_paw_oauth** (bool|str|TokenCache): Sign in to Planning Analytics Workspace through the browser. True or 'in_memory', 'keyring', or a TokenCache. Default: False.
    - **paw_client_id** (str): PAW OAuth client ID. Required with use_paw_oauth.
    - **paw_client_secret** (str): PAW OAuth client secret, or omit for a public client.
    - **paw_redirect_uri** (str): Loopback redirect URI registered on the PAW OAuth client.

    :param kwargs: See description above for all supported arguments

    """
    with PawTM1Service(**kwargs) as tm1:
        try:
            yield tm1
        except (TM1pyWritePartialFailureException, TM1pyWriteFailureException) as e:
            files = getattr(e, "error_log_files", None) or []
            messages = [e.message,'\n']
            for err_file in files:
                try:
                    error_log_msg = read_process_error_log(tm1, err_file)
                    if error_log_limit is not None:
                        error_log_msg = '\n'.join(error_log_msg.splitlines()[:error_log_limit])
                    messages.extend((f'\n{err_file}:\n', error_log_msg))
                except Exception as read_err:
                    messages.append(f"<could not read {err_file}: {read_err}>")
            e.message = ''.join(messages)
            raise