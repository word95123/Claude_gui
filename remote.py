"""手機連線：HTTPS 憑證、一次性配對、裝置憑證。只處理資料與連線，能做哪些事由 server.py 的 RemoteHandler 決定。

全部存在 history/remote/ (git、打包、Docker 都已排除)。
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer

PORT = 4042
COOKIE = "cg_device"
PAIR_SECONDS, PAIR_TRIES = 300, 5
PAIR_CHARS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"     # 不含容易看錯的 0 O 1 I L
MAX_CONNECTIONS, MAX_STREAMS = 64, 6
CERT_DAYS = 397
PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


class RemoteError(Exception):
    pass


# ---------- 憑證 ----------
# 用 Windows 內建的 .NET 在記憶體產生，不寫入 Windows 憑證存放區，也不需要另外安裝程式。
# CA 只能簽「這台電腦的名稱」與私有 IP (name constraints)，就算私鑰外流也不能拿來冒充其他網站。
CERT_PS = r"""
$ErrorActionPreference = 'Stop'
$in = [Console]::In.ReadToEnd() | ConvertFrom-Json
$X = 'System.Security.Cryptography.X509Certificates'
$sha = [Security.Cryptography.HashAlgorithmName]::SHA256
$pad = [Security.Cryptography.RSASignaturePadding]::Pkcs1
function New-Request($dn, $rsa) { New-Object "$X.CertificateRequest" ([string]$dn), $rsa, $sha, $pad }
function Get-Bytes([string]$hex) { [byte[]](0..($hex.Length / 2 - 1) | ForEach-Object { [Convert]::ToByte($hex.Substring($_ * 2, 2), 16) }) }
$now = [DateTimeOffset]::UtcNow
$caRsa = New-Object Security.Cryptography.RSACng 2048
if ($in.ca) {
  $caRsa.FromXmlString($in.ca.key)
  $caPub = New-Object "$X.X509Certificate2" (,[Convert]::FromBase64String($in.ca.cert))
  $ca = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::CopyWithPrivateKey($caPub, $caRsa)
} else {
  $r = New-Request $in.ca_name $caRsa
  $r.CertificateExtensions.Add((New-Object "$X.X509BasicConstraintsExtension" $true, $true, 0, $true))
  $r.CertificateExtensions.Add((New-Object "$X.X509KeyUsageExtension" ([Security.Cryptography.X509Certificates.X509KeyUsageFlags]'KeyCertSign, CrlSign'), $true))
  $r.CertificateExtensions.Add((New-Object "$X.X509SubjectKeyIdentifierExtension" $r.PublicKey, $false))
  $r.CertificateExtensions.Add((New-Object "$X.X509Extension" '2.5.29.30', (Get-Bytes $in.constraints), $true))
  $ca = $r.CreateSelfSigned($now.AddDays(-1), $now.AddYears(5))
}
$ski = ($ca.Extensions | Where-Object { $_.Oid.Value -eq '2.5.29.14' }).SubjectKeyIdentifier
$rsa = New-Object Security.Cryptography.RSACng 2048
$r = New-Request 'CN=Claude GUI' $rsa
$r.CertificateExtensions.Add((New-Object "$X.X509BasicConstraintsExtension" $false, $false, 0, $true))
$r.CertificateExtensions.Add((New-Object "$X.X509KeyUsageExtension" ([Security.Cryptography.X509Certificates.X509KeyUsageFlags]'DigitalSignature, KeyEncipherment'), $true))
$eku = New-Object Security.Cryptography.OidCollection
[void]$eku.Add((New-Object Security.Cryptography.Oid '1.3.6.1.5.5.7.3.1'))
$r.CertificateExtensions.Add((New-Object "$X.X509EnhancedKeyUsageExtension" $eku, $false))
$r.CertificateExtensions.Add((New-Object "$X.X509SubjectKeyIdentifierExtension" $r.PublicKey, $false))
$r.CertificateExtensions.Add((New-Object "$X.X509Extension" '2.5.29.35', (Get-Bytes ('30168014' + $ski)), $false))
$san = New-Object "$X.SubjectAlternativeNameBuilder"
$san.AddIpAddress([Net.IPAddress]::Parse($in.ip))
foreach ($n in $in.names) { $san.AddDnsName($n) }
$r.CertificateExtensions.Add($san.Build())
$end = $now.AddDays($in.days); if ($end -gt $ca.NotAfter) { $end = [DateTimeOffset]$ca.NotAfter }
$cert = $r.Create($ca, $now.AddDays(-1), $end, (Get-Bytes $in.serial))
$p = $rsa.ExportParameters($true)
@{ ca = @{ cert = [Convert]::ToBase64String($ca.RawData); key = $caRsa.ToXmlString($true) }
   cert = [Convert]::ToBase64String($cert.RawData)
   key = @($p.Modulus, $p.Exponent, $p.D, $p.P, $p.Q, $p.DP, $p.DQ, $p.InverseQ | ForEach-Object { , $_ } | ForEach-Object { [Convert]::ToBase64String($_) })
} | ConvertTo-Json -Depth 4 -Compress
"""


def _der(tag, body):
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([128 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _der_int(raw):
    raw = raw.lstrip(b"\0") or b"\0"
    return _der(2, (b"\0" if raw[0] & 128 else b"") + raw)


def _pem(name, der):
    text = base64.b64encode(der).decode()
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (
        name, "\n".join(text[i:i + 64] for i in range(0, len(text), 64)), name)


def _constraints(names):
    trees = [_der(0x30, _der(0x82, n.encode("ascii"))) for n in names]
    trees += [_der(0x30, _der(0x87, n.network_address.packed + n.netmask.packed)) for n in PRIVATE]
    return _der(0x30, _der(0xA0, b"".join(trees)))


def host_names():
    name = socket.gethostname().lower()
    return [name, name + ".local"] if re.fullmatch(r"[a-z0-9-]{1,63}", name) else ["claude-gui.local"]


def is_private(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.version == 4 and any(a in n for n in PRIVATE)
    except ValueError:
        return False


def local_ips():
    """這台電腦的區網 IPv4，目前對外連線用的排第一個"""
    out = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))        # UDP connect 不會送出封包，只是查路由
        out.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        out += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [ip for ip in dict.fromkeys(out) if is_private(ip)]


def write_private(path, text):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def make_certificate(folder, ip):
    """確保 folder 裡有適用這個 IP 的伺服器憑證，回傳 PEM 路徑。CA 只產生一次，iPhone 不用重裝"""
    pem, info_file, ca_file = (os.path.join(folder, n) for n in ("server.pem", "server.json", "ca.json"))
    names = host_names()
    try:
        with open(info_file, encoding="utf-8") as f:
            info = json.load(f)
        if info["ip"] == ip and info["names"] == names and info["until"] - time.time() > 30 * 86400 and os.path.isfile(pem):
            return pem
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if os.name != "nt":
        raise RemoteError("目前只支援在 Windows 上產生手機連線用的憑證")
    ca = None
    try:
        with open(ca_file, encoding="utf-8") as f:
            ca = json.load(f)
        if ca.get("names") != names or ca.get("until", 0) - time.time() < 60 * 86400:
            ca = None                      # 改了電腦名稱或快到期：需要新的 CA，iPhone 要重裝一次
    except (OSError, ValueError, AttributeError):
        pass
    given = {"ca": ca and {"cert": ca["cert"], "key": ca["key"]}, "ca_name": "CN=Claude GUI Local CA %s" % secrets.token_hex(3),
             "constraints": _constraints(names).hex(), "ip": ip, "names": names, "days": CERT_DAYS - 2,
             "serial": "4a" + secrets.token_hex(15)}
    script = base64.b64encode(CERT_PS.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
                           input=json.dumps(given).encode("ascii"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=60, creationflags=0x08000000)
        out = json.loads(r.stdout.decode("utf-8", "replace"))
        key = _der(0x30, _der_int(b"\0") + b"".join(_der_int(base64.b64decode(v)) for v in out["key"]))
        cert = base64.b64decode(out["cert"])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        raise RemoteError("產生憑證失敗：%s" % e)
    os.makedirs(folder, exist_ok=True)
    now = time.time()
    if ca is None:
        write_private(ca_file, json.dumps(dict(out["ca"], names=names, until=now + 5 * 365 * 86400)))
    write_private(pem, _pem("RSA PRIVATE KEY", key) + _pem("CERTIFICATE", cert))
    write_private(info_file, json.dumps({"ip": ip, "names": names, "until": now + (CERT_DAYS - 2) * 86400}))
    return pem


# ---------- HTTPS 伺服器 ----------
class RemoteServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, pem):
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_cert_chain(pem)
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.allow_reuse_address = os.name != "nt"
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        # 握手在各自的執行緒做，慢或不講 TLS 的連線不會卡住其他人
        try:
            request.settimeout(10)
            request = self.tls.wrap_socket(request, server_side=True)
            request.settimeout(60)
        except (OSError, ValueError):
            self.shutdown_request(request)
            self.slots.release()
            return
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass                               # 連線中斷很常見，不要洗版


class Remote:
    """手機連線的狀態：開關、配對碼、已配對的裝置"""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.RLock()
        self.server = None
        self.ip = ""
        self.port = PORT
        self.pair = None                   # {"code", "until", "tries"}
        self.streams = {}                  # 裝置 id → 目前開著的 SSE 數量
        self.changed = lambda: None

    # ---- 開關 ----
    def start(self, handler, ip):
        with self.lock:
            if ip not in local_ips():
                raise RemoteError("這台電腦沒有這個區網 IP：%s" % ip)
            if self.server and self.ip == ip:
                return
            self.stop()
            pem = make_certificate(self.folder, ip)
            try:
                self.server = RemoteServer((ip, self.port), handler, pem)
            except OSError as e:
                raise RemoteError("無法使用 %s:%d (%s)" % (ip, self.port, e))
            self.ip, self.port = ip, self.server.server_address[1]
            threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        with self.lock:
            server, self.server, self.pair = self.server, None, None
        if server:
            server.shutdown()
            server.server_close()
            self.changed()

    @property
    def url(self):
        return "https://%s:%d/" % (self.ip, self.port)

    def ca(self):
        """CA 的公開憑證 (DER)；還沒產生過回傳 None"""
        try:
            with open(os.path.join(self.folder, "ca.json"), encoding="utf-8") as f:
                return base64.b64decode(json.load(f)["cert"])
        except (OSError, ValueError, KeyError):
            return None

    # ---- 裝置 ----
    def _file(self):
        return os.path.join(self.folder, "devices.json")

    def devices(self):
        with self.lock:
            try:
                with open(self._file(), encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, dict) else {}
            except FileNotFoundError:
                return {}
            except ValueError:
                return {}                  # 檔案損壞時全部視為未配對，不放行

    def _save(self, devices):
        os.makedirs(self.folder, exist_ok=True)
        write_private(self._file(), json.dumps(devices, ensure_ascii=False))

    def new_code(self):
        with self.lock:
            if not self.server:
                raise RemoteError("請先開啟手機連線")
            code = "".join(secrets.choice(PAIR_CHARS) for _ in range(8))
            self.pair = {"code": code, "until": time.time() + PAIR_SECONDS, "tries": PAIR_TRIES}
            return code

    def claim(self, code, name):
        """用配對碼換取裝置憑證；配對碼只能用一次"""
        code = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
        with self.lock:
            p = self.pair
            if not p or p["until"] < time.time():
                self.pair = None
                raise RemoteError("配對碼已失效，請在電腦上重新產生")
            if not hmac.compare_digest(p["code"], code):
                p["tries"] -= 1
                if p["tries"] <= 0:
                    self.pair = None
                raise RemoteError("配對碼不正確")
            self.pair = None
            did, secret = secrets.token_hex(6), secrets.token_urlsafe(32)
            devices = self.devices()
            devices[did] = {"name": name, "at": int(time.time() * 1000), "hash": hashlib.sha256(secret.encode()).hexdigest()}
            self._save(devices)
        self.changed()
        return did + "." + secret

    def check(self, credential):
        """憑證有效就回傳裝置 id"""
        did, _, secret = str(credential or "").partition(".")
        d = self.devices().get(did) if did and secret else None
        given = hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest()
        return did if d and hmac.compare_digest(str(d.get("hash")), given) else None

    def active(self, did):
        """裝置仍有效、連線仍開啟；SSE 每秒檢查一次，撤銷後立即斷線"""
        return bool(self.server) and did in self.devices()

    def revoke(self, did):
        with self.lock:
            devices = self.devices()
            if devices.pop(did, None) is None:
                return False
            self._save(devices)
        self.changed()
        return True

    def open_stream(self, did):
        with self.lock:
            if self.streams.get(did, 0) >= MAX_STREAMS:
                return False
            self.streams[did] = self.streams.get(did, 0) + 1
            return True

    def close_stream(self, did):
        with self.lock:
            self.streams[did] = max(0, self.streams.get(did, 0) - 1)

    def status(self):
        ca = self.ca()
        fp = hashlib.sha256(ca).hexdigest().upper() if ca else ""
        return {"supported": os.name == "nt", "on": bool(self.server), "ip": self.ip if self.server else "",
                "url": self.url if self.server else "", "ips": local_ips(),
                "fingerprint": " ".join(fp[i:i + 2] for i in range(0, len(fp), 2)),
                "devices": [{"id": k, "name": v.get("name") or "手機", "at": v.get("at")} for k, v in self.devices().items()]}
