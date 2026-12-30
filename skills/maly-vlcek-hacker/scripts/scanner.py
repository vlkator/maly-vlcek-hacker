"""Safe home-network checks. Standard library only, no root needed.

Safety rules, enforced here rather than left to the caller:
  * only private IPv4 addresses inside the directly connected subnet, never more than a /24
  * ping, empty UDP packets, TCP connect, SSDP discovery, one plain "GET /" and read-only UPnP queries only
  * no password guessing, no exploits, no configuration changes
  * nothing is sent to the internet, except local-name lookups if the system uses a public DNS server
"""
from __future__ import annotations

import errno
import http.client
import ipaddress
import json
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

HIGH, MEDIUM, LOW, INFO, NONE = "high", "medium", "low", "info", "none"
RANK = {HIGH: 4, MEDIUM: 3, LOW: 2, INFO: 1, NONE: 0}
PENALTY = {HIGH: 25, MEDIUM: 10, LOW: 4, INFO: 0, NONE: 0}
TIMEOUT = 0.8
_slots = threading.BoundedSemaphore(32)  # global cap on simultaneous connections


def T(cs, en):
    return {"cs": cs, "en": en}


class NetError(Exception):
    def __init__(self, cs, en):
        super().__init__(en)
        self.text = T(cs, en)


def clean(value, limit=48):
    """Names on the network are chosen by strangers: strip control characters and markup."""
    value = "".join(c if c.isprintable() and c not in "<>`|[]" else " " for c in str(value or ""))
    return " ".join(value.split())[:limit]


def run(cmd, timeout=20):
    env = dict(os.environ, LC_ALL="C")
    if os.name != "nt":  # apps started from the desktop often lack the folders with arp, route and ifconfig
        env["PATH"] = env.get("PATH", "") + ":/usr/sbin:/sbin:/usr/bin:/bin"
        cmd = [shutil.which(cmd[0], path=env["PATH"]) or cmd[0]] + cmd[1:]
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL, timeout=timeout, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.decode("utf-8", "replace")


# ---------------------------------------------------------------- local network

def parse_proc_route(text):
    for line in text.splitlines()[1:]:
        f = line.split()
        if len(f) > 3 and f[1] == "00000000" and int(f[3], 16) & 2:
            return str(ipaddress.IPv4Address(bytes.fromhex(f[2])[::-1]))
    return None


def parse_windows_route(text):
    routes = re.findall(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+\d+\.\d+\.\d+\.\d+\s+(\d+)",
                        text, re.M)
    return min(routes, key=lambda r: int(r[1]))[0] if routes else None


def parse_prefix(text, ip):
    """Prefix length for `ip` from `ip addr`, `ifconfig` or (localised) `ipconfig` output."""
    after = re.search(r"(?<![\d.])" + re.escape(ip) + r"(?![\d.])(.{0,200})", text, re.S)
    if not after:
        return None
    rest = after.group(1)
    m = re.match(r"/(\d+)", rest)
    if m:
        return int(m.group(1))
    m = re.match(r"\s+netmask 0x([0-9a-f]{8})", rest)
    if m:
        return bin(int(m.group(1), 16)).count("1")
    m = re.search(r"\b(255\.\d+\.\d+\.\d+)", rest)
    return ipaddress.IPv4Network("0.0.0.0/" + m.group(1)).prefixlen if m else None


