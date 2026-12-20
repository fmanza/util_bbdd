import sys
port, case, legit = int(sys.argv[1]), sys.argv[2], sys.argv[3]
try:
    if case == "pymysql":
        import pymysql
        c = pymysql.connect(host="127.0.0.1", port=port, user="u", password="p", database="d", local_infile=True, ssl_disabled=True)
        c.cursor().execute("SELECT 1")
    else:
        import mariadb
        c = mariadb.connect(host="127.0.0.1", port=port, user="u", password="p", database="d")
        c.cursor().execute(f"LOAD DATA LOCAL INFILE '{legit}' INTO TABLE t")
    print("cliente: terminado")
except Exception as e: print("cliente:", type(e).__name__, str(e)[:120])
