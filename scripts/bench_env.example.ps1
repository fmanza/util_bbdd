# URLs de los servidores del banco (docker-compose.bench.yml) para scripts/bench_bulk.py y los tests de integración.
#
#   $env:UTIL_BBDD_BENCH_PASSWORD = "..."        # la misma con la que se levantaron los contenedores
#   . scripts\bench_env.example.ps1
#
# Define UTIL_BBDD_BENCH_<MOTOR>_URL y UTIL_BBDD_TEST_<MOTOR>_URL apuntando solo a los contenedores del banco (127.0.0.1 y
# sus puertos, nunca los estándar). Respeta los puertos cambiados con UTIL_BBDD_BENCH_<MOTOR>_PORT. La contraseña no se
# guarda en este fichero; si lleva símbolos, codifícala para URL.

if (-not $env:UTIL_BBDD_BENCH_PASSWORD) {
    throw 'Define $env:UTIL_BBDD_BENCH_PASSWORD (la de docker-compose.bench.yml) antes de cargar este fichero'
}

function Get-BenchPort([string]$Name, [int]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if ($value) { return $value }
    return $Default
}

$benchPw = $env:UTIL_BBDD_BENCH_PASSWORD
$benchHost = '127.0.0.1'
$benchUrls = @{
    POSTGRESQL = "postgresql+psycopg://bench:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_POSTGRES_PORT' 55432)/bench"
    MYSQL      = "mysql+pymysql://bench:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_MYSQL_PORT' 53306)/bench"
    MARIADB    = "mariadb+pymysql://bench:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_MARIADB_PORT' 53307)/bench"
    # SQL Server con pyodbc: mssql+pyodbc://sa:<clave>@127.0.0.1:51433/bench?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes
    MSSQL      = "mssql+pymssql://sa:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_MSSQL_PORT' 51433)/bench"
    ORACLE     = "oracle+oracledb://bench:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_ORACLE_PORT' 51521)/?service_name=FREEPDB1"
}
foreach ($prefix in 'BENCH', 'TEST') {
    foreach ($engine in $benchUrls.Keys) {
        Set-Item -Path "env:UTIL_BBDD_${prefix}_${engine}_URL" -Value $benchUrls[$engine]
    }
}
# SYSTEM de Oracle (misma contraseña): solo para crear el usuario aislado del dorado de documentación (ZZ_GOLD_DOC)
$env:UTIL_BBDD_TEST_ORACLE_ADMIN_URL = "oracle+oracledb://system:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_ORACLE_PORT' 51521)/?service_name=FREEPDB1"
# Opcional: Oracle con MAX_STRING_SIZE=EXTENDED (docker-compose.bench-oracle-extended.yml), solo si está levantado.
$env:UTIL_BBDD_TEST_ORACLE_EXTENDED_URL = "oracle+oracledb://bench:${benchPw}@${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_ORACLE_EXT_PORT' 51523)/?service_name=FREEPDB1"
# Opcional: HSQLDB en red (docker-compose.bench-hsqldb.yml) y su jar de cliente; solo si el jar está descargado.
$hsqldbJar = Join-Path (Get-Location) 'build/bench_hsqldb/hsqldb-2.7.4.jar'
if (Test-Path $hsqldbJar) {
    if (-not $env:UTIL_BBDD_TEST_HSQLDB_JAR) { $env:UTIL_BBDD_TEST_HSQLDB_JAR = $hsqldbJar }
    $env:UTIL_BBDD_TEST_HSQLDB_SERVER_URL = "jdbc:hsqldb:hsql://${benchHost}:$(Get-BenchPort 'UTIL_BBDD_BENCH_HSQLDB_PORT' 59001)/bench"
}
Remove-Variable benchPw, benchHost, benchUrls, hsqldbJar
