import sys
from util_bbdd.connection.mariadb.connection_mariadb import MariaDBConnection
p = dict(host="127.0.0.1", port=int(sys.argv[1]), user="u", password="p", database="d", tls_mode=sys.argv[2])
try:
    c = MariaDBConnection.connect(p); cur = c.cursor(); cur.execute("SELECT 1"); print("cliente: consulta terminada")
except Exception as e: print("cliente:", type(e).__name__, str(e)[:120])
