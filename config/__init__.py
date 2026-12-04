from decouple import config

db_engine = config("DB_ENGINE", default="mysql")
if db_engine == "mysql":
    try:
        import pymysql
        pymysql.version_info = (2, 2, 1, "final", 0)
        pymysql.install_as_MySQLdb()
    except ImportError:
        pass