def detect_network():
    system = platform.system()
    if system == "Linux":
        try:
            with open("/proc/net/route") as f:
                gateway = parse_proc_route(f.read())
        except OSError:
            gateway = None
        addresses = run(["ip", "-o", "-4", "addr"])
    elif system == "Darwin":
        m = re.search(r"gateway: (\d+\.\d+\.\d+\.\d+)", run(["route", "-n", "get", "default"]))
        gateway, addresses = (m.group(1) if m else None), run(["ifconfig"])
    else:
        gateway, addresses = parse_windows_route(run(["route", "print", "-4"])), run(["ipconfig"])
    if not gateway:
        raise NetError("Nenašel jsem router. Připoj se k domácí Wi-Fi a vypni VPN.",
                       "No router found. Join your home Wi-Fi and turn off any VPN.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((gateway, 9))
        ip = s.getsockname()[0]
    return ip, gateway, parse_prefix(addresses, ip) or 24


def make_subnet(ip, gateway, prefix):
    net = ipaddress.IPv4Network("%s/%d" % (ip, max(prefix, 24)), strict=False)
    home = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    direct = ipaddress.IPv4Network("%s/%d" % (ip, prefix), strict=False)
    gw = ipaddress.ip_address(gateway)
    if gw not in direct or not any(gw in n and ipaddress.ip_address(ip) in n for n in home):
        raise NetError("Tohle nevypadá jako domácí síť (veřejná adresa nebo VPN). Z bezpečnostních důvodů končím.",
                       "This does not look like a home network (public address or VPN). Stopping for safety.")
    return net


def is_wsl():
    return "microsoft" in platform.release().lower()


# ---------------------------------------------------------------- Wi-Fi

def classify_wifi(raw):
    """Map an OS security label to open / wep / wpa1 / wpa2 / wpa3, or None if unclear."""
    s = raw.lower().replace("spairport_security_mode_", "")
    if "wep" in s:
        return "wep"
    if s.strip() in ("none", "open", "--", "otevřené", "otevřeno"):
        return "open"
    mixed_mac = "mixed" in s and "wpa3" not in s
    if mixed_mac or "tkip" in s or re.search(r"wpa(1|_|-|\s|$)", s):
        return "wpa1"
    if "wpa3" in s:  # includes the WPA2/WPA3 transition mode
        return "wpa3"
    return "wpa2" if "wpa2" in s or "802.11i" in s else None


def parse_nmcli(text):
    for line in text.splitlines():
        active, _, rest = line.partition(":")
        if active == "yes":
            security, _, ssid = rest.partition(":")
            return clean(ssid.replace("\\:", ":")), security or "open"
    return None, None


def parse_netsh(text):
    ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", text, re.M)
    if not ssid:
        return None, None
    m = re.search(r":\s*((?:WPA|WEP)\S*|Open|Otev\S+)\s*$", text, re.M | re.I)
    label = m.group(1) if m else ""
    if label.lower().startswith("otev"):
        label = "open"
    if label.lower() == "open" and re.search(r":\s*WEP\s*$", text, re.M | re.I):
        label = "wep"
    return clean(ssid.group(1)), label + (" tkip" if re.search(r":\s*TKIP\s*$", text, re.M) else "")


def parse_airport(text):
    try:
        for item in json.loads(text)["SPAirPortDataType"]:
            for iface in item.get("spairport_airport_interfaces", []):
                cur = iface.get("spairport_current_network_information")
                if cur:
                    name = clean(cur.get("_name"))
                    return "" if name == "redacted" else name, cur.get("spairport_security_mode", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None, None


def read_wifi():
    system = platform.system()
    if system == "Linux":
        return parse_nmcli(run(["nmcli", "-t", "-f", "ACTIVE,SECURITY,SSID", "dev", "wifi"]))
    if system == "Darwin":
        return parse_airport(run(["system_profiler", "SPAirPortDataType", "-json"], 40))
    return parse_netsh(run(["netsh", "wlan", "show", "interfaces"]))


# ---------------------------------------------------------------- probes

UNREACHABLE = {errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EHOSTDOWN, errno.EACCES, errno.EPERM, 10065, 10051, 10013}
STATE = {"open": T("SYN-ACK: otevřeno", "SYN-ACK: open"), "closed": T("RST: odmítnuto, zavřeno", "RST: refused, closed"),
         "silent": T("bez odpovědi", "no answer"),
         "unreachable": T("systém spojení nepustil ven", "the system did not let the connection out")}


def port_state(ip, port):
    """open / closed (refused) / silent (timeout) / unreachable (never left, e.g. macOS denies Local Network access)"""
    with _slots:
        try:
            with socket.create_connection((ip, port), TIMEOUT):
                return "open"
        except ConnectionRefusedError:
            return "closed"
        except OSError as e:
            return "unreachable" if e.errno in UNREACHABLE else "silent"


FIND_PORTS = (80, 62078, 445)  # web, iPhone, computers: enough to notice who is there


def ping_all(hosts, wait=1.2):
    """One ping to every address through an unprivileged socket; empty where the system does not offer it."""
    head = struct.pack("!BBHHH", 8, 0, 0, 0x5742, 1)
    total = sum(struct.unpack("!4H", head))
    head = struct.pack("!BBHHH", 8, 0, ~((total & 0xffff) + (total >> 16)) & 0xffff, 0x5742, 1)
    asked, found = set(hosts), set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as s:
            for host in hosts:
                try:
                    s.sendto(head, (host, 0))
                except OSError:
                    pass
                time.sleep(0.002)
            end = time.time() + wait
            while time.time() < end:
                s.settimeout(max(0.01, end - time.time()))
                data, sender = s.recvfrom(1024)
                body = data[(data[0] & 15) * 4:] if data and data[0] >> 4 == 4 else data  # macOS keeps the IP header
                if body and body[0] == 0 and sender[0] in asked:
                    found.add(sender[0])
    except OSError:
        pass
    return found


def http_request(ip, port, method="GET", path="/", body=None, headers=None):
    """One request straight to `ip`: no proxy, no redirects, at most 200 kB read."""
    conn = http.client.HTTPConnection(ip, port, timeout=3)
    try:
        conn.request(method, path, body, headers or {})
        r = conn.getresponse()
        return r.status, r.getheader("Location") or "", r.read(200_000).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        conn.close()


def parse_arp(text, subnet):
    found = {}
    for line in text.splitlines():
        ip = re.search(r"\d+\.\d+\.\d+\.\d+", line)
        mac = re.search(r"\b[0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5}\b", line)
        if not ip or not mac:
            continue
        octets = [int(x, 16) for x in re.split("[:-]", mac.group())]
        try:
            addr = ipaddress.ip_address(ip.group())
        except ValueError:
            continue
        if addr in subnet and addr != subnet.broadcast_address and any(octets) and not octets[0] & 1:
            found[str(addr)] = ":".join("%02x" % o for o in octets)
    return found


# ---------------------------------------------------------------- what the results mean

_OLD_FIX = T("V administraci routeru vypni vzdálenou správu a aktualizuj firmware. Pokud to nejde, router vyměň.",
             "Turn off remote management in the router's admin page and update the firmware. If you cannot, replace the router.")

_OFF_FIX = T("Zjisti v administraci routeru, k čemu služba je. Pokud ji nepoužíváš, vypni ji.",
             "Find out in the router's admin page what the service is for. Turn it off if you do not use it.")

ROUTER_PORTS = {
    79: ("Finger", LOW, T("Router nabízí prastarou službu Finger, která může prozradit uživatelská jména.",
                          "The router offers the ancient Finger service, which can reveal user names."), _OLD_FIX),
    513: ("rlogin", HIGH, T("Je otevřený port 513, obvykle rlogin: přihlašování bez šifrování ze 80. let.",
                            "Port 513 is open, usually rlogin: unencrypted login from the 1980s."), _OLD_FIX),
    2323: ("Telnet 2323", HIGH, T("Je otevřený port 2323, náhradní Telnet, na který cílí botnety.",
                                  "Port 2323 is open, an alternative Telnet port that botnets target."), _OLD_FIX),
    5555: ("ADB 5555", HIGH, T("Je otevřený port 5555, často ladicí přístup systému Android.",
                               "Port 5555 is open, often Android's debugging access."), _OLD_FIX),
    23: ("Telnet", HIGH, T("Router přijímá Telnet. Heslo i příkazy tečou sítí nešifrovaně a Telnet je oblíbený cíl botnetů.",
                           "The router accepts Telnet. Passwords and commands travel unencrypted, and botnets love it."),
         T("V administraci routeru vypni Telnet.", "Turn Telnet off in the router's admin page.")),
    21: ("FTP", MEDIUM, T("Na routeru běží FTP, které posílá hesla nešifrovaně.",
                          "The router runs FTP, which sends passwords unencrypted."),
         T("Vypni FTP nebo sdílení USB disku, pokud ho nepoužíváš.", "Turn off FTP or USB sharing if you do not use it.")),
    22: ("SSH", LOW, T("Router jde spravovat přes SSH. Je šifrované, ale je to další vstup k uhodnutí hesla.",
                       "The router can be managed over SSH. It is encrypted, but it is one more door to guess a password on."),
         T("Pokud SSH nepoužíváš, vypni ho. Jinak nastav silné heslo nebo klíč.",
           "Turn SSH off if unused. Otherwise use a strong password or a key.")),
    445: ("SMB", MEDIUM, T("Router sdílí soubory přes SMB. Soubory může vidět kdokoli v síti, pokud není sdílení zaheslované.",
                           "The router shares files over SMB. Anyone on the network may see them if the share has no password."),
          T("Vypni sdílení, nebo mu nastav heslo a SMB verze 2 či vyšší.", "Turn sharing off, or set a password and SMB version 2 or later.")),
    7547: ("TR-069", LOW, T("Je otevřený port 7547, obvykle vzdálená správa od operátora.",
                            "Port 7547 is open, usually remote management by your provider."),
           T("Zeptej se operátora, zda ji potřebuje. U vlastního routeru vypni TR-069/CWMP.",
             "Ask your provider whether it is needed. On your own router, turn off TR-069/CWMP.")),
    8080: ("HTTP 8080", LOW, T("Na portu 8080 něco poslouchá, často druhá administrace.",
                               "Something listens on port 8080, often a second admin page."),
           T("Zjisti v administraci, k čemu port slouží, a nepotřebnou službu vypni.",
             "Find out in the admin page what it is for and turn it off if unneeded.")),
    8291: ("Winbox", LOW, T("Je otevřený port 8291, obvykle správa MikroTik Winbox.",
                            "Port 8291 is open, usually MikroTik Winbox management."),
           T("Povol Winbox jen z počítače, ze kterého router spravuješ, a drž RouterOS aktuální.",
             "Allow Winbox only from the computer you manage from, and keep RouterOS updated.")),
    32764: ("Port 32764", HIGH, T("Je otevřený port 32764. Některé starší routery na něm mívaly zadní vrátka.",
        "Port 32764 is open. Some older routers had a backdoor there."), _OLD_FIX),
    37215: ("UPnP 37215", MEDIUM, T("Je otevřený port 37215. U některých starších routerů ho zneužívaly botnety.",
        "Port 37215 is open. Botnets have abused it on some older routers."), _OLD_FIX),
    52869: ("UPnP 52869", MEDIUM, T("Je otevřený port 52869. U některých starších routerů ho zneužívaly botnety.",
        "Port 52869 is open. Botnets have abused it on some older routers."), _OLD_FIX),
    2375: ("Docker API", HIGH, T("Je otevřený port 2375, obvykle ovládání Dockeru bez hesla.",
        "Port 2375 is open, usually Docker control without a password."), _OFF_FIX),
    512: ("rexec", HIGH, T("Je otevřený port 512, obvykle rexec: prastaré vzdálené spouštění příkazů bez šifrování.",
        "Port 512 is open, usually rexec: ancient unencrypted remote commands."), _OLD_FIX),
    514: ("rsh", HIGH, T("Je otevřený port 514, obvykle rsh: prastarý vzdálený přístup bez šifrování.",
        "Port 514 is open, usually rsh: ancient unencrypted remote access."), _OLD_FIX),
    1080: ("SOCKS proxy", MEDIUM, T("Je otevřený port 1080, obvykle proxy. Cizí provoz by mohl jít přes tvůj router.",
        "Port 1080 is open, usually a proxy. Other people's traffic could pass through your router."), _OFF_FIX),
    6000: ("X11", MEDIUM, T("Je otevřený port 6000, obvykle vzdálená obrazovka X11 bez šifrování.",
        "Port 6000 is open, usually an unencrypted X11 remote display."), _OFF_FIX),
    4786: ("Smart Install", MEDIUM, T("Je otevřený port 4786, obvykle Cisco Smart Install, kterým jde zařízení přenastavit bez hesla.",
        "Port 4786 is open, usually Cisco Smart Install, which can reconfigure a device without a password."), _OLD_FIX),
    111: ("rpcbind", LOW, T("Je otevřený port 111, který prozrazuje, jaké další služby na routeru běží.",
        "Port 111 is open and reveals which other services the router runs."), _OFF_FIX),
    19: ("chargen", LOW, T("Je otevřený port 19, prastará testovací služba bez dnešního využití.",
        "Port 19 is open, an ancient test service with no use today."), _OLD_FIX),
    2049: ("NFS", MEDIUM, T("Router sdílí soubory přes NFS, často bez hesla.",
        "The router shares files over NFS, often without a password."), _OFF_FIX),
    139: ("NetBIOS", LOW, T("Je otevřený port 139, starší způsob sdílení souborů Windows.",
        "Port 139 is open, an older way of Windows file sharing."), _OFF_FIX),
    5900: ("VNC", MEDIUM, T("Je otevřený port 5900, obvykle vzdálená plocha VNC se slabou ochranou.",
        "Port 5900 is open, usually a weakly protected VNC remote desktop."), _OFF_FIX),
    3389: ("RDP", MEDIUM, T("Je otevřený port 3389, obvykle vzdálená plocha Windows.",
        "Port 3389 is open, usually Windows Remote Desktop."), _OFF_FIX),
    873: ("rsync", MEDIUM, T("Je otevřený port 873, obvykle kopírování souborů rsync, často bez hesla.",
        "Port 873 is open, usually rsync file copying, often without a password."), _OFF_FIX),
    3306: ("MySQL", MEDIUM, T("Je otevřený port 3306, obvykle databáze MySQL.",
        "Port 3306 is open, usually a MySQL database."), _OFF_FIX),
    1883: ("MQTT", MEDIUM, T("Je otevřený port 1883, obvykle MQTT: zprávy chytré domácnosti bez šifrování.",
        "Port 1883 is open, usually MQTT: unencrypted smart-home messages."), _OFF_FIX),
    548: ("AFP", LOW, T("Je otevřený port 548, starší sdílení souborů pro Mac.",
        "Port 548 is open, older Mac file sharing."), _OFF_FIX),
    1723: ("PPTP", LOW, T("Je otevřený port 1723, obvykle VPN typu PPTP, jejíž šifrování je prolomené.",
        "Port 1723 is open, usually a PPTP VPN, whose encryption is broken."), _OFF_FIX),
    631: ("IPP", INFO, T("Je otevřený port 631, běžný síťový tisk.",
        "Port 631 is open, ordinary network printing."), None),
    9100: ("Tisk 9100", INFO, T("Je otevřený port 9100, běžný síťový tisk.",
        "Port 9100 is open, ordinary network printing."), None),
    8443: ("HTTPS 8443", INFO, T("Na portu 8443 něco poslouchá, často šifrovaná administrace.",
        "Something listens on port 8443, often an encrypted admin page."), None),
    8728: ("MikroTik API", LOW, T("Je otevřený port 8728, obvykle nešifrované ovládání MikroTiku.",
        "Port 8728 is open, usually unencrypted MikroTik control."), _OFF_FIX),
    5431: ("UPnP 5431", LOW, T("Je otevřený port 5431, obvykle UPnP starších routerů.",
        "Port 5431 is open, usually UPnP on older routers."), _OFF_FIX),
    8081: ("HTTP 8081", LOW, T("Na portu 8081 něco poslouchá, často další administrace.",
        "Something listens on port 8081, often another admin page."), _OFF_FIX),
    8888: ("HTTP 8888", LOW, T("Na portu 8888 něco poslouchá, často další administrace.",
        "Something listens on port 8888, often another admin page."), _OFF_FIX),
    81: ("HTTP 81", LOW, T("Na portu 81 něco poslouchá, často další administrace nebo kamera.",
        "Something listens on port 81, often another admin page or a camera."), _OFF_FIX),
    5000: ("Port 5000", LOW, T("Na portu 5000 něco poslouchá, často UPnP nebo administrace.",
        "Something listens on port 5000, often UPnP or an admin page."), _OFF_FIX),
    10000: ("Webmin", LOW, T("Je otevřený port 10000, často správa Webmin.",
        "Port 10000 is open, often Webmin management."), _OFF_FIX),
}

DEVICE_PORTS = {
    23: ("Telnet", HIGH), 2323: ("Telnet 2323", HIGH), 5555: ("Android ADB", HIGH), 2375: ("Docker API", HIGH),
    21: ("FTP", MEDIUM), 5900: ("VNC", MEDIUM), 3389: ("RDP", MEDIUM), 1883: ("MQTT", MEDIUM),
    3306: ("MySQL", MEDIUM), 6379: ("Redis", MEDIUM), 27017: ("MongoDB", MEDIUM),
    445: ("SMB", LOW), 554: ("RTSP video", LOW),
    22: ("SSH", INFO), 80: ("HTTP", INFO), 443: ("HTTPS", INFO), 8080: ("HTTP 8080", INFO),
    8009: ("Google Cast", INFO), 9100: ("Printer", INFO), 62078: ("Apple sync", INFO),
}

# Tried on every device as well when the player picks more shots than the basic set
MORE_DEVICE_PORTS = {
    512: ("rexec", HIGH), 513: ("rlogin", HIGH), 514: ("rsh", HIGH), 9200: ("Elasticsearch", MEDIUM), 11211: ("Memcached", MEDIUM),
    5432: ("PostgreSQL", MEDIUM), 1433: ("MS SQL", MEDIUM), 5984: ("CouchDB", MEDIUM), 2049: ("NFS", MEDIUM), 873: ("rsync", MEDIUM),
    1080: ("SOCKS proxy", MEDIUM), 37777: ("Dahua camera", LOW), 34567: ("DVR camera", LOW), 8554: ("RTSP 8554", LOW), 139: ("NetBIOS", LOW),
    81: ("HTTP 81", INFO), 5000: ("HTTP 5000", INFO), 8081: ("HTTP 8081", INFO), 8443: ("HTTPS 8443", INFO), 631: ("IPP", INFO),
}
ALL_DEVICE_PORTS = {**DEVICE_PORTS, **MORE_DEVICE_PORTS}

WIFI = {
    "open": (HIGH, T("Wi-Fi nemá heslo. Kdokoli poblízku se připojí a může odposlouchávat.",
                     "The Wi-Fi has no password. Anyone nearby can join and may eavesdrop."),
             T("Zapni WPA2 nebo WPA3 a nastav dlouhé heslo.", "Turn on WPA2 or WPA3 with a long password.")),
    "wep": (HIGH, T("Wi-Fi používá WEP, který jde prolomit během minut.", "The Wi-Fi uses WEP, which can be broken in minutes."),
            T("Přepni na WPA2 nebo WPA3. Pokud je router neumí, vyměň ho.", "Switch to WPA2 or WPA3. Replace the router if it supports neither.")),
    "wpa1": (MEDIUM, T("Wi-Fi povoluje zastaralé WPA/TKIP.", "The Wi-Fi allows outdated WPA/TKIP."),
             T("Nastav jen WPA2-AES nebo WPA2/WPA3.", "Allow only WPA2-AES or WPA2/WPA3.")),
    "wpa2": (NONE, T("Wi-Fi je šifrovaná WPA2. Dobré, pokud je heslo dlouhé.", "The Wi-Fi is encrypted with WPA2. Good, as long as the password is long."), None),
    "wpa3": (NONE, T("Wi-Fi umí WPA3, nejnovější šifrování.", "The Wi-Fi supports WPA3, the newest encryption."), None),
}

CHECKLIST = [
    T("Změnil(a) jsem výchozí heslo do administrace routeru.", "I changed the router's default admin password."),
    T("Router má aktuální firmware, ideálně automaticky.", "The router's firmware is up to date, ideally automatically."),
    T("WPS je vypnuté.", "WPS is turned off."),
    T("Heslo k Wi-Fi má aspoň 14 znaků.", "The Wi-Fi password has at least 14 characters."),
    T("Návštěvy a chytrá zařízení mají oddělenou síť pro hosty.", "Guests and smart devices use a separate guest network."),
    T("Správa routeru z internetu je vypnutá.", "Router management from the internet is turned off."),
]


def result(check, severity, detail, fix=None, verdict=None):
    """verdict: blocked = shield held, grazed = open but expected, pierced = a finding, unknown = not tested"""
    if verdict is None:
        verdict = "blocked" if severity == NONE else "grazed" if severity == INFO else "pierced"
    return dict(check, severity=severity, verdict=verdict, detail=detail, fix=fix)


def not_tested(check):
    return result(check, NONE, T("Test se nedostal na síť, výsledek tedy neznáme. Zkontroluj přístup k místní síti a hraj znovu.",
                                 "The test never reached the network, so the result is unknown. Check local network access and play again."),
                  T("Na Macu: Nastavení systému → Soukromí a zabezpečení → Místní síť.",
                    "On a Mac: System Settings → Privacy & Security → Local Network."), "unknown")


def closed_text(port, state):
    return T("Port %d je zavřený." % port, "Port %d is closed." % port) if state == "closed" else \
        T("Port %d neodpovídá." % port, "Port %d does not answer." % port)


def device_result(check, ports):
    if not ports:
        return result(check, NONE, T("Žádný z testovaných portů není otevřený.", "None of the tested ports is open."))
    severity = max((ALL_DEVICE_PORTS[p][1] for p in ports), key=RANK.get)
    names = ", ".join("%s (%d)" % (ALL_DEVICE_PORTS[p][0], p) for p in ports)
    if severity == INFO:
        return result(check, INFO, T("Otevřené běžné služby: %s." % names, "Ordinary services open: %s." % names))
    risky = ", ".join("%s (%d)" % (ALL_DEVICE_PORTS[p][0], p) for p in ports if RANK[ALL_DEVICE_PORTS[p][1]] > RANK[INFO])
    return result(check, severity,
                  T("Otevřené: %s. Pozornost si zaslouží: %s." % (names, risky),
                    "Open: %s. Worth attention: %s." % (names, risky)),
                  T("Zjisti, co je to za zařízení. Službu, kterou nepotřebuješ, vypni, ostatním dej silné heslo a aktualizuj je.",
                    "Work out which device this is. Turn off services you do not need, protect the rest with strong passwords and update them."))


ICONS = [("printer", {9100}), ("camera", {554, 8554, 34567, 37777}), ("tv", {8009}), ("phone", {62078, 5555}), ("computer", {445, 3389, 5900, 22})]


def guess_icon(ports):
    return next((name for name, hints in ICONS if hints & set(ports)), "device")


# Levels 1-4 are real checks, from "almost surely closed" upwards. Level 5, the boss, exists only in the page.
# The most important ones come first: the player picks how many shots each level gets.
MIN_SHOTS, BASIC_SHOTS, MAX_SHOTS = 3, 7, 15
LEVELS = {
    1: (2323, 5555, 513, 79, 32764, 37215, 52869, 2375, 512, 514, 1080, 6000, 4786, 111, 19),
    2: (23, 445, 21, 22, 2049, 5900, 3389, 139, 873, 3306, 1883, 1723, 548, 631, 9100),
    3: ("wifi", "admin", "upnp", "forwards", 7547, 8080, 8291, 8443, 8728, 5431, 8081, 8888, 81, 5000, 10000),
}
_LABELS = {"wifi": T("Šifrování Wi-Fi", "Wi-Fi encryption"), "admin": T("Administrace", "Admin page"),
           "upnp": T("UPnP", "UPnP"), "forwards": T("Otevřené brány ven", "Internet port openings")}


def router_plan(shots=MAX_SHOTS):
    return [{"id": c if c in _LABELS else "port-%d" % c, "level": level,
             "label": _LABELS[c] if c in _LABELS else T(ROUTER_PORTS[c][0], ROUTER_PORTS[c][0])}
            for level, checks in LEVELS.items() for c in checks[:shots]]


# ---------------------------------------------------------------- scanner

class Scanner:
    demo = False
    _igd_unreachable = False
    wire = None  # what was really sent and what came back, for the terminal under the game

    def _log(self, direction, text):
        if self.wire is None:
            self.wire = []
        self.wire.append({"dir": direction, "text": text if isinstance(text, dict) else T(text, text)})

    def recorded(self, action, *args):
        """Run one action and return its result with the traffic it caused."""
        start = len(self.wire or [])
        value = action(*args)
        return value, (self.wire or [])[start:]

    def probe(self, ip, port):
        started = time.time()
        state = port_state(ip, port)
        ms = (time.time() - started) * 1000
        self._log(">", "TCP connect %s:%d" % (ip, port))
        self._log("<", T("%s:%d %s (%d ms)" % (ip, port, STATE[state]["cs"], ms), "%s:%d %s (%d ms)" % (ip, port, STATE[state]["en"], ms)))
        return state

    def http(self, port, method="GET", path="/", body=None, headers=None, note=""):
        self._log(">", "%s http://%s:%d%s %s" % (method, self.gateway, port, clean(path, 60), note))
        reply = http_request(self.gateway, port, method, path, body, headers)
        self._log("<", T("HTTP %d, %d znaků" % (reply[0], len(reply[2])), "HTTP %d, %d characters" % (reply[0], len(reply[2])))
                  if reply else STATE["silent"])
        return reply

    def access(self):
        """Can we reach the router and, on a Mac, the devices around it?"""
        states = [self.probe(self.gateway, port) for port in (80, 443, 53)]
        state = "ok" if {"open", "closed"} & set(states) else "blocked" if "unreachable" in states else "silent"
        mac = platform.system() == "Darwin"
        if mac and not self._lan_open():
            state = "blocked"
        return {"state": state, "mac": mac}

    _lan_turn = 0

    def _lan_open(self):
        """macOS may let us reach the router and still ask about (or refuse) everything else, so poke the rest too."""
        others = [str(h) for h in self.subnet.hosts() if str(h) not in (self.ip, self.gateway)]
        # different addresses each time: a repeated packet to an empty address fails even when access is allowed
        start = self._lan_turn * 8 % max(1, len(others))
        self._lan_turn += 1
        group, picked = "239.255.255.250", others[start:start + 8]
        refused = set()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for host in [group] + picked:
                try:
                    s.sendto(b"", (host, 9))
                except OSError as e:
                    if e.errno in UNREACHABLE:
                        refused.add(host)
        is_open = group not in refused and not (picked and refused.issuperset(picked))
        self._log(">", T("UDP port 9: prázdný paket na skupinu %s a %d adres v síti" % (group, len(picked)),
                         "UDP port 9: empty packet to group %s and %d addresses" % (group, len(picked))))
        self._log("<", T("systém pakety pustil ven", "the system let the packets out") if is_open else STATE["unreachable"])
        return is_open

    def __init__(self, network=None):
        self.ip, self.gateway, prefix = network or detect_network()
        self.subnet = make_subnet(self.ip, self.gateway, prefix)
        self.clipped = prefix < 24
        self.wifi = read_wifi()
        self.plan = {c["id"]: c for c in router_plan(self.shots)}
        self.results = {}
        self.discovered = False
        self.gateway_mac = None
        self._igd = None
        self._igd_done = False
        self._lock = threading.Lock()

    def info(self):
        return {"ssid": self.wifi[0], "gateway": self.gateway, "subnet": str(self.subnet),
                "demo": self.demo, "wsl": is_wsl() and not self.demo, "clipped": self.clipped}

    shots = BASIC_SHOTS

    def choose_shots(self, shots):
        """How many checks each router level gets. Level 4 always has one shot per device."""
        if type(shots) is not int or not MIN_SHOTS <= shots <= MAX_SHOTS:
            raise ValueError("shots")
        self.shots = shots
        self.plan = {c["id"]: c for c in router_plan(shots)}

    def shoot(self, check_id):
        check = self.plan[check_id]  # only planned targets can be shot at
        res = self._run(check)
        self.results[check_id] = res
        return res

    def _run(self, check):
        cid = check["id"]
        if cid == "wifi":
            return self._wifi(check)
        if cid == "admin":
            return self._admin(check)
        if cid == "upnp":
            return self._upnp(check)
        if cid == "forwards":
            return self._forwards(check)
        if cid.startswith("port-"):
            port = int(cid[5:])
            _, severity, detail, fix = ROUTER_PORTS[port]
            state = self.probe(self.gateway, port)
            if state == "unreachable":
                return not_tested(check)
            return result(check, severity, detail, fix) if state == "open" else result(check, NONE, closed_text(port, state))
        return self._device(check)

    def _wifi(self, check):
        kind = classify_wifi(self.wifi[1]) if self.wifi[1] else None
        self._log(">", T("nastavení Wi-Fi v tomto počítači (do sítě nejde nic)", "Wi-Fi settings on this computer (nothing goes to the network)"))
        self._log("<", clean(self.wifi[1]) or "?")
        if not kind:
            return result(check, NONE, T("Šifrování se nepodařilo zjistit (kabel, vypnutá Wi-Fi nebo chybí oprávnění).",
                                         "Could not read the encryption type (cable, Wi-Fi off or missing permission)."),
                          T("Ověř v nastavení Wi-Fi, že síť používá WPA2 nebo WPA3.",
                            "Check in your Wi-Fi settings that the network uses WPA2 or WPA3."), "unknown")
        return result(check, *WIFI[kind])

    def _admin(self, check):
        state = self.probe(self.gateway, 80)
        if state == "unreachable":
            return not_tested(check)
        reply = self.http(80) if state == "open" else None
        if reply is None:
            return result(check, NONE, T("Na portu 80 neodpovídá nešifrovaná administrace.", "No unencrypted admin page answers on port 80."))
        if reply[1].lower().startswith("https://") or re.search(r"location[^;]{0,40}https:", reply[2], re.I):
            return result(check, NONE, T("Administrace přesměruje na šifrované HTTPS.", "The admin page redirects to encrypted HTTPS."))
        return result(check, LOW, T("Router odpovídá přes nešifrované HTTP. Přihlašovací heslo by mohl v síti někdo odposlechnout.",
                                    "The router answers over unencrypted HTTP. Someone on the network could intercept the login password."),
                      T("Zapni v administraci HTTPS, pokud ho router umí, a měj unikátní heslo.",
                        "Turn on HTTPS for the admin page if the router supports it, and use a unique password."))

    def _find_igd(self):
        """Ask by SSDP whether the router (and only the router) offers UPnP port control."""
        with self._lock:
            if self._igd_done:
                return self._igd
            location = None
            message = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\n"
                       "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n").encode()
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.bind((self.ip, 0))
                    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                    for target in ("239.255.255.250", self.gateway):
                        self._log(">", "UDP %s:1900 M-SEARCH InternetGatewayDevice:1" % target)
                        s.sendto(message, (target, 1900))
                    end = time.time() + 2.5
                    while location is None and time.time() < end:
                        s.settimeout(max(0.05, end - time.time()))
                        data, sender = s.recvfrom(4096)
                        m = re.search(r"^location:\s*(\S+)", data.decode("latin-1"), re.I | re.M)
                        if sender[0] == self.gateway and m and b"InternetGatewayDevice" in data:
                            location = m.group(1)
            except OSError as e:
                self._igd_unreachable = e.errno in UNREACHABLE
            self._log("<", clean("LOCATION: " + location, 90) if location else STATE["unreachable" if self._igd_unreachable else "silent"])
            self._igd, self._igd_done = location, True
            return location

    def _upnp(self, check):
        if not self._find_igd():
            if self._igd_unreachable:
                return not_tested(check)
            return result(check, NONE, T("Router nenabízí UPnP.", "The router does not offer UPnP."))
        return result(check, MEDIUM, T("UPnP je zapnuté. Libovolný program v síti může bez ptaní otevřít port do internetu.",
                                       "UPnP is on. Any program on the network can open a port to the internet without asking."),
                      T("Vypni v routeru UPnP. Některé hry a konzole pak mohou potřebovat ruční nastavení portů.",
                        "Turn UPnP off in the router. Some games and consoles may then need manual port settings."))

    def _on_gateway(self, url):
        u = urlsplit(url)
        return u if u.scheme == "http" and u.hostname == self.gateway else None

    def _mappings(self, location):
        """Read-only list of port mappings; None if the router will not say."""
        try:
            u = self._on_gateway(location)
            page = u and self.http(u.port or 80, path=(u.path or "/") + ("?" + u.query if u.query else ""))
            if not page or page[0] != 200:
                return None
            m = re.search(r"<serviceType>\s*(urn:schemas-upnp-org:service:WAN(?:IP|PPP)Connection:\d)\s*</serviceType>"
                          r"(?:(?!</service>).)*?<controlURL>\s*([^<\s]+)", page[2], re.S)
            control = m and self._on_gateway(urljoin(location, m.group(2)))
            if not control:
                return None
            control_port = control.port or 80
        except ValueError:
            return None
        found = []
        for index in range(32):
            body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><u:GetGenericPortMappingEntry '
                    'xmlns:u="%s"><NewPortMappingIndex>%d</NewPortMappingIndex></u:GetGenericPortMappingEntry>'
                    '</s:Body></s:Envelope>' % (m.group(1), index))
            r = self.http(control_port, "POST", control.path or "/", body, {
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPAction": '"%s#GetGenericPortMappingEntry"' % m.group(1)}, note="GetGenericPortMappingEntry #%d" % index)
            if r is None or r[0] != 200:
                # 713 = "no such index", the normal end of the list
                return found if found or (r and "713" in r[2]) else None
            get = lambda tag: clean((re.search(r"<%s[^>]*>([^<]*)" % tag, r[2]) or [None, "?"])[1], 20)
            found.append("%s %s → %s" % (get("NewProtocol"), get("NewExternalPort"), get("NewInternalClient")))
        return found

    def _forwards(self, check):
        location = self._find_igd()
        if not location:
            return result(check, NONE, T("Bez UPnP je nejde vypsat. Ručně nastavené přesměrování zkontroluj v administraci routeru.",
                                         "They cannot be listed without UPnP. Check manual port forwards in the router's admin page."),
                          T("Hledej v routeru „Přesměrování portů“ nebo „Port forwarding“.", "Look for “Port forwarding” in the router."), "unknown")
        found = self._mappings(location)
        if found is None:
            return result(check, NONE, T("Router odmítl seznam přesměrování vydat.", "The router would not list its port openings."),
                          T("Zkontroluj přesměrování portů ručně v administraci.", "Check port forwarding by hand in the admin page."), "unknown")
        if not found:
            return result(check, NONE, T("Přes UPnP není do internetu otevřený žádný port.", "No port is open to the internet through UPnP."))
        text = "; ".join(found)
        return result(check, HIGH, T("Do internetu jsou otevřené porty: %s." % text, "Ports open to the internet: %s." % text),
                      T("Poznáváš je? Co neznáš, v routeru smaž a zkontroluj zařízení, na které míří.",
                        "Do you recognise them? Delete the ones you do not, and check the device they point to."))

    def discover(self):
        """Poke every address so the OS learns who is there, then read its ARP table."""
        hosts, refused = [str(h) for h in self.subnet.hosts() if str(h) != self.ip], 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for _ in range(2):
                self._log(">", T("UDP %s až %s, port 9: prázdný paket na každou z %d adres" % (hosts[0], hosts[-1], len(hosts)),
                                 "UDP %s to %s, port 9: empty packet to each of %d addresses" % (hosts[0], hosts[-1], len(hosts))))
                for host in hosts:
                    try:
                        s.sendto(b"", (host, 9))
                    except OSError as e:
                        refused += e.errno in UNREACHABLE
                    time.sleep(0.003)
                time.sleep(0.8)
        # macOS: -n skips a name lookup per address, which can take longer than our timeout
        self._log(">", T("tabulka ARP: kdo se ozval", "ARP table: who answered"))
        text = run(["arp", "-an" if platform.system() == "Darwin" else "-a"])
        if platform.system() == "Linux":
            with open("/proc/net/arp") as f:
                text = f.read()
        neighbours = parse_arp(text, self.subnet)
        for ip in sorted(neighbours, key=ipaddress.ip_address):
            self._log("<", T(ip + " se ozval", ip + " answered"))
        if not neighbours:
            self._log("<", STATE["unreachable" if refused > len(hosts) else "silent"])
        if self.gateway not in neighbours:  # recent macOS hands us an empty table, so go by who really answers
            for ip in self._answering([h for h in hosts if h != self.gateway]):
                neighbours.setdefault(ip, None)
        self.gateway_mac = neighbours.pop(self.gateway, None)
        neighbours.pop(self.ip, None)  # our own ports look open from inside even behind a firewall
        order = sorted(neighbours, key=ipaddress.ip_address)
        with ThreadPoolExecutor(16) as pool:
            names = list(pool.map(self._name, order))
        return self._add_devices(zip(order, names, [neighbours[ip] for ip in order]))

    def _answering(self, hosts):
        """Addresses that answer a ping or a TCP connection; a refused connection is an answer too."""
        self._log(">", T("ping na %d adres" % len(hosts), "ping to %d addresses" % len(hosts)))
        found = ping_all(hosts)
        rest = [h for h in hosts if h not in found]
        self._log(">", T("TCP connect na %d zbylých adres, porty %s" % (len(rest), ", ".join(map(str, FIND_PORTS))),
                         "TCP connect to the other %d addresses, ports %s" % (len(rest), ", ".join(map(str, FIND_PORTS)))))
        with ThreadPoolExecutor(64) as pool:
            for port in FIND_PORTS:
                states = list(pool.map(lambda h: port_state(h, port), rest))
                found |= {h for h, state in zip(rest, states) if state in ("open", "closed")}
                rest = [h for h in rest if h not in found]
        for ip in sorted(found, key=ipaddress.ip_address):
            self._log("<", T(ip + " se ozval", ip + " answered"))
        if not found:
            self._log("<", STATE["silent"])
        return found

    def _add_devices(self, devices):
        # a repeated search must not leave devices behind that were found but never shot at
        self.plan = {k: c for k, c in self.plan.items() if c["level"] != 4}
        added = []
        for ip, name, mac in devices:
            label = name or ip
            check = {"id": "dev-" + ip, "level": 4, "label": T(label, label), "ip": ip, "name": name,
                     "private_mac": bool(mac and int(mac[:2], 16) & 2)}
            self.plan[check["id"]] = check
            added.append(check)
        self.discovered = True
        return added

    @staticmethod
    def _name(ip):
        try:
            return clean(socket.gethostbyaddr(ip)[0].split(".")[0])
        except OSError:
            return ""

    def _device(self, check):
        with ThreadPoolExecutor(10) as pool:
            wanted = list(ALL_DEVICE_PORTS if self.shots > BASIC_SHOTS else DEVICE_PORTS)
            states = list(pool.map(lambda p: self.probe(check["ip"], p), wanted))
        if set(states) == {"unreachable"}:
            return not_tested(check)
        ports = [p for p, state in zip(wanted, states) if state == "open"]
        return dict(device_result(check, ports), ports=ports, icon=guess_icon(ports))

    def score(self):
        return max(0, 100 - sum(PENALTY[r["severity"]] for r in list(self.results.values())))


class DemoScanner(Scanner):
    """Made-up network for trying the game out. Sends nothing."""
    demo = True
    OPEN = {23, 22}
    DEVICES = [("192.168.1.12", "notebook", "a4:00:00:00:00:01", [445]),
               ("192.168.1.20", "tiskarna", "a4:00:00:00:00:02", [80, 9100]),
               ("192.168.1.31", "kamera-zahrada", "a4:00:00:00:00:03", [23, 80, 554]),
               ("192.168.1.44", "", "da:00:00:00:00:04", []),
               ("192.168.1.50", "televize", "a4:00:00:00:00:05", [8009])]

    def __init__(self):
        self.ip, self.gateway = "192.168.1.10", "192.168.1.1"
        self.subnet, self.clipped = ipaddress.ip_network("192.168.1.0/24"), False
        self.wifi = ("Demo Wi-Fi", "WPA2")
        self.plan = {c["id"]: c for c in router_plan(self.shots)}
        self.results, self.discovered, self.gateway_mac = {}, False, None

    def access(self):
        return {"state": "ok", "mac": False}

    def _run(self, check):
        time.sleep(0.2)
        cid = check["id"]
        self._log(">", T("[UKÁZKA, nic se neposílá] test: " + check["label"]["cs"], "[DEMO, nothing is sent] test: " + check["label"]["en"]))
        self._log("<", T("[UKÁZKA] vymyšlená odpověď", "[DEMO] made-up answer"))
        if cid == "wifi":
            return result(check, *WIFI["wpa2"])
        if cid.startswith("port-"):
            port = int(cid[5:])
            _, severity, detail, fix = ROUTER_PORTS[port]
            return result(check, severity, detail, fix) if port in self.OPEN else \
                result(check, NONE, T("Port %d je zavřený." % port, "Port %d is closed." % port))
        return super()._run(check)

    def _admin(self, check):
        return result(check, NONE, T("Administrace přesměruje na šifrované HTTPS.", "The admin page redirects to encrypted HTTPS."))

    def _find_igd(self):
        return "demo"

    def _mappings(self, location):
        return []

    def discover(self):
        time.sleep(1.5)
        return self._add_devices(d[:3] for d in self.DEVICES)

    def _device(self, check):
        ports = next(d[3] for d in self.DEVICES if d[0] == check["ip"])
        return dict(device_result(check, ports), ports=ports, icon=guess_icon(ports))
