from urllib.parse import urlparse

from TM1py import RestService

from .oauth import DEFAULT_REDIRECT_URI, PawOAuthSession
from .utils.config import read_config_file_section


class ExtendedRestService(RestService):
    def __init__(self, **kwargs):
        """Create an instance of RESTService

        Supported kwargs arguments:

        - **address** (str): Address of the TM1 instance.
        - **port** (int): HTTPPortNumber as specified in the tm1s.cfg.
        - **ssl** (bool): Use SSL as specified in the tm1s.cfg.
        - **instance** (str): Planning Analytics Engine (v12) instance name.
        - **database** (str): Planning Analytics Engine (v12) database name.
        - **base_url** (str): Base URL.
        - **auth_url** (str): Auth URL for Planning Analytics Engine (v12).
        - **user** (str): Name of the user.
        - **password** (str): Password of the user.
        - **decode_b64** (bool): Whether password argument is b64 encoded.
        - **namespace** (str): Optional CAM namespace.
        - **cam_passport** (str): The CAM passport.
        - **session_id** (str): TM1SessionId, e.g. q7O6e1w49AixeuLVxJ1GZg.
        - **access_token** (str|callable): Bearer token. A string is sent to start the session and dropped once the server returns a session cookie; if it returns none (e.g. Planning Analytics Workspace's /api/v1/tm1/<database>), the string is sent with every request, until it expires. A zero-argument callable returning the token is called on every request instead, so a token provider (e.g. an OAuth client) can refresh the token mid-session. TM1Service.save_to_file pickles the service, so it fails if the callable cannot be pickled (e.g. a lambda, a nested function or an object holding a threading.Lock).
        - **application_client_id** (str): Planning Analytics Engine (v12) named application client ID created via manage service.
        - **application_client_secret** (str): Planning Analytics Engine (v12) named application secret created via manage service.
        - **api_key** (str): Planning Analytics Engine (v12) API Key from https://cloud.ibm.com/iam/apikeys.
        - **iam_url** (str): Planning Analytics Engine (v12) IBM Cloud IAM URL. Default: "https://iam.cloud.ibm.com".
        - **pa_url** (str): Planning Analytics Engine (v12) PA URL, e.g., "https://us-east-2.aws.planninganalytics.ibm.com".
        - **cpd_url** (str): Cloud Pack for Data URL (aka ZEN) CPD URL, e.g., "https://cpd-zen.apps.cp4dpa-test11.cp.fyre.ibm.com".
        - **tenant** (str): Planning Analytics Engine (v12) Tenant, e.g., YC4B2M1AG2Y6.
        - **session_context** (str): Name of the Application. Controls "Context" column in Arc / TM1top. If None, uses default: TM1py.
        - **verify** (str|bool): Path to .cer file or 'True' / True / 'False' / False (if no SSL verification is required).
        - **logging** (bool): Switch on/off verbose HTTP logging into sys.stdout.
        - **timeout** (float): Number of seconds that the client will wait to receive the first byte.
        - **cancel_at_timeout** (bool): Abort operation in TM1 when timeout is reached.
        - **async_requests_mode** (bool): Changes internal REST execution mode to avoid 60s timeout on IBM cloud.
        - **connection_pool_size** (int): Maximum number of connections to save in the pool (default: 10). In a multi-threaded environment, set higher.
        - **pool_connections** (int): Number of connection pools to cache (default: 1 for a single TM1 instance).
        - **integrated_login** (bool): True for IntegratedSecurityMode3.
        - **integrated_login_domain** (str): NT Domain name. Default: '.' for local account.
        - **integrated_login_service** (str): Kerberos Service type for remote Service Principal Name. Default: 'HTTP'.
        - **integrated_login_host** (str): Host name for Service Principal Name. Default: Extracted from request URI.
        - **integrated_login_delegate** (bool): Indicates that the user's credentials are to be delegated to the server. Default: False.
        - **impersonate** (str): Name of user to impersonate.
        - **re_connect_on_session_timeout** (bool): Attempt to reconnect once if session is timed out.
        - **re_connect_on_remote_disconnect** (bool): Attempt to reconnect once if connection is aborted by remote end.
        - **remote_disconnect_max_retries** (int): Maximum number of retry attempts after remote disconnect (default: 5).
        - **remote_disconnect_retry_delay** (float): Initial delay in seconds before first retry attempt (default: 1).
        - **remote_disconnect_max_delay** (float): Maximum delay cap in seconds between retry attempts (default: 30).
        - **remote_disconnect_backoff_factor** (float): Multiplier for exponential backoff between retry attempts (default: 2).
        - **async_polling_initial_delay** (float): Initial polling delay in seconds for async operations (default: 0.1).
        - **async_polling_max_delay** (float): Maximum polling delay cap in seconds for async operations (default: 1.0).
        - **async_polling_backoff_factor** (float): Multiplier for exponential backoff in async polling (default: 2).
        - **proxies** (dict): Dictionary with proxies, e.g. {'http': 'http://proxy.example.com:8080', 'https': 'http://secureproxy.example.com:8090'}.
        - **ssl_context**: User-defined SSL context.
        - **cert** (str|tuple): (Optional) If string, path to SSL client cert file (.pem). If tuple, ('cert', 'key') pair.
        - **compress_request_body** (bool): Gzip-compress request bodies at the transport seam. Opt-in. Default: False.
        - **gzip_min_bytes** (int): Minimum (encoded) request body size in bytes to compress. Default: 1024.
        - **gzip_compress_level** (int): Gzip compression level, 1 (fastest) to 9 (smallest). Default: 6.
        - **use_paw_oauth** (bool|str|TokenCache): Sign in to Planning Analytics Workspace through the browser (OAuth with PKCE) and connect via PAW's API route given in base_url. True or 'in_memory' keeps the refresh token for this process only; 'keyring' keeps it in the OS credential store (needs the optional keyring package), so later runs sign in silently; a TokenCache instance uses that store. Default: False.
        - **paw_client_id** (str): PAW OAuth client ID. Required with use_paw_oauth. Not the same as application_client_id, which is a TM1 12 engine application client.
        - **paw_client_secret** (str): PAW OAuth client secret, or omit for a public client.
        - **paw_redirect_uri** (str): Loopback redirect URI registered on the PAW OAuth client. Default: "http://127.0.0.1:8000/oauth/paw/callback".

        :param kwargs: See description above for all supported arguments
        """
        # store kwargs for future use e.g. re_connect on 401 session timeout
        self._kwargs = kwargs

        if config := self._kwargs.get('config_file'):
            self._kwargs.update(read_config_file_section(config, self._kwargs.get('config_section')))

        # opt-in interactive PAW sign-in: supplies access_token before the auth mode is determined
        self._paw_oauth = self._setup_paw_oauth()

        super().__init__(**self._kwargs)


    def _setup_paw_oauth(self):
        """Sign in to PAW through the browser when ``use_paw_oauth`` is set.

        Derives the OAuth endpoints from ``base_url``, runs ``PawOAuthSession.login()``
        (silent if a cached refresh token still works), and supplies the session's
        ``access_token`` callable as ``access_token``, so the usual ACCESS_TOKEN mode and
        reconnect handling apply. Returns None when ``use_paw_oauth`` is off.
        """
        cache = self._paw_oauth_cache(self._kwargs.get("use_paw_oauth"))
        if cache is None:
            return None
        if self._kwargs.get("access_token"):
            raise ValueError("'use_paw_oauth' and 'access_token' cannot be combined")
        if not self._kwargs.get("base_url"):
            raise ValueError("'use_paw_oauth' requires 'base_url', e.g. 'https://<paw-host>/api/v1/tm1/<database>'")
        if not self._kwargs.get("paw_client_id"):
            raise ValueError("'use_paw_oauth' requires 'paw_client_id'")


        oauth = PawOAuthSession.from_base_url(
            self._kwargs["base_url"],
            client_id=self._kwargs["paw_client_id"],
            client_secret=self._kwargs.get("paw_client_secret"),
            redirect_uri=self._kwargs.get("paw_redirect_uri") or DEFAULT_REDIRECT_URI,
            cache=cache,
        )
        oauth.login()
        self._kwargs["access_token"] = oauth.access_token
        return oauth

    @staticmethod
    def _paw_oauth_cache(use_paw_oauth):
        """Map ``use_paw_oauth`` to a PawOAuthSession cache, or None when it is off.

        Accepts booleans and their config.ini spellings (True means "in_memory"), the cache
        names "in_memory" and "keyring", or a TokenCache instance.
        """
        if use_paw_oauth is None or use_paw_oauth is False:
            return None
        if use_paw_oauth is True:
            return "in_memory"
        if isinstance(use_paw_oauth, str):
            value = use_paw_oauth.replace(" ", "").lower()
            if value in ("", "false"):
                return None
            if value == "true":
                return "in_memory"
            if value in ("in_memory", "keyring"):
                return value
            raise ValueError(f"'use_paw_oauth' must be True, False, 'in_memory', 'keyring' or a TokenCache, not {use_paw_oauth!r}")
        return use_paw_oauth