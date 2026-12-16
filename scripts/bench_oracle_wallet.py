"""Genera el wallet del listener TCPS del Oracle 23 del banco (``docker-compose.bench-oracle-tls.yml``).

Solo para el banco local: claves y wallet van a ``build/bench_oracle_tls/`` (ignorado por git) y no protegen nada real.
Emite un certificado de servidor para Oracle con la CA de ``scripts/bench_tls_certs.py`` (``CN=localhost``,
``DNS:localhost`` e ``IP:127.0.0.1``: python-oracledb compara el host con el CN y los SAN de tipo DNS, no con los de IP)
y lo importa con ``orapki`` en un wallet con auto-login (``cwallet.sso``), el que necesita el listener.

La imagen ``gvenzl/oracle-free:23-slim-faststart`` no trae ``orapki`` y el listener no abre un wallet PEM
(``TNS-00566``): ``orapki`` se ejecuta en el equipo con Java (JDK 11 o posterior) y los jars de Oracle en Maven Central
(``com.oracle.database.security``), comprobados con su ``.sha1``::

    BASE=https://repo1.maven.org/maven2/com/oracle/database/security
    mkdir -p build/bench_oracle_tls/orapki && cd build/bench_oracle_tls/orapki
    curl -sSfLO $BASE/oraclepki/23.26.4.0.0/oraclepki-23.26.4.0.0.jar        # y su .sha1
    curl -sSfLO $BASE/osdt_core/21.24.0.0/osdt_core-21.24.0.0.jar            # y su .sha1
    curl -sSfLO $BASE/osdt_cert/21.24.0.0/osdt_cert-21.24.0.0.jar            # y su .sha1

Uso (las contraseñas del PKCS#12 y del wallet son aleatorias y no se guardan: el wallet abre con auto-login)::

    python scripts/bench_tls_certs.py
    python scripts/bench_oracle_wallet.py
    docker compose -f docker-compose.bench.yml -f docker-compose.bench-oracle-tls.yml up -d --wait --force-recreate oracle

Después, en los ``conn_params`` de Oracle: ``host="localhost"``, ``port=52484``, ``tls_mode="verify-full"`` y
``tls_ca="build/bench_tls/ca.pem"``.
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
import secrets
import shutil
import subprocess
import sys
import tempfile

from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


class BenchOracleWallet:
    """Certificado de servidor de Oracle firmado con la CA del banco y wallet con auto-login."""

    VALID_DAYS: int = 825
    JARS: tuple[str, ...] = ("oraclepki", "osdt_core", "osdt_cert")

    def __init__(self, tls_dir: Path, out_dir: Path, orapki_dir: Path, java: str) -> None:
        self.tls_dir = tls_dir
        self.out_dir = out_dir
        self.orapki_dir = orapki_dir
        self.java = java

    def _classpath(self) -> str:
        jars: list[str] = []
        for name in self.JARS:
            found = sorted(self.orapki_dir.glob(f"{name}*.jar"))
            if not found:
                raise SystemExit(f"Falta {name}*.jar en {self.orapki_dir} (ver el docstring del script)")
            jars.append(str(found[-1]))
        return ";".join(jars) if sys.platform == "win32" else ":".join(jars)

    def _server_certificate(self) -> tuple[rsa.RSAPrivateKey, x509.Certificate, x509.Certificate]:
        ca_path, ca_key_path = self.tls_dir / "ca.pem", self.tls_dir / "ca-key.pem"
        if not ca_path.exists() or not ca_key_path.exists():
            raise SystemExit(f"Falta la CA en {self.tls_dir}: ejecuta antes scripts/bench_tls_certs.py")
        ca_cert = x509.load_pem_x509_certificate(ca_path.read_bytes())
        ca_key = serialization.load_pem_private_key(ca_key_path.read_bytes(), None)
        if not isinstance(ca_key, rsa.RSAPrivateKey):
            raise SystemExit("La clave de la CA no es RSA")
        now = datetime.datetime.now(datetime.UTC)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=self.VALID_DAYS))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
                ),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256())
        )
        return key, cert, ca_cert

    def _orapki(self, classpath: str, *args: str) -> None:
        command = [self.java, "-cp", classpath, "oracle.security.pki.textui.OraclePKITextUI", *args]
        result = subprocess.run(command, capture_output=True, check=False)  # noqa: S603
        if result.returncode != 0:
            raise SystemExit(f"orapki {args[0]} {args[1]} falló (código {result.returncode})")

    def generate(self) -> Path:
        """Escribe el certificado de Oracle y el wallet en ``out_dir``; devuelve la carpeta del wallet."""
        classpath = self._classpath()
        key, cert, ca_cert = self._server_certificate()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / "oracle-server-cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        wallet = self.out_dir / "wallet"
        shutil.rmtree(wallet, ignore_errors=True)
        wallet_password = f"W{secrets.token_urlsafe(18)}1a"
        p12_password = f"P{secrets.token_urlsafe(18)}1a"
        p12 = pkcs12.serialize_key_and_certificates(
            b"server", key, cert, [ca_cert], serialization.BestAvailableEncryption(p12_password.encode())
        )
        with tempfile.TemporaryDirectory() as tmp:
            p12_path = Path(tmp) / "server.p12"
            p12_path.write_bytes(p12)
            self._orapki(classpath, "wallet", "create", "-wallet", str(wallet), "-pwd", wallet_password, "-auto_login")
            self._orapki(
                classpath,
                "wallet",
                "import_pkcs12",
                "-wallet",
                str(wallet),
                "-pwd",
                wallet_password,
                "-pkcs12file",
                str(p12_path),
                "-pkcs12pwd",
                p12_password,
            )
        for lock in wallet.glob("*.lck"):
            lock.unlink()
        return wallet


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tls-dir", type=Path, default=root / "build" / "bench_tls", help="CA de bench_tls_certs.py")
    parser.add_argument("--out", type=Path, default=root / "build" / "bench_oracle_tls", help="Directorio de salida")
    parser.add_argument("--orapki-dir", type=Path, default=None, help="Jars de orapki (por defecto <out>/orapki)")
    parser.add_argument("--java", default="java", help="Ejecutable de Java")
    args = parser.parse_args()
    orapki_dir = args.orapki_dir or args.out / "orapki"
    wallet = BenchOracleWallet(args.tls_dir, args.out, orapki_dir, args.java).generate()
    for path in sorted(wallet.iterdir()):
        print(path)


if __name__ == "__main__":
    main()
