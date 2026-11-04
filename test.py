from paw_tm1_service import *

with PawTM1ServiceWithErrors(config_file='config.ini', config_section='cubewise_v11', logging=False) as tm1:
    print(tm1.server.get_server_name())